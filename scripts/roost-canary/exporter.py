"""Private synthetic exporters. Caller holds the host lock across namespace teardown."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import socket
import stat
import subprocess as sp
import sys
import time

from lifecycle import child, now, wait_socket
from publish_guard import Permit
from relay import Epoch, IPS, loopback_only


def require(condition):
    if not condition:
        raise PermissionError('canary export guard')


def output(*cmd):
    return sp.check_output(cmd, text=True, timeout=15).strip()


def run(*cmd):
    sp.run(cmd, check=True, timeout=30)


def marker(root, permit, nonce):
    path = root / ('.roost-export-' + nonce.hex())
    with path.open('xb') as stream:
        os.fchmod(stream.fileno(), 0o444)
        stream.write(permit.handle.encode() + b':' + nonce.hex().encode())
        stream.flush()
        os.fsync(stream.fileno())
    return path


def check_image(path, permit):
    require(output('blkid', '-p', '-s', 'UUID', '-o', 'value', path) == permit.claim)
    run('e2fsck', '-fn', path)


@contextmanager
def block(root, scratch, permit, nonce, initial, deadline):
    image = root / 'volume.raw'
    endpoint = scratch / 'roost.sock'
    require(not os.path.lexists(endpoint))
    if initial:
        require(not list(root.iterdir()))
    flags = os.O_NOFOLLOW | os.O_RDWR | os.O_NONBLOCK
    fd = os.open(image, flags | (os.O_CREAT | os.O_EXCL if initial else 0), 0o600)
    with os.fdopen(fd, 'r+b') as locked:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        st = os.fstat(fd)
        require(st.st_mode == stat.S_IFREG | 0o600 and st.st_nlink == 1 and st.st_uid == os.geteuid())
        if initial:
            locked.truncate(32 << 20)
            seed = scratch / 'seed'
            seed.mkdir()
            (seed / 'data').mkdir()
            (seed / 'data').chmod(0o1777)
            run('mkfs.ext4', '-q', '-U', permit.claim, '-d', seed, image)
        require(os.fstat(fd).st_size == 32 << 20 and os.path.samestat(st, image.lstat()))
        check_image(image, permit)
        mark = marker(scratch, permit, nonce)
        # Add a unique file offline. Never unlink or replace an earlier marker.
        require(' ' not in str(mark) and str(mark).isascii() and str(mark).isprintable())
        run('debugfs', '-w', '-R', f'write {mark} /{mark.name}', image)
        require(sp.check_output(['debugfs', '-R', 'cat /' + mark.name, image], timeout=5) == mark.read_bytes())
        os.fsync(fd)
        check_image(image, permit)
        with child(['qemu-nbd', '-f', 'raw', '-e', '1', '-t', '-k', endpoint, image], pass_fds=(fd,)) as proc:
            wait_socket(proc, endpoint, deadline)
            require(proc.poll() is None and sp.call(['flock', '-n', '-E', '73', image, 'true']) == 73)
            yield proc
        require(proc.returncode in (0, -15))
        os.fsync(fd)
        check_image(image, permit)


@contextmanager
def files(root, permits, nonce, initial):
    tree = root / 'export'
    data = tree / 'data'
    if initial:
        require(not list(root.iterdir()))
        tree.mkdir()
        tree.chmod(0o755)
        data.mkdir()
        os.chown(data, 65534, 65534)
        data.chmod(0o700)
    require(tree.lstat().st_mode == stat.S_IFDIR | 0o755 and tree.stat().st_uid == 0)
    require(data.lstat().st_mode == stat.S_IFDIR | 0o700 and data.stat().st_uid == 65534)
    marker(tree, permits[0], nonce)
    for target in ('/var/lib/nfs', '/etc/exports.d'):
        run('mount', '-t', 'tmpfs', '-o', 'size=8M', 'tmpfs', target)
    for name in ('v4recovery', 'sm', 'sm.bak'):
        Path('/var/lib/nfs', name).mkdir()
    clients = ['127.0.0.' + IPS[p.worker].split('.')[-1] +
               '(rw,sync,fsid=0,no_subtree_check,all_squash,anonuid=65534,anongid=65534)' for p in permits]
    with open('/run/exports', 'x') as conf:
        print(tree, *clients, file=conf)
    run('mount', '--bind', '/run/exports', '/etc/exports')
    run('mount', '-t', 'nfsd', 'nfsd', '/proc/fs/nfsd')
    threads = Path('/proc/fs/nfsd/threads')
    require(threads.read_text().strip() == '0')
    try:
        run('exportfs', '-ra')
        with child(['rpc.mountd', '-F', '-N', '2', '-N', '3']) as daemon:
            run('rpc.nfsd', '-N', '3', '-U', '-G', '10', '-L', '10', '4')
            require(threads.read_text().strip() == '4' and daemon.poll() is None)
            yield daemon
    finally:
        threads.write_text('0\n')
        run('exportfs', '-au')
        require(threads.read_text().strip() == '0')


def main(mode, expiry, *paths):
    deadline = int(expiry)
    require(mode in ('init', 'resume') and 30 < deadline - now() <= 1700)
    require(os.getpid() == 1 and os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'kestrel')
    require(loopback_only('kestrel') and not os.path.samefile('/proc/self/ns/net', '/proc/self/fd/8'))
    require(output('findmnt', '-no', 'PROPAGATION', '-M', '/') == 'private')
    require(output('findmnt', '-no', 'FSTYPE', '-M', '/run') == 'tmpfs')
    nonce = bytes.fromhex(Path('epoch').read_text().strip())
    permits = [Permit(**json.loads(Path(p).read_text())) for p in paths]
    epoch = Epoch(permits, nonce)
    p = permits[0]
    dataset = f'roost/eyrie/test/{p.kind}/pvc-{p.claim}'
    require(os.environ['VERIFIED_HANDLE'] == p.handle)
    require(output('zfs', 'get', '-Hp', '-o', 'value', 'guid,org.eyrie:claim,mounted,quota', dataset).splitlines()
            == [p.guid, 'pvc-' + p.claim, 'no', str(64 << 20)])
    root = Path('/run/volume')
    root.mkdir()
    run('mount', '-t', 'zfs', '-o', 'nodev,nosuid,noexec', dataset, root)
    try:
        require(output('findmnt', '-no', 'SOURCE', '-M', root) == dataset)
        require(output('zfs', 'get', '-Hp', '-o', 'value', 'guid', dataset) == p.guid)
        initial = mode == 'init'
        backend = block(root, Path('/run'), p, nonce, initial, deadline) if epoch.block else files(root, permits, nonce, initial)
        with backend as service:
            with child([sys.executable, '-Bu', 'relay.py', expiry, *paths], pass_fds=(8,)) as relay:
                while not Path('stop').exists():
                    require(now() < deadline and relay.poll() is None and service.poll() is None)
                    time.sleep(0.2)
    finally:
        run('umount', root)
    print('exporter stopped and volume unmounted', flush=True)


if __name__ == '__main__':
    os.umask(0o077)
    main(*sys.argv[1:])
