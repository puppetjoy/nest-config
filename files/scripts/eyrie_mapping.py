"""Temporary raw block mapping for a trusted, serialized worker grant."""
import ctypes
import os
import stat
import uuid
from contextlib import contextmanager

from eyrie_device import pinned_device, require


@contextmanager
def publish_directory(volume):
    """Pin an empty kubelet-created directory under a private worker root.

    Caller serializes publish and exits this context before acknowledging
    unpublish. Kubelet owns removal after acknowledgement.
    """
    from contextlib import ExitStack
    from pathlib import Path

    require(volume == 'pvc-' + str(uuid.UUID(volume[4:])))
    path = Path.cwd()
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    with ExitStack() as stack:
        fd = os.open('.', flags)
        stack.callback(os.close, fd)
        root = os.fstat(fd)
        require(root.st_uid == 0 and stat.S_IMODE(root.st_mode) == 0o700)
        for component in ('private', 'plugins', 'kubernetes.io', 'csi', 'volumeDevices', 'publish', volume):
            path /= component
            fd = os.open(component, flags, dir_fd=fd)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
            require(info.st_uid == 0 and not info.st_mode & 0o022)
        require(info.st_gid == 0 and stat.S_IMODE(info.st_mode) in (0o700, 0o750))
        require(not os.listdir(fd))
        if stat.S_IMODE(info.st_mode) == 0o750:
            os.fchmod(fd, 0o700)

        def check():
            current = path.lstat()
            require(os.path.samestat(info, current) and current.st_uid == current.st_gid == 0)
            require(stat.S_IMODE(current.st_mode) == 0o700 and not os.listdir(fd))

        check()
        try:
            yield path
        finally:
            check()


@contextmanager
def mapped_device(target, guid, size, pod):
    """Bind only inside a caller-owned private mount namespace and empty cwd.

    Caller must fence the session on any uncertain exit. This is a raw device,
    not a read-only export: the consumer must be trusted with write access.
    """
    directory = os.stat('.')
    require(directory.st_uid == 0 and stat.S_IMODE(directory.st_mode) == 0o700)
    require(not os.listdir('.'))
    require(os.readlink('/proc/self/ns/mnt') != os.readlink('/proc/1/ns/mnt'))
    with open('/proc/self/mountinfo', encoding='utf-8') as mounts:
        for line in mounts:
            require(not any(field.startswith('shared:') for field in line.split(' - ', 1)[0].split()[6:]))
    libc = ctypes.CDLL(None, use_errno=True)
    require(str(uuid.UUID(pod)) == pod)
    name = os.path.abspath(os.fsencode(pod))
    with pinned_device(target, guid, size, writable=True) as fd:
        stub = os.open(name, os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        try:
            source = f'/proc/self/fd/{fd}'.encode()
            if libc.mount(source, name, None, ctypes.c_ulong(4096), None):  # MS_BIND
                raise OSError(ctypes.get_errno(), 'bind device')
            try:
                require(os.path.samestat(os.fstat(fd), os.lstat(name)))
                yield os.path.abspath(os.fsdecode(name))
            finally:
                require(os.path.samestat(os.fstat(fd), os.lstat(name)))
                if libc.umount2(name, 8):  # UMOUNT_NOFOLLOW, never lazy
                    raise OSError(ctypes.get_errno(), 'unbind device')
        finally:
            try:
                require(os.path.samestat(os.fstat(stub), os.lstat(name)))
                os.unlink(name)
            finally:
                os.close(stub)


def serve_mapping(target, guid, size, requests, replies, recover=None):
    """Handle a single trusted grant over private binary pipes in a dedicated process.

    The frontend validates CSI identity and serializes requests. Any protocol
    or I/O failure terminates this grant; the caller must fence before reuse.
    """
    from contextlib import ExitStack

    path = None
    with ExitStack() as stack:
        identity = None
        while True:
            action = requests.readline(48)
            if not action:
                if path is None or recover is None:
                    return
                require(identity is not None and os.path.samestat(identity, os.lstat(path)))
                requests, replies = recover(os.path.basename(path))
                recover = None
                continue
            require(action.endswith(b'\n'))
            op, pod = action[:-1].decode('ascii').split(' ')
            require(op in ('publish', 'unpublish') and str(uuid.UUID(pod)) == pod)
            requested = os.path.abspath(pod)
            require(path is None or path == requested)
            if op == 'publish':
                path = requested
                if identity is None:
                    device = stack.enter_context(mapped_device(target, guid, size, pod))
                    require(device == path)
                    identity = os.lstat(device)
                require(stat.S_ISBLK(identity.st_mode) and os.path.samestat(identity, os.lstat(path)))
            else:
                stack.close()
                path = None
                identity = None
                require(not os.listdir('.'))
            require(replies.write(b'ok\n') == 3)
            replies.flush()


def serve_grant(grant, secret, login, requests, replies, restart=None):
    """Authenticate one CSI frontend before starting its private session.

    The trusted login context must check the session and negotiated digests,
    clean up partial logins and log out after unmapping. Its caller owns the
    timeout and must quarantine any uncertain exit pending target fencing.
    """
    import re

    for _ in range(3):
        frame = requests.readline(148)
        if not frame:
            return
        require(re.fullmatch(rb'authorize [0-9a-f]{136}\n', frame))
        try:
            uid, passwords = grant.accept(secret, bytes.fromhex(frame[10:-1].decode('ascii')))
        except ValueError:
            require(replies.write(b'deny\n') == 5)
            replies.flush()
            continue
        with login(uid, passwords):
            require(replies.write(b'authorized\n') == 11)
            replies.flush()
            def recover(pod):
                if restart is None:
                    raise RuntimeError("restart disabled")
                return restart(pod, frame[10:])

            serve_mapping(grant.target, grant.guid, grant.size, requests, replies,
                          recover if restart is not None else None)
        return
    raise ValueError('attachment authorization attempts exhausted')
