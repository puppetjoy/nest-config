"""Expose only a fresh private registrar socket, never hand the registrar the shared directory."""
import os
import stat
from contextlib import contextmanager
from publish_guard import DRIVER

PLUGIN = '/var/lib/kubelet/plugins/' + DRIVER
ENDPOINT = PLUGIN + '/csi.sock'
REGISTRY = '/var/lib/kubelet/plugins_registry'
NAME = DRIVER + '-reg.sock'


def directory(path):
    flags = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
    fd = os.open('/', flags)
    try:
        for name in path.split('/')[1:]:
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            st = os.fstat(fd)
            if st.st_uid or st.st_mode & 0o022:
                raise PermissionError('unsafe registry ancestor')
        return os.dup(fd)
    finally:
        os.close(fd)


def owned(fd, name):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid or info.st_mode & 0o077 or info.st_nlink != 1:
        raise PermissionError('unsafe socket')
    return info


@contextmanager
def registration():
    plugin = directory(PLUGIN)
    try:
        registry = directory(REGISTRY)
        try:
            endpoint = owned(plugin, 'csi.sock')
            original = owned(plugin, NAME)
            if os.path.samestat(original, endpoint):
                raise PermissionError('aliased socket')
            os.link(NAME, NAME, src_dir_fd=plugin, dst_dir_fd=registry, follow_symlinks=False)
            def verify():
                if not os.path.samestat(original, os.stat(NAME, dir_fd=registry, follow_symlinks=False)):
                    raise PermissionError('registration replaced')
            try:
                verify()
                yield
            finally:
                verify()
                os.unlink(NAME, dir_fd=registry)
        finally:
            os.close(registry)
    finally:
        os.close(plugin)