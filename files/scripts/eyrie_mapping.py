"""Temporary raw block mapping for a trusted, serialized worker grant."""
import ctypes
import os
import stat
from contextlib import contextmanager

from eyrie_device import pinned_device, require


@contextmanager
def mapped_device(target, guid, size):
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
    name = os.path.abspath(b'device')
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
