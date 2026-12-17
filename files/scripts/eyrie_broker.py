"""One private Linux worker grant. Neither peer may reuse the connection."""
import array
import fcntl
import os
import socket
import stat
import struct
import uuid
from contextlib import contextmanager


def require(ok):
    if not ok:
        raise ValueError('invalid local device handoff')


def _peer(conn):
    require(conn.family == socket.AF_UNIX and conn.type == socket.SOCK_SEQPACKET)
    # PID may be invisible across the private PID namespace.
    _, uid, gid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    require(uid == gid == 0)
    conn.settimeout(20)


def _frame(conn, length):
    data, control, flags, _ = conn.recvmsg(length + 1)
    require(not flags and not control and len(data) == length)
    return data


def describe(fd, ticket):
    info = os.fstat(fd)
    require(stat.S_ISBLK(info.st_mode))
    sequence = fcntl.ioctl(fd, 0x80081280, bytes(8))  # BLKGETDISKSEQ
    return ticket.bytes + struct.pack('=Q', info.st_rdev) + sequence


def serve(conn, grant, secret, session, *, release_timeout):
    """The caller owns the one-shot listener, session cleanup and target fence."""
    _peer(conn)
    require(type(release_timeout) is int and release_timeout > 0)
    uid, credentials = grant.accept(secret, _frame(conn, 68))
    ticket = uuid.UUID(uid)
    with session(credentials) as fd:
        identity = describe(fd, ticket)
        require(socket.send_fds(conn, [identity], [fd]) == len(identity))
        conn.settimeout(release_timeout)
        require(_frame(conn, 25) == b'released ' + ticket.bytes)
        require(describe(fd, ticket) == identity)
    conn.sendall(b'closed ' + ticket.bytes)


def serve_raw(conn, grant, secret, network, window, *, readonly, release_timeout):
    """Own a single raw login under the caller's exclusive host lock.

    The trusted window must revoke the private worker's device access on
    exit. The target enforces the independently supplied access mode.
    """
    import subprocess
    from eyrie_daemon import private_session
    from eyrie_device import locate, pinned_device
    from eyrie_session import inventory

    require(type(readonly) is bool)
    require(type(network) is int and network >= 3)
    require(os.path.samefile(f'/proc/self/fd/{network}', '/proc/1/ns/net'))

    @contextmanager
    def login(credentials):
        with private_session(grant, credentials, network):
            with pinned_device(grant.target, grant.guid, grant.size, writable=not readonly) as fd:
                disk = '/dev/' + locate(grant.target).name
                require(os.path.samestat(os.fstat(fd), os.lstat(disk)))
                require(fcntl.ioctl(fd, 0x125e, bytes(4)) == struct.pack('=i', readonly))
                for command in (['wipefs', '-n', '--noheadings'], ['lsblk', '-no', 'MOUNTPOINTS']):
                    require(not subprocess.check_output([*command, disk], timeout=10).strip())
                inventory([grant.target])
                with window(fd, disk):
                    yield fd
                inventory([grant.target])

    serve(conn, grant, secret, login, release_timeout=release_timeout)


def serve_ext4(conn, grant, secret, network, window, *, readonly, release_timeout):
    """Hand out a mountable anchor only for an independently admitted ext4 grant.

    A mount needs the kernel's exclusive claim. Keep an open reference across
    both exclusive inspections and never acknowledge a failed reacquisition.
    """
    import subprocess
    from contextlib import ExitStack
    from eyrie_daemon import private_session
    from eyrie_device import locate, pinned_device
    from eyrie_session import inventory

    require(type(readonly) is bool and type(network) is int and network >= 3)
    require(os.path.samefile(f'/proc/self/fd/{network}', '/proc/1/ns/net'))
    claim = uuid.UUID(grant.volume[4:])
    require(grant.volume == f'pvc-{claim}')

    def inspect_disk(fd, disk):
        require(os.path.samestat(os.fstat(fd), os.lstat(disk)))
        require(fcntl.ioctl(fd, 0x125e, bytes(4)) == struct.pack('=i', readonly))
        require(not subprocess.check_output(['lsblk', '-no', 'MOUNTPOINTS', disk], timeout=10).strip())
        for key, expected in [('TYPE', 'ext4'), ('UUID', str(claim))]:
            value = subprocess.check_output(['blkid', '-p', '-s', key, '-o', 'value', disk], timeout=10)
            require(value == expected.encode() + b'\n')
        inventory([grant.target])

    @contextmanager
    def login(credentials):
        args = grant.target, grant.guid, grant.size
        with private_session(grant, credentials, network), ExitStack() as stack:
            with pinned_device(*args) as fd:
                disk = '/dev/' + locate(grant.target).name
                identity = describe(fd, claim)
                inspect_disk(fd, disk)
                anchor = stack.enter_context(open(disk, 'rb', buffering=0)).fileno()
                require(describe(anchor, claim) == identity)
            with window(anchor, disk):
                yield anchor
            with pinned_device(*args) as final:
                require(describe(final, claim) == identity == describe(anchor, claim))
                inspect_disk(final, disk)

    serve(conn, grant, secret, login, release_timeout=release_timeout)


