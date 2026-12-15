"""Import a verified detached clone from the private transport child."""
import ctypes
import os
import socket
import stat
import time
from pathlib import Path
import serial_bind as sb
from bind_canary import call, identity, libc, observed, ref
from supervisor import Supervisor, Transport

FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
BASE = '/run/roost-canary'


def verify_export(fd, permit, nonce):
    # A fresh marker provisioned out of band on the verified test dataset,
    # never a claim annotation or pod-supplied value. Transport must also
    # enforce mTLS peer, worker, epoch, volume GUID and exclusive block fence.
    if not isinstance(nonce, bytes) or len(nonce) != 32:
        raise PermissionError('missing export challenge')
    expected = permit.handle.encode() + b':' + nonce.hex().encode()
    try:
        mark = os.open('.roost-export-' + nonce.hex(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError as exc:
        raise PermissionError('missing export challenge') from exc
    try:
        st = os.fstat(mark)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_mode & 0o022 or st.st_size != len(expected) or os.read(mark, 256) != expected:
            raise PermissionError('wrong export')
    finally:
        os.close(mark)


def send_mount(channel, permit, nonce):
    source = os.open('/run/lab', FLAGS)
    try:
        mid = identity(source)[0]
        if observed('/run/lab') != [mid]:
            raise PermissionError('not a single mount')
        row, = [s for s in Path('/proc/self/mountinfo').read_text().splitlines() if s.split()[0] == str(mid)]
        sb.validate_mount(permit, row)
        verify_export(source, permit, nonce)
        clone = libc.open_tree(source, b'', 1 | os.O_CLOEXEC | 0x1000)
        if clone < 0:
            raise OSError(ctypes.get_errno(), 'open_tree')
        try:
            socket.send_fds(channel, [str(sb.unique(clone)).encode()], [clone])
        finally:
            os.close(clone)
    finally:
        os.close(source)


def slot(permit):
    parent = os.open(BASE, FLAGS)
    try:
        for fd in (parent,):
            st = os.fstat(fd)
            if st.st_uid or stat.S_IMODE(st.st_mode) != 0o700:
                raise PermissionError('unsafe staging root')
        return os.open(permit.kind, FLAGS, dir_fd=parent)
    finally:
        os.close(parent)


def detach(permit, token):
    path = BASE + '/' + permit.kind
    fd = slot(permit)
    try:
        if sb.unique(fd) != token or observed(path) != [identity(fd)[0]] or observed(permit.target):
            raise PermissionError('foreign or published staging mount')
    finally:
        os.close(fd)
    call(libc.umount2, os.fsencode(path), 0)
    if observed(path):
        raise PermissionError('staging mount remains')


def receive(channel, permit, nonce, namespace, state, deadline):
    # Private SOCK_SEQPACKET socketpair inherited only by the transport.
    packet, fds, flags, _ = socket.recv_fds(channel, 32, 2, socket.MSG_CMSG_CLOEXEC)
    path = BASE + '/' + permit.kind
    token = None
    attached = False
    try:
        if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC) or len(fds) != 1:
            raise PermissionError('bad descriptor count')
        clone, = fds
        token = sb.unique(clone)
        if packet != str(token).encode() or not os.path.samestat(os.fstat(namespace), os.stat('/proc/self/ns/mnt')):
            raise PermissionError('wrong mount or namespace')
        if not 0 < deadline - time.clock_gettime(time.CLOCK_BOOTTIME) <= 1800:
            raise PermissionError('invalid lease')
        target = slot(permit)
        try:
            st = os.fstat(target)
            if observed(path) or st.st_uid or stat.S_IMODE(st.st_mode) != 0o700 or os.listdir(target):
                raise PermissionError('occupied staging slot')
            call(libc.move_mount, clone, b'', target, b'', 0x04 | 0x40)
            attached = True
        finally:
            os.close(target)
        source = slot(permit)
        try:
            broker = Supervisor(permit, namespace, source, state, Transport(permit.handle, token, deadline))
            verify_export(source, permit, nonce)
            return broker
        except BaseException:
            os.close(source)
            raise
    except BaseException:
        for fd in fds:
            os.close(fd)
        fds = []
        if attached:
            detach(permit, token)
        raise
    finally:
        for fd in fds:
            os.close(fd)