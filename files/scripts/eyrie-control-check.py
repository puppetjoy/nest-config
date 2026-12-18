#!/usr/bin/python3 -I
"""Read-only, offline check of the standalone control payload before startup."""
import os
import stat
import subprocess
import sys
from pathlib import Path


def require(ok, what):
    if not ok:
        raise SystemExit(f'Invalid control payload: {what}')


def check_path(path, directory=False, private=True):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    require(kind(info.st_mode) and info.st_uid == 0 and not info.st_mode & (0o077 if private else 0o022), path)
    if not directory:
        require(info.st_size and info.st_nlink == 1, path)


def ssl(*args):
    return subprocess.check_output(['/usr/bin/openssl', *args], stdin=subprocess.DEVNULL, timeout=10)


def pair(directory, name):
    key = ssl('pkey', '-in', directory / (name + '.key'), '-pubout')
    public = (directory / 'sa.pub').read_bytes() if name == 'sa' else ssl(
        'x509', '-in', directory / (name + '.crt'), '-pubkey', '-noout')
    require(key == public, directory / name)


def config(role):
    return f'''apiVersion: v1
kind: Config
clusters:
- name: eyrie
  cluster:
    certificate-authority: ca.crt
    server: https://172.22.4.3:6443
contexts:
- name: eyrie
  context:
    cluster: eyrie
    user: local
current-context: eyrie
users:
- name: local
  user:
    client-certificate: {role}.crt
    client-key: {role}.key
'''


def main():
    roles = ('controller-manager', 'scheduler')
    if len(sys.argv) == 2 and sys.argv[1] in roles:
        print(config(sys.argv[1]), end='')
        return
    require(len(sys.argv) == 1 and os.geteuid() == 0, 'run as root without arguments')
    etc = Path('/etc')
    root = Path('/opt/eyrie-control/bin')
    for directory in (root.parent.parent, root.parent, root):
        check_path(directory, directory=True, private=False)
    manifest = etc / 'eyrie-control.sha256'
    check_path(manifest, private=False)
    lines = manifest.read_text().splitlines()
    expected_bins = {'etcd', 'etcdctl', 'etcdutl', 'kube-apiserver', 'kube-controller-manager', 'kube-scheduler'}
    require(len(lines) == len(expected_bins) and all(len(line.split()) == 2 for line in lines), manifest)
    require({Path(line.split()[1]).name for line in lines} == expected_bins, manifest)
    for line in lines:
        path = Path(line.split()[1])
        require(path.parent == root and path.stat().st_mode & 0o001, path)
        check_path(path, private=False)
    subprocess.run(['/usr/bin/sha256sum', '--strict', '--check', manifest], check=True)
    db, api, manager, scheduler = [etc / ('eyrie-' + role) for role in ('etcd', 'apiserver', *roles)]
    for directory in (db, api, manager, scheduler):
        check_path(directory, directory=True)
        unit = (etc / 'systemd/system' / (directory.name + '.service')).read_text()
        expected = {line.split(':', 1)[1] for line in unit.splitlines() if line.startswith('LoadCredential=')}
        require(expected and expected == {str(p) for p in directory.iterdir()}, directory)
        for path in directory.iterdir():
            check_path(path)
            if path.suffix == '.crt':
                require(path.read_bytes().count(b'-----BEGIN ') == 1, path)
                ssl('x509', '-in', path, '-noout', '-checkend', '86400')
            if path.suffix == '.key' and path != manager / 'sa.key':
                pair(directory, path.stem)
    for role, directory in zip(roles, (manager, scheduler)):
        require((directory / 'local.conf').read_bytes() == config(role).encode(), role)
        require((directory / 'ca.crt').read_bytes() == (api / 'ca.crt').read_bytes(), role)
    for name in ('sa.key', 'front.crt'):
        require((manager / name).read_bytes() == (api / name).read_bytes(), name)
    require((api / 'etcd.crt').read_bytes() == (db / 'ca.crt').read_bytes(), 'etcd trust')
    issuers = [api / 'ca.crt', api / 'front.crt', api / 'serving.crt', db / 'ca.crt', db / 'peer-ca.crt']
    require(len({ssl('x509', '-in', p, '-noout', '-pubkey') for p in issuers}) == len(issuers), 'issuer separation')
    for path in issuers:
        ssl('verify', '-trusted', path, '-check_ss_sig', path)
        require(b'CA:TRUE' in ssl('x509', '-in', path, '-noout', '-ext', 'basicConstraints'), path)

    def verify(directory, name, issuer, purpose, *args):
        path = directory / (name + '.crt')
        ssl('verify', '-trusted', directory / (issuer + '.crt'), '-purpose', purpose, *args, path)
        require(b'CA:TRUE' not in ssl('x509', '-in', path, '-noout', '-ext', 'basicConstraints'), path)

    for name, issuer in [('server', 'ca'), ('peer', 'peer-ca')]:
        verify(db, name, issuer, 'sslserver', '-verify_ip', '127.0.0.1')
    verify(db, 'peer', 'peer-ca', 'sslclient')
    for addr in ('172.22.4.3', '10.96.0.1'):
        verify(api, 'api', 'ca', 'sslserver', '-verify_ip', addr)
    for host in ('control-plane.eyrie', 'kubernetes', 'kubernetes.default', 'kubernetes.default.svc', 'kubernetes.default.svc.cluster.local'):
        verify(api, 'api', 'ca', 'sslserver', '-verify_hostname', host)
        require(('DNS:' + host).encode() in ssl('x509', '-in', api / 'api.crt', '-noout', '-ext', 'subjectAltName').splitlines()[-1].strip().split(b', '), host)
    for directory, name, issuer, subject in (
        (api, 'client', 'etcd', 'CN=kube-apiserver-etcd-client'),
        (api, 'proxy', 'front', 'CN=front-proxy-client'),
        (api, 'kclient', 'ca', 'CN=kube-apiserver-kubelet-client,O=kubeadm:cluster-admins'),
        (manager, roles[0], 'ca', 'CN=system:kube-controller-manager'),
        (scheduler, roles[1], 'ca', 'CN=system:kube-scheduler'),
    ):
        verify(directory, name, issuer, 'sslclient')
        dn = ssl('x509', '-in', directory / (name + '.crt'), '-noout', '-subject', '-nameopt', 'RFC2253')
        require(dn.strip() == ('subject=' + subject).encode(), name)
    print('Offline control payload checks passed')


if __name__ == '__main__':
    main()