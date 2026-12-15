"""Single host-side supervisor with a private transport child, started by Bolt."""
from contextlib import contextmanager, ExitStack
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess as sp
import sys
import time

import lifecycle as life
import registration as reg
import transfer
from publish_guard import Permit

DEV = '/dev/nbd15'
SYS = Path('/sys/block/nbd15')


def require(ok):
    if not ok:
        raise PermissionError('worker guard')


def output(*args):
    return sp.check_output(args, text=True, timeout=8).strip()


def run(*args):
    sp.run(args, check=True, timeout=15)


def check_mounts(proc):
    # Pin the process while distinguishing a zombie from a failed scan.
    fd = os.open(proc, os.O_DIRECTORY | os.O_RDONLY)
    try:
        base = Path('/proc/self/fd', str(fd))
        try:
            mounts = (base / 'mountinfo').read_bytes()
        except OSError as exc:
            if exc.errno != errno.EINVAL or (base / 'stat').read_bytes().rsplit(b') ', 1)[-1].split()[:1] != [b'Z']:
                raise
            try:
                (base / 'ns/mnt').stat()
            except FileNotFoundError:
                return
            raise
        require(b' 43:480 ' not in mounts)
    finally:
        os.close(fd)


def idle():
    dev = os.lstat(DEV)
    require(stat.S_ISBLK(dev.st_mode) and dev.st_rdev == os.makedev(43, 480))
    require((SYS / 'dev').read_text().strip() == '43:480' and (SYS / 'size').read_text().strip() == '0')
    require(not (SYS / 'pid').exists() and not any((SYS / 'holders').iterdir()) and not any((SYS / 'slaves').iterdir()))
    for path in Path('/proc').glob('[0-9]*/mountinfo'):
        try:
            check_mounts(path.parent)
        except (FileNotFoundError, ProcessLookupError):
            continue
    require(sp.call(['fuser', '-s', DEV], timeout=10) == 1)


def device(p, q):
    require(q.poll() is None and (SYS / 'size').read_text().strip() == '65536')
    import shutil
    binary = shutil.which('qemu-nbd')
    require(binary and os.path.samefile(f'/proc/{q.pid}/exe', binary))
    require(output('blkid', '-p', '-s', 'UUID', '-o', 'value', DEV) == p.claim)


@contextmanager
def mounted(p):
    Path('/run/lab').mkdir()
    q = None
    with ExitStack() as stack:
        if p.kind == 'files':
            run('mount', '-t', 'nfs', '-o', 'vers=4.2,proto=tcp,soft,timeo=30,retrans=2,retry=0,lookupcache=none,actimeo=0,nosuid,nodev,noexec',
                '127.0.0.1:/', '/run/lab')
        else:
            idle()
            q = stack.enter_context(life.child(['qemu-nbd', '-v', '-k', '/run/local', '-c', DEV, '-f', 'raw', 'nbd://127.0.0.1:10809/']))
            for _ in range(100):
                if q.poll() is not None or (SYS / 'size').read_text().strip() == '65536':
                    break
                time.sleep(0.05)
            device(p, q)
            run('mount', '-t', 'ext4', '-o', 'nodev,nosuid,noexec', DEV, '/run/lab')
        try:
            yield
        finally:
            run('umount', '/run/lab')
        if q is not None:
            device(p, q)
            run('qemu-nbd', '-d', DEV)
            require(q.wait(timeout=6) == 0)


def handoff(p, nonce, deadline, channel, relay):
    transfer.send_mount(channel, p, nonce)
    channel.settimeout(25)
    require(channel.recv(64) == b'registered')
    print('registration exposed', flush=True)
    while True:
        require(relay.poll() is None and life.now() < deadline)
        time.sleep(0.4)
        if Path('stop').exists():
            channel.sendall(b'stop')
            response = channel.recv(64)
            if response == b'detached':
                break
            require(response == b'busy')


def transport(p, nonce, deadline, channel):
    require(os.getpid() == 1 and not os.path.samefile('/proc/self/ns/net', '/proc/self/fd/8'))
    require(socket.if_nameindex() == [(1, 'lo')] and output('findmnt', '-no', 'PROPAGATION', '-M', '/') == 'private')
    run('ip', 'link', 'set', 'lo', 'up')
    run('mount', '-t', 'tmpfs', '-o', 'size=8M,mode=700', 'tmpfs', '/run')
    life.check_scratch()
    with open('/run/relay.log', 'xb') as log, life.child([sys.executable, '-Bu', 'relay.py', str(deadline), 'permit.json'],
                                                         pass_fds=(8,), stdout=log) as relay:
        for _ in range(100):
            require(relay.poll() is None)
            if b'relay-ready' in Path('/run/relay.log').read_bytes():
                break
            time.sleep(0.05)
        else:
            raise TimeoutError('relay')
        with mounted(p):
            handoff(p, nonce, deadline, channel, relay)
    print('transport detached', flush=True)


def supervisor(p, nonce):
    deadline = int(life.now()) + 1200
    with ExitStack() as stack:
        lock = stack.enter_context(open('/run/lock/roost-2460.lock', 'a'))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        idle()
        require(not os.path.lexists(reg.PLUGIN) and not os.path.lexists(Path(reg.REGISTRY, reg.NAME)))
        require(not Path('stop').exists() and not Path('relay.started').exists())
        kubelet = int(output('pgrep', '-x', 'kubelet'))
        ns = os.open(f'/proc/{kubelet}/ns/mnt', os.O_RDONLY)
        stack.callback(os.close, ns)
        require(os.path.samestat(os.fstat(ns), os.stat('/proc/self/ns/mnt')))
        require(output('findmnt', '-no', 'PROPAGATION', '-T', '/var/lib/kubelet/pods') == 'shared')
        require(os.path.samefile('/proc/self/ns/net', '/proc/self/fd/8'))
        base = Path(transfer.BASE)
        base.mkdir(mode=0o700)
        stack.callback(base.rmdir)
        slot = base / p.kind
        slot.mkdir(mode=0o700)
        stack.callback(slot.rmdir)
        Path('state').mkdir(mode=0o700)
        state = os.open('state', transfer.FLAGS)
        stack.callback(os.close, state)
        local, remote = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        stack.enter_context(local)
        with remote:
            args = ['unshare', '--mount', '--net', '--pid', '--fork', '--kill-child', '--mount-proc', '--propagation', 'private',
                    sys.executable, '-Bu', 'worker.py', str(deadline), str(remote.fileno())]
            child = stack.enter_context(life.child(args, pass_fds=(8, remote.fileno())))
        life.session(local, p, nonce, ns, state, deadline, './node', './registrar')
        require(child.wait(timeout=30) == 0 and not os.listdir(state))
        idle()
        require(not os.path.lexists(reg.PLUGIN) and not os.path.lexists(Path(reg.REGISTRY, reg.NAME)))
    print('worker stopped and device idle', flush=True)


if __name__ == '__main__':
    os.umask(0o077)
    require(os.geteuid() == 0 and re.fullmatch('/var/tmp/roost-[a-f0-9]{32}', os.getcwd()))
    require(os.stat('.').st_uid == 0 and stat.S_IMODE(os.stat('.').st_mode) == 0o700)
    permit = Permit(**json.loads(Path('permit.json').read_text()))
    require(permit.worker == socket.gethostname().split('.')[0])
    challenge = bytes.fromhex(Path('epoch').read_text().strip())
    require(len(challenge) == 32)
    if len(sys.argv) == 1:
        supervisor(permit, challenge)
    else:
        with socket.socket(fileno=int(sys.argv[2])) as control:
            transport(permit, challenge, int(sys.argv[1]), control)