@contextmanager
def acquire(conn, receipt, size):
    """Return a borrowed pin, not the I/O path. Unmap before normal return."""
    _peer(conn)
    require(type(receipt) is bytes and len(receipt) == 68)
    ticket = uuid.UUID(receipt[:36].decode('ascii'))
    require(str(ticket).encode('ascii') == receipt[:36])
    conn.sendall(receipt)
    fds = array.array('i')
    data, control, flags, _ = conn.recvmsg(33, socket.CMSG_SPACE(fds.itemsize), socket.MSG_CMSG_CLOEXEC)
    try:
        for level, kind, payload in control:
            if (level, kind) == (socket.SOL_SOCKET, socket.SCM_RIGHTS):
                fds.frombytes(payload)
        require(not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC))
        require(len(control) == len(fds) == 1)
        fd, = fds
        require(not os.get_inheritable(fd) and data == describe(fd, ticket))
        require(fcntl.ioctl(fd, 0x80081272, bytes(8)) == struct.pack('=Q', size))  # BLKGETSIZE64
        yield fd
        require(data == describe(fd, ticket))
    finally:
        for fd in fds:
            os.close(fd)
    conn.sendall(b'released ' + ticket.bytes)
    require(_frame(conn, 23) == b'closed ' + ticket.bytes)


