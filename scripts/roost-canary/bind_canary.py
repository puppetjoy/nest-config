"""One serialized canary publication. Refuse unknown mounts, including after process loss."""
import ctypes
import os
from pathlib import Path

libc = ctypes.CDLL(None, use_errno=True)

def call(fn, *args):
    if fn(*args):
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))

def ref(fd):
    return os.fsencode(f'/proc/self/fd/{fd}')

def identity(fd):
    st = os.fstat(fd)
    for line in Path(f'/proc/self/fdinfo/{fd}').read_text().splitlines():
        if line.startswith('mnt_id:'):
            return int(line.split()[1]), st.st_dev, st.st_ino
    raise PermissionError('missing mount id')

def observed(path):
    return [int(row.split()[0]) for row in Path('/proc/self/mountinfo').read_text().splitlines() if row.split()[4] == path]

class Publication:
    def __init__(self, permit, source):
        self.p = permit
        self.source = source
        self.original = identity(source)
        self.bound = None

    def verify(self, fd):
        if self.bound is None or identity(fd) != self.bound or observed(self.p.target) != [self.bound[0]]:
            raise PermissionError('mount ownership changed')

    def unpublish(self, worker, handle, target):
        if (worker, handle, target) != (self.p.worker, self.p.handle, self.p.target):
            raise PermissionError('unexpected unpublish')
        if self.bound is None:
            if observed(target):
                raise PermissionError('foreign mount')
            return
        # Holding the mounted directory itself makes ordinary umount busy.
        # Only its root-owned parent stays pinned under the publication lock.
        with self.p.pin(parent=True) as parent:
            fd = os.open('mount', os.O_NOFOLLOW | os.O_DIRECTORY | os.O_RDONLY, dir_fd=parent)
            try:
                self.verify(fd)
            finally:
                os.close(fd)
            call(libc.umount2, ref(parent) + b'/mount', 0)
        if observed(target):
            raise PermissionError('mount remains')
        self.bound = None