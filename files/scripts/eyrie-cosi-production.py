#!/usr/bin/python3 -I
"""Supervise the COSI processes outside the worker network."""
import base64
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import subprocess as sp
import tempfile
import threading
import time
import uuid

SCRIPT = Path(__file__).name
if SCRIPT == 'eyrie-cosi-production.py':
    SCOPE, PORT, UID = 'production', 19443, 'a3d7f398-578f-4b06-a4da-aaf356c54cbf'
else:
    raise SystemExit(2)
NS = 'roost-s3-' + SCOPE
IMAGE = '37c2b6730eddc676a3ad1d7c035370563e227ac76a7eb8b05f4fa0c1d6fc831b'
API = 'https://control-plane.eyrie:6443'
SOCKET = 'unix:///socket/cosi.sock'
STOP = threading.Event()
ROLES = ('controller', 'sidecar')
RUN = Path('/run')
PREFIX = f'eyrie-cosi-{SCOPE}-'


def kubectl(*args):
    # Only the existing operator runs kubectl. Never mount that kubeconfig.
    return sp.check_output(['/usr/sbin/runuser', '-u', 'joy', '--', '/usr/sbin/kubectl',
                            '--kubeconfig=/nest/home/kubeconfigs/eyrie.conf', '--request-timeout=15s', *args], timeout=25, text=True).strip()


def check_cluster():
    if kubectl('config', 'view', '--minify', '-o', 'jsonpath={.clusters[0].cluster.server}') != API:
        raise RuntimeError('unexpected API')
    if kubectl('get', 'ns', NS, '-o', 'jsonpath={.metadata.uid}') != UID:
        raise RuntimeError('unexpected provisioning namespace')
    ca = kubectl('config', 'view', '--raw', '--minify', '--flatten', '-o',
                 'jsonpath={.clusters[0].cluster.certificate-authority-data}')
    if hashlib.sha256(base64.b64decode(ca)).hexdigest() != '9bae83360f5ce50cae5fde9c19f81310d88e3de7413493d5fdb559a9527f74fa':
        raise RuntimeError('unexpected API CA')
    return ca


def refresh(root):
    ca = check_cluster()
    for role in ROLES:
        folder = root / role
        folder.mkdir(mode=0o711, exist_ok=True)
        config = {'apiVersion': 'v1', 'kind': 'Config', 'current-context': NS,
                  'clusters': [{'name': NS, 'cluster': {'server': API, 'certificate-authority-data': ca}}],
                  'contexts': [{'name': NS, 'context': {'cluster': NS, 'namespace': NS, 'user': role}}],
                  'users': [{'name': role, 'user': {'tokenFile': '/auth/token'}}]}
        token = kubectl('-n', NS, 'create', 'token', 'roost-' + role, '--duration=1h')
        if not token or token.count('.') != 2:
            raise RuntimeError('invalid token response')
        for name, value in [('config', json.dumps(config)), ('token', token)]:
            tmp = folder / (name + '.new')
            tmp.write_text(value)
            tmp.chmod(0o400)
            os.chown(tmp, 65534, 65534)
            tmp.replace(folder / name)
        folder.chmod(0o711)


def storage():
    info, = json.loads(sp.check_output(['podman', 'container', 'inspect', 'eyrie-s3-' + SCOPE], timeout=10))
    if (info['Image'] != IMAGE or info['HostConfig']['NetworkMode'] != 'none' or
            not info['State']['Running'] or info['State']['Pid'] <= 1):
        raise RuntimeError('S3 service not available')
    return info['Id'], info['State']['Pid'], info['State']['StartedAt']


