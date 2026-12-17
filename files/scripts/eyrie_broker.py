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
