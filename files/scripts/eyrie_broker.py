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
    # Managed mounts follow kubelet unpublish, not a lab wall-clock deadline.
    require(release_timeout is None or type(release_timeout) is int and release_timeout > 0)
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
    from eyrie_daemon import private_session

    require(type(readonly) is bool and type(network) is int and network >= 3)
    require(os.path.samefile(f'/proc/self/fd/{network}', '/proc/1/ns/net'))
    @contextmanager
    def login(credentials):
        with private_session(grant, credentials, network):
            with ext4_anchor(grant, window, lambda: [grant.target], readonly=readonly) as fd:
                yield fd

    serve(conn, grant, secret, login, release_timeout=release_timeout)


@contextmanager
def ext4_anchor(grant, window, targets, *, readonly):
    """Hold one authenticated login's disk on the serialized daemon thread."""
    import subprocess
    from contextlib import ExitStack
    from eyrie_device import locate, pinned_device
    from eyrie_session import inventory

    require(type(readonly) is bool)
    claim = uuid.UUID(grant.volume[4:])
    require(grant.volume == f'pvc-{claim}')

    def inspect_disk(fd, disk):
        require(os.path.samestat(os.fstat(fd), os.lstat(disk)))
        require(fcntl.ioctl(fd, 0x125e, bytes(4)) == struct.pack('=i', readonly))
        require(not subprocess.check_output(['lsblk', '-no', 'MOUNTPOINTS', disk], timeout=10).strip())
        for key, expected in [('TYPE', 'ext4'), ('UUID', str(claim))]:
            value = subprocess.check_output(['blkid', '-p', '-s', key, '-o', 'value', disk], timeout=10)
            require(value == expected.encode() + b'\n')
        inventory(targets())

    args = grant.target, grant.guid, grant.size
    with ExitStack() as stack:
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


def serve_ext4_series(listeners, peer, network, window, consume, draining):
    """One private listener per pinned volume, one daemon per worker.

    Stop admissions on any error, but keep unrelated disks open until their
    own verified releases. Failure still requires independent target fencing.
    """
    import selectors
    from contextlib import ExitStack
    from dataclasses import replace
    from eyrie_block import grouped_session
    from eyrie_daemon import private_daemon
    from eyrie_session import inventory

    require(type(network) is int and network >= 3)
    require(os.path.samefile(f'/proc/self/fd/{network}', '/proc/1/ns/net'))
    listeners = dict(listeners)
    members = tuple(listeners.values())
    require(2 <= len(members) <= 32)
    active = {}
    failure = None
    login = None
    with selectors.DefaultSelector() as events, ExitStack() as daemon, ExitStack() as uncertain:
        for listener in listeners:
            require(listener.family == socket.AF_UNIX and listener.type == socket.SOCK_SEQPACKET)
            events.register(listener, selectors.EVENT_READ)
        stopped = False
        while True:
            try:
                stopping = stopped or failure or draining()
            except Exception as error:
                failure = stopping = error
            if stopping:
                if not stopped:
                    stopped = True
                    for listener in listeners:
                        if listener in events.get_map():
                            events.unregister(listener)
                        listener.close()
                if not events.get_map():
                    if failure:
                        raise failure
                    require(not active and not inventory([]))
                    return
            for key, _ in events.select(1):
                if not isinstance(key.fileobj, socket.socket):
                    raise TypeError('invalid series socket')
                events.unregister(key.fileobj)
                stack = ExitStack()
                conn = None
                try:
                    if key.data is None:
                        if failure or draining():
                            continue
                        listener = key.fileobj
                        pin = listeners[listener]
                        conn = stack.enter_context(listener.accept()[0])
                        _peer(conn)
                        pod = _frame(conn, 36).decode('ascii')
                        receipt = _frame(conn, 68)
                        uid = receipt[:36].decode('ascii')
                        grant, secret = grouped_session(replace(pin, pod_uid=pod), peer, uid, members)
                        ticket = uuid.UUID(uid)
                        _, pair = grant.accept(secret, receipt)
                        require(grant.target not in active and inventory(active) == active)
                        consume(uid)
                        if login is None:
                            login = daemon.enter_context(private_daemon(grant, pair, network))
                        stack.enter_context(login(grant, pair))
                        active[grant.target] = inventory([*active, grant.target])[grant.target]
                        stack.callback(active.pop, grant.target)
                        fd = stack.enter_context(ext4_anchor(grant, window(grant), active.keys, readonly=False))
                        identity = describe(fd, ticket)
                        require(socket.send_fds(conn, [identity], [fd]) == len(identity))
                        events.register(conn, selectors.EVENT_READ, (listener, stack, fd, ticket, identity))
                    else:
                        conn = key.fileobj
                        listener, stack, fd, ticket, identity = key.data
                        require(_frame(conn, 25) == b'released ' + ticket.bytes)
                        require(describe(fd, ticket) == identity)
                        with conn.dup() as ack:
                            stack.close()
                            require(inventory(active) == active)
                            ack.sendall(b'closed ' + ticket.bytes)
                        if not stopped and not failure and not draining():
                            events.register(listener, selectors.EVENT_READ)
                except Exception as error:
                    # A failed handoff might already have delivered a disk.
                    # Never tear down its daemon under another active writer.
                    uncertain.callback(stack.close)
                    if conn is not None:
                        conn.close()
                    failure = failure or error
                    print('Block series stopped admitting:', type(error).__name__, flush=True)