def start(root, role, network, instance):
    args = ['podman', 'run', '--rm', '--pull=never', f'--name={PREFIX}{role}-{instance}',
            '--cidfile=' + str(root / (role + '.cid')), '--read-only', '--read-only-tmpfs=false',
            '--user=65534:65534', '--cap-drop=all', '--security-opt=no-new-privileges',
            '--memory=8g', '--memory-swap=8g', '--cpus=2', '--log-driver=none',
            '-e', 'GOMEMLIMIT=512MiB', '--entrypoint=/opt/eyrie-s3/bin/' + role]
    flags = []
    if role == 'driver':
        # Share only the isolated loopback, without blocking storage container removal.
        args += [f'--network=ns:{network}', '-v', f'{root}/socket:/socket:rw',
                 '-e', 'COSI_ENDPOINT=' + SOCKET, '-e', f'DRIVERNAME=roost-{SCOPE}.objectstorage.k8s.io',
                 '-e', 'SEAWEEDFS_FILER=127.0.0.1:18888', '-e', f'ENDPOINT=https://172.22.4.3:{PORT}',
                 '-e', 'REGION=us-east-1']
    else:
        args += ['--network=host', '-e', 'POD_NAMESPACE=' + NS, '-v', f'{root}/{role}:/auth:ro']
        flags = ['--kubeconfig=/auth/config']
        if role == 'sidecar':
            args += ['-v', f'{root}/socket:/socket:ro']
            flags += ['--driver-addr=' + SOCKET]
    return sp.Popen(args + [IMAGE] + flags, stdout=sp.DEVNULL, stderr=sp.DEVNULL)


def main():
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    # Serialize admission through teardown. A previous supervisor can also
    # leave live containers behind, so the lock alone is not sufficient.
    with (RUN / f'eyrie-cosi-{SCOPE}.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        roles = '|'.join(('driver', *ROLES))
        states = sp.check_output(['podman', 'ps', '--all', '--filter', f'name=^{PREFIX}({roles})(-|$)',
                                  '--format', '{{.State}}'], text=True, timeout=10)
        if any(state not in ('exited', 'stopped') for state in states.splitlines()):
            raise RuntimeError(f'{SCOPE} COSI role not confirmed stopped')
        supervise()


def supervise():
    instance = uuid.uuid4().hex
    with tempfile.TemporaryDirectory(dir=RUN, prefix=PREFIX) as work, ExitStack() as pins:
        root = Path(work)
        (root / 'socket').mkdir()
        os.chown(root / 'socket', 65534, 65534)
        refresh(root)
        renew = time.monotonic() + 1800
        generation = storage()
        # The S3 entrypoint waits for weed. Pin that process, not just its
        # numeric PID, and retain the namespace even during asynchronous run.
        pid = generation[1]
        pidfd = os.pidfd_open(pid)
        pins.callback(os.close, pidfd)
        death = select.poll()
        death.register(pidfd, select.POLLIN)
        current = f'/proc/{pid}/ns/net'
        netfd = os.open(current, os.O_RDONLY)
        pins.callback(os.close, netfd)
        network = f'/proc/{os.getpid()}/fd/{netfd}'
        # A stale inspect can already refer to a recycled PID before pidfd_open.
        # Require the inspected container's own unified cgroup at admission.
        scope = f'libpod-{generation[0]}.scope'
        groups = Path(f'/proc/{pid}/cgroup').read_text().splitlines()
        if not any(line.startswith('0::/') and scope in Path(line[3:]).parts for line in groups):
            raise RuntimeError('unexpected S3 cgroup')

        def check_storage():
            # Poll last so a recycled PID cannot validate even in the same netns.
            if not os.path.samefile(current, netfd) or death.poll(0):
                raise RuntimeError('S3 process exited or network namespace changed')

        procs = {}
        try:
            for role in ('driver', *ROLES):
                if STOP.is_set() or generation != storage():
                    return
                check_storage()
                if STOP.is_set():
                    return
                procs[role] = start(root, role, network, instance)
                check_storage()
            while not STOP.wait(10):
                for role, proc in procs.items():
                    if proc.poll() is not None:
                        raise RuntimeError(f'{role} exited: {proc.returncode}')
                check_storage()
                if time.monotonic() >= renew:
                    refresh(root)
                    renew = time.monotonic() + 1800
        finally:
            for role, proc in reversed(procs.items()):
                if proc.poll() is None:
                    proc.terminate()
            for role, proc in procs.items():
                try:
                    proc.wait(timeout=12)
                except sp.TimeoutExpired:
                    sp.run(['podman', 'stop', '-t', '3', '--cidfile', str(root / (role + '.cid'))], timeout=10)


if __name__ == '__main__':
    main()