@contextmanager
def publish(conn, receipt, size, volume, pod, *, readonly):
    """One serialized raw publication inside the private kubelet namespace."""
    import ctypes
    from pathlib import Path
    from eyrie_mapping import publish_directory

    require(type(readonly) is bool and str(uuid.UUID(pod)) == pod)
    with open('/proc/self/mountinfo', encoding='utf-8') as mounts:
        for line in mounts:
            require(not any(field.startswith('shared:') for field in line.split(' - ', 1)[0].split()[6:]))
    alias = Path('/opt/granted/disk')
    libc = ctypes.CDLL(None, use_errno=True)
    with acquire(conn, receipt, size) as pin, publish_directory(volume) as directory:
        ticket = uuid.UUID(receipt[:36].decode('ascii'))
        identity = describe(pin, ticket)
        require(fcntl.ioctl(pin, 0x125e, bytes(4)) == struct.pack('=i', int(readonly)))  # BLKROGET
        info = alias.lstat()
        require(stat.S_ISBLK(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o077)
        require(info.st_rdev == os.fstat(pin).st_rdev)
        path = directory / pod
        name = os.fsencode(path)
        with alias.open('rb', buffering=0) as source:
            fd = source.fileno()
            require(os.path.samestat(info, os.fstat(fd)) and describe(fd, ticket) == identity)
            stub = os.open(name, os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            try:
                if libc.mount(f'/proc/self/fd/{fd}'.encode(), name, None, ctypes.c_ulong(4096), None):
                    raise OSError(ctypes.get_errno(), 'bind worker device')
                try:
                    require(os.path.samestat(info, path.lstat()))
                    with path.open('rb', buffering=0) as check:
                        require(describe(check.fileno(), ticket) == identity)
                    yield path
                    root = Path.cwd() / 'private'
                    for consumer in (root / 'pods' / pod / 'volumeDevices/kubernetes.io~csi' / volume,
                                     directory.parent.parent / volume / 'dev' / pod):
                        try:
                            consumer.lstat()
                        except FileNotFoundError:
                            continue
                        raise ValueError('worker mapping still in use')
                finally:
                    require(os.path.samestat(info, path.lstat()))
                    if libc.umount2(name, 8):  # UMOUNT_NOFOLLOW
                        raise OSError(ctypes.get_errno(), 'unbind worker device')
            finally:
                try:
                    require(os.path.samestat(os.fstat(stub), path.lstat()))
                    path.unlink()
                finally:
                    os.close(stub)


@contextmanager
def _ext4(conn, receipt, size, volume, pod, *, readonly):
    """Mount only an already formatted, independently admitted private grant."""
    import subprocess
    from pathlib import Path

    claim = uuid.UUID(volume[4:])
    require(volume == f'pvc-{claim}' and str(uuid.UUID(pod)) == pod and type(readonly) is bool)
    root = Path.cwd()
    require(root.stat().st_uid == 0 and stat.S_IMODE(root.stat().st_mode) == 0o700)
    parent = root / 'private/pods' / pod / 'volumes/kubernetes.io~csi' / volume
    require(parent.resolve(strict=True) == parent)
    for directory in (parent, *parent.parents):
        if directory == root:
            break
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    path = parent / 'mount'
    require(not os.path.lexists(path))
    mounts = Path('/proc/self/mountinfo')
    for line in mounts.read_text().splitlines():
        require(not any(field.startswith('shared:') for field in line.split(' - ', 1)[0].split()[6:]))
    alias = Path('/opt/granted') / volume
    mode = 'ro' if readonly else 'rw'
    options = mode + ',nodev,nosuid' + (',noload' if readonly else '')
    with acquire(conn, receipt, size) as pin:
        ticket = uuid.UUID(receipt[:36].decode('ascii'))
        identity = describe(pin, ticket)
        meta = alias.lstat()
        require(stat.S_ISBLK(meta.st_mode) and meta.st_uid == 0 and not meta.st_mode & 0o077)
        require(meta.st_rdev == os.fstat(pin).st_rdev)

        def disk():
            require(os.path.samestat(meta, alias.lstat()))
            with alias.open('rb', buffering=0) as source:
                require(describe(source.fileno(), ticket) == identity == describe(pin, ticket))
            require(fcntl.ioctl(pin, 0x125e, bytes(4)) == struct.pack('=i', readonly))
            require(os.pread(pin, 16, 1128) == claim.bytes)

        def mounted():
            require(path.lstat().st_dev == meta.st_rdev)
            row, = [line.split() for line in mounts.read_text().splitlines() if line.split()[4] == str(path)]
            require(row[3] == '/' and row[6:8] == ['-', 'ext4'])
            require({mode, 'nodev', 'nosuid'} <= set(row[5].split(',')))
            return row[0]

        disk()
        path.mkdir(mode=0o700)
        stub = path.lstat()
        subprocess.run(['mount', '-n', '-i', '--no-canonicalize', '-t', 'ext4', '-o', options, alias, path], check=True)
        mount_id = mounted()

        def verify():
            disk()
            require(mounted() == mount_id)

        try:
            verify()
            yield path, verify
        finally:
            require(mounted() == mount_id)
            subprocess.run(['umount', '-n', '--no-canonicalize', path], check=True)
            require(os.path.samestat(stub, path.lstat()))
            path.rmdir()
        disk()


@contextmanager
def _raw(conn, receipt, size, volume, pod, *, readonly):
    from pathlib import Path

    with publish(conn, receipt, size, volume, pod, readonly=readonly) as path:
        original = path.lstat()
        ticket = uuid.UUID(receipt[:36].decode('ascii'))
        with path.open('rb', buffering=0) as device:
            identity = describe(device.fileno(), ticket)

        def verify():
            require(os.path.samestat(original, path.lstat()))
            with path.open('rb', buffering=0) as device:
                fd = device.fileno()
                require(os.path.samestat(original, os.fstat(fd)))
                require(describe(fd, ticket) == identity)
                require(fcntl.ioctl(fd, 0x125e, bytes(4)) == struct.pack('=i', int(readonly)))
                require(fcntl.ioctl(fd, 0x80081272, bytes(8)) == struct.pack('=Q', size))

        yield path, verify
        # The isolated worker reserves loop0; reject even an unrelated lock.
        loop = Path('/sys/block/loop0')
        require(loop.is_dir() and (loop / 'size').read_text().strip() == '0')
        try:
            (loop / 'loop/backing_file').lstat()
        except FileNotFoundError:
            pass
        else:
            raise ValueError('worker loop still in use')


def serve_publication(requests, replies, endpoint, volume, size, *, readonly, published=None, restart=None, filesystem=None):
    """Handle one externally bounded private frontend after its ready frame.

    The broker authenticates the receipt before the device can be mapped.
    A failed or incomplete exchange always requires independent fencing.
    """
    import re
    from contextlib import nullcontext
    from eyrie_mapping import publish_directory

    def reply(data):
        require(replies.write(data) == len(data))
        replies.flush()

    frame = requests.readline(148)
    require(re.fullmatch(rb'authorize [0-9a-f]{136}\n', frame))
    receipt = bytes.fromhex(frame[10:-1].decode('ascii'))
    require(filesystem in (None, 'ext4'))
    mapper = _ext4 if filesystem else _raw
    with (nullcontext() if filesystem else publish_directory(volume)):
        reply(b'authorized\n')
        message = requests.readline(48)
        require(re.fullmatch(rb'publish [0-9a-f-]{36}\n', message))
        pod = message[8:-1].decode('ascii')
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as conn:
            conn.connect(endpoint)
            with mapper(conn, receipt, size, volume, pod, readonly=readonly) as (path, verify):
                reply(b'ok\n')
                if published is not None:
                    published(receipt[:36].decode('ascii'), path)
                while True:
                    action = requests.readline(48)
                    if not action and restart is not None:
                        verify()
                        requests, replies = restart(pod, frame[10:])
                        restart = None
                        verify()
                        continue
                    if action != message:
                        require(action == b'unpublish ' + message[8:])
                        break
                    verify()
                    reply(b'ok\n')
                cleanup = path.parent
    reply(b'ok\n')
    return cleanup
