"""Serialize a single canary mount across node RPCs and process restarts.
State and source descriptors are supplied by the trusted transport supervisor,
never by CSI. The private state directory is per run, on host tmpfs.
"""
from dataclasses import asdict
import fcntl
import json
import os
import stat
from pathlib import Path
from bind_canary import Publication, identity, observed, ref, libc, call
import ctypes


def validate_mount(permit, row):
    fields, details = row.split(' - ', 1)
    cols = fields.split()
    fs, source, options = details.split()
    if cols[3] != '/' or not {'rw','nosuid','nodev','noexec'} <= set(cols[5].split(',')):
        raise PermissionError('unsafe mount')
    if permit.kind == 'block':
        if (fs, source, cols[2]) != ('ext4','/dev/nbd15','43:480'):
            raise PermissionError('wrong block mount')
    elif (fs,source) != ('nfs4','127.0.0.1:/') or not {'vers=4.2','proto=tcp','addr=127.0.0.1'} <= set(options.split(',')):
        raise PermissionError('wrong file mount')


def check_source(permit, fd, expected):
    path = '/run/roost-canary/' + permit.kind
    if os.readlink(ref(fd)) != os.fsencode(path) or identity(fd) != expected or observed(path) != [expected[0]]:
        raise PermissionError('source not pinned')
    rows = Path('/proc/self/mountinfo').read_text().splitlines()
    row, = [r for r in rows if r.split()[0] == str(expected[0]) and r.split()[4] == path]
    validate_mount(permit, row)


class Serialized:
    def __init__(self, permit, source, expected, directory):
        self.p, self.source, self.expected, self.directory = permit, source, expected, directory
        info = os.fstat(directory)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid or stat.S_IMODE(info.st_mode) != 0o700:
            raise PermissionError('unsafe state')

    def save(self, name, data):
        fd = os.open(name+'.new', os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600, dir_fd=self.directory)
        with os.fdopen(fd,'w') as stream:
            json.dump(data,stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name+'.new',name,src_dir_fd=self.directory,dst_dir_fd=self.directory)
        os.fsync(self.directory)

    def run(self, worker, handle, target, context=None):
        lock = os.open('.', os.O_RDONLY | os.O_DIRECTORY, dir_fd=self.directory)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.reconcile(worker, handle, target, context)
        finally:
            os.close(lock)

    def reconcile(self, worker, handle, target, context):
        if context is not None:
            self.p.check(worker, handle, target, context)
        if (worker,handle,target) != (self.p.worker,self.p.handle,self.p.target):
            raise PermissionError('wrong request')
        check_source(self.p, self.source, self.expected)
        pub = Publication(self.p, self.source)
        name = self.p.kind + '.json'
        stamp = dict(permit=asdict(self.p),source=list(self.expected))
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW,dir_fd=self.directory)
        except FileNotFoundError:
            state = None
        else:
            with os.fdopen(fd) as stream:
                state = json.load(stream)
            if state['stamp'] != stamp:
                raise PermissionError('foreign receipt')
        mounts = observed(target)
        if mounts:
            if not state or len(mounts) != 1:
                raise PermissionError('unowned or stacked mount')
            with self.p.pin() as fd:
                current = identity(fd)
                if current[1:] != self.expected[1:] or current[0] == self.expected[0]:
                    raise PermissionError('wrong bind source')
                pub.bound = tuple(state['bound'])
                if unique(fd) != state['unique']:
                    raise PermissionError('replaced mount')
                pub.verify(fd)
        if context is None:
            pub.unpublish(worker,handle,target)
            if state:
                os.unlink(name,dir_fd=self.directory)
                os.fsync(self.directory)
        elif not mounts:
            with self.p.pin(create=True) as fd:
                st = os.fstat(fd)
                if observed(target) or st.st_uid or st.st_mode & 0o022 or os.listdir(fd):
                    raise PermissionError('untrusted target')
                # Clone nonrecursively, record the detached mount before it can
                # become visible. No intent-only adoption, even after a crash.
                clone = libc.open_tree(self.source, b'', 1 | os.O_CLOEXEC | 0x1000)
                if clone < 0:
                    raise OSError(ctypes.get_errno(), 'open_tree')
                try:
                    pub.bound = identity(clone)
                    token = unique(clone)
                    self.save(name,dict(stamp=stamp,bound=pub.bound,unique=token))
                    call(libc.move_mount,clone,b'',fd,b'',0x04 | 0x40)
                finally:
                    os.close(clone)
            with self.p.pin() as fd:
                pub.verify(fd)
                if unique(fd) != token:
                    raise PermissionError('mount changed')


def unique(fd):
    # Linux statx ABI: stx_mnt_id at offset 144, STATX_MNT_ID_UNIQUE.
    data = ctypes.create_string_buffer(256)
    call(libc.statx,fd,b'',0x1000,0x4000,ctypes.byref(data))
    if not ctypes.c_uint.from_buffer(data).value & 0x4000:
        raise PermissionError('unique mount identities required')
    return ctypes.c_uint64.from_buffer(data,144).value