"""One transport-owned publication per worker. Inputs here are local, not CSI."""
from dataclasses import dataclass
import json
import os
import socket
import time
from bind_canary import identity
from serial_bind import Serialized, unique, check_source


def worker_namespace(worker, kubelet_pid):
    if worker not in ('eagle', 'kite') or socket.gethostname().split('.')[0] != worker:
        raise PermissionError('worker mismatch')
    if type(kubelet_pid) is not int or kubelet_pid <= 1:
        raise PermissionError('missing kubelet')
    process = f'/proc/{kubelet_pid}'
    if os.path.basename(os.readlink(process + '/exe')) != 'kubelet' or os.stat(process).st_uid:
        raise PermissionError('wrong process')
    return os.open(process + '/ns/mnt', os.O_RDONLY)


@dataclass(frozen=True)
class Transport:
    # Captured directly by the mTLS transport after verifying the export,
    # never reconstructed from an RPC or inferred from a mount path.
    handle: str
    mount_id: int
    deadline: float


class Supervisor:
    def __init__(self, permit, namespace, source, state, transport):
        self.namespace = namespace
        self.transport = transport
        self.volume = Serialized(permit, source, identity(source), state)
        self.check(True)

    def check(self, publish):
        v = self.volume
        if not os.path.samestat(os.stat('/proc/self/ns/mnt'), os.fstat(self.namespace)):
            raise PermissionError('not in kubelet namespace')
        if self.transport.handle != v.p.handle or unique(v.source) != self.transport.mount_id:
            raise PermissionError('wrong transport')
        if publish and not 0 < self.transport.deadline - time.clock_gettime(time.CLOCK_BOOTTIME) <= 1800:
            raise PermissionError('invalid lease')
        check_source(v.p, v.source, v.expected)

    def dispatch(self, item):
        if not isinstance(item, dict) or set(item) != {'Handle','Target','Attributes','Action'}:
            raise PermissionError('invalid envelope')
        ctx = item['Attributes']
        if not ((item['Action'] == 'publish' and isinstance(ctx, dict)) or
                (item['Action'] == 'unpublish' and ctx is None)):
            raise PermissionError('invalid operation')
        self.check(ctx is not None)
        self.volume.run(self.volume.p.worker, item['Handle'], item['Target'], ctx)

    def serve_one(self, stream, channel):
        line = stream.readline(16385)
        if not line:
            return False
        if len(line) > 16384 or not line.endswith(b'\n'):
            raise ValueError('bad frame')
        try:
            self.dispatch(json.loads(line))
        except PermissionError:
            channel.sendall(b'"denied"\n')
        else:
            channel.sendall(b'"ok"\n')
        return True