def serve_ext4_group(listener, admissions, secret, network, window, *, timeout):
    """Serve a bounded set of one-shot grants under the host's exclusive lock.

    Admissions are trusted (attachment UID, grant, read-only) triples. The
    caller must fence the entire group on failure; EOF never releases a disk.
    Login, policy changes and logout stay serialized on the daemon thread.
    """
    import selectors
    import time
    from contextlib import ExitStack
    from eyrie_daemon import private_daemon
    from eyrie_session import inventory

    require(type(timeout) is int and timeout > 0)
    require(type(network) is int and network >= 3)
    require(os.path.samefile(f'/proc/self/fd/{network}', '/proc/1/ns/net'))
    require(listener.family == socket.AF_UNIX and listener.type == socket.SOCK_SEQPACKET)
    entries = tuple(admissions)
    require(1 <= len(entries) <= 64)
    first = entries[0][1]
    for key in ('volume', 'guid', 'target'):
        require(len({getattr(g, key) for _, g, _ in entries}) == len(entries))
    pending = {}
    for uid, grant, readonly in entries:
        require(type(readonly) is bool and uid not in pending)
        require((grant.node, grant.initiator) == (first.node, first.initiator))
        _, pair = grant._derive(secret, uid)
        pending[uid] = grant, readonly, pair

    deadline = time.monotonic() + timeout
    active = {}
    with selectors.DefaultSelector() as events, ExitStack() as daemon, ExitStack() as group:
        events.register(listener, selectors.EVENT_READ)
        login = None
        while pending or active:
            ready = events.select(deadline - time.monotonic())
            if not ready or time.monotonic() >= deadline:
                raise TimeoutError('private attachment group')
            for key, _ in ready:
                if key.fileobj is listener:
                    stack = group.enter_context(ExitStack())
                    conn = stack.enter_context(listener.accept()[0])
                    _peer(conn)
                    receipt = _frame(conn, 68)
                    uid = receipt[:36].decode('ascii')
                    require(uid in pending)
                    grant, readonly, pair = pending.pop(uid)
                    require(grant.accept(secret, receipt) == (uid, pair))
                    ticket = uuid.UUID(uid)
                    if login is None:
                        login = daemon.enter_context(private_daemon(grant, pair, network))
                    stack.enter_context(login(grant, pair))
                    active[grant.target] = inventory([*active, grant.target])[grant.target]
                    stack.callback(active.pop, grant.target)
                    permit = window(grant)
                    fd = stack.enter_context(ext4_anchor(grant, permit, active.keys, readonly=readonly))
                    identity = describe(fd, ticket)
                    require(socket.send_fds(conn, [identity], [fd]) == len(identity))
                    events.register(conn, selectors.EVENT_READ, (stack, fd, ticket, identity))
                    if not pending:
                        events.unregister(listener)
                else:
                    conn = key.fileobj
                    if not isinstance(conn, socket.socket):
                        raise TypeError('invalid connection')
                    stack, fd, ticket, identity = key.data
                    require(_frame(conn, 25) == b'released ' + ticket.bytes)
                    require(describe(fd, ticket) == identity)
                    events.unregister(conn)
                    with conn.dup() as ack:
                        stack.close()
                        require(inventory(active) == active)
                        ack.sendall(b'closed ' + ticket.bytes)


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
def _ext4(conn, receipt, size, volume, pod, *, readonly, admitted_pod=None):
    """Mount only an already formatted, independently admitted grant."""
    import subprocess
    from pathlib import Path

    claim = uuid.UUID(volume[4:])
    require(volume == f'pvc-{claim}' and str(uuid.UUID(pod)) == pod and type(readonly) is bool)
    root = Path.cwd()
    require(root.stat().st_uid == 0 and stat.S_IMODE(root.stat().st_mode) == 0o700)
    host = admitted_pod is not None
    if host:
        require(pod == admitted_pod and os.path.samefile('/proc/self/ns/mnt', '/proc/1/ns/mnt'))
    tree = Path('/var/lib/kubelet/pods') if host else root / 'private/pods'
    parent = tree / pod / 'volumes/kubernetes.io~csi' / volume
    require(parent.resolve(strict=True) == parent)
    for directory in (parent, *parent.parents):
        if not host and directory == root:
            break
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022)
    path = parent / 'mount'
    require(not os.path.lexists(path))
    mounts = Path('/proc/self/mountinfo')
    if not host:
        for line in mounts.read_text().splitlines():
            require(not any(field.startswith('shared:') for field in line.split(' - ', 1)[0].split()[6:]))
    alias = Path('/dev/eyrie-granted' if host else '/opt/granted') / volume
    if host:
        info = alias.parent.lstat()
        require(alias.parent.resolve(strict=True) == alias.parent and stat.S_ISDIR(info.st_mode))
        require(info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o700)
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
            sep = row.index('-', 6)
            require(row[3] == '/' and row[sep + 1] == 'ext4')
            require(row[2] == f'{os.major(meta.st_rdev)}:{os.minor(meta.st_rdev)}')
            require(sep == 6 or (host and sep == 7 and row[6].startswith('shared:')))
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


def serve_publication(requests, replies, endpoint, volume, size, *, readonly, published=None, restart=None, filesystem=None, admitted_pod=None):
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
    require(admitted_pod is None or filesystem == 'ext4')
    from functools import partial
    with (nullcontext() if filesystem else publish_directory(volume)):
        reply(b'authorized\n')
        message = requests.readline(48)
        require(re.fullmatch(rb'publish [0-9a-f-]{36}\n', message))
        pod = message[8:-1].decode('ascii')
        require(admitted_pod in (None, 'receipt', pod))
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as conn:
            conn.connect(endpoint)
            if admitted_pod == 'receipt':
                # The broker authenticates this path UID before returning a disk.
                require(str(uuid.UUID(pod)) == pod)
                conn.sendall(pod.encode('ascii'))
            mapper = partial(_ext4, admitted_pod=pod if admitted_pod else None) if filesystem else _raw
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
