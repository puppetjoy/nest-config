"""Pin a single whole LIO disk for exclusive I/O on Linux workers."""
import fcntl
import os
import re
import stat
import struct
from contextlib import contextmanager
from pathlib import Path


def require(ok):
    if not ok:
        raise ValueError('unexpected iSCSI device identity or state')


def locate(target):
    session, = [p for p in Path('/sys/class/iscsi_session').glob('session*')
                if (p / 'targetname').read_text().strip() == target]
    root = (session / 'device').resolve(strict=True)
    disk, = root.glob('target*/*/block/*')
    require(re.fullmatch('sd[a-z]+', disk.name) and disk.parents[1].name.endswith(':0'))
    require((Path('/sys/class/block') / disk.name).resolve(strict=True) == disk)
    return disk


@contextmanager
def pinned_device(target, guid, size, *, writable=False):
    """Caller owns the attachment grant and supplies the trusted target and ZFS pins."""
    require(re.fullmatch(r'iqn\.[a-z0-9.:-]{1,219}', target))
    require(re.fullmatch('[1-9][0-9]{0,19}', guid) and int(guid) < 2**64)
    serial = f'{int(guid):016x}'.encode()
    disk = locate(target)
    sequence = int((disk / 'diskseq').read_text())
    number = os.makedev(*map(int, (disk / 'dev').read_text().split(':')))

    def verify(fd):
        info = os.fstat(fd)
        require(stat.S_ISBLK(info.st_mode) and info.st_rdev == number)
        # BLKGETDISKSEQ binds the open descriptor even across sdX and dev_t reuse.
        require(struct.unpack('=Q', fcntl.ioctl(fd, 0x80081280, bytes(8)))[0] == sequence)
        require(locate(target) == disk and int((disk / 'diskseq').read_text()) == sequence)
        require(not any((disk / 'holders').iterdir()) and not any(disk.glob(disk.name + '*')))
        vpd = (disk / 'device/vpd_pg80').read_bytes()
        require(vpd[:2] == b'\x00\x80' and int.from_bytes(vpd[2:4], 'big') == len(vpd) - 4)
        require(vpd[4:].rstrip(b'\x00 ') == serial and (disk / 'device/state').read_text().strip() == 'running')
        require(size > 0 and int((disk / 'size').read_text()) * 512 == size)
        require(os.lseek(fd, 0, os.SEEK_END) == size)
        os.lseek(fd, 0, os.SEEK_SET)

    require(type(writable) is bool)
    mode = os.O_RDWR if writable else os.O_RDONLY
    fd = os.open('/dev/' + disk.name, mode | os.O_EXCL | os.O_NOFOLLOW)
    try:
        verify(fd)
        if writable:
            # BLKROGET: reject a read-only mapping before handing it out.
            require(fcntl.ioctl(fd, 0x125e, bytes(4)) == bytes(4))
        yield fd
        if writable:
            os.fsync(fd)
        verify(fd)
    finally:
        os.close(fd)
