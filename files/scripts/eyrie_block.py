"""One externally admitted ext4 publication, shared by the two wired peers."""
import hashlib
import hmac
import json
import os
import stat
import subprocess
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

from eyrie_grant import Grant, require


PEERS = {'kite': '172.22.4.11', 'eagle': '172.22.4.10'}
SERVER = '172.22.4.3'
DRIVER = 'block.roost.eyrie'


def private(root, name):
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o077)
    path = root / name
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o077)
    limits = {'bundle': 131072, 'stage.json': 131072, 'policy.json': 32768, 'publication.json': 16384, 'nfs-pins': 16384}
    require(info.st_nlink == 1 and 0 < info.st_size <= limits.get(name, 4096))
    return path.read_bytes()


def draining(root):
    if not os.path.lexists(root / 'drain'):
        return False
    require(private(root, 'drain') == b'1')
    return True


def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


@dataclass(frozen=True)
class Publication:
    node: str
    claim_uid: str
    pv_uid: str
    pod_uid: str
    guid: str
    mib: int

    def validate(self, *, worker=False):
        require(self.node in PEERS)
        values = [self.claim_uid, self.pv_uid]
        if not worker or self.pod_uid != 'receipt':
            values.append(self.pod_uid)
        for value in values:
            require(type(value) is str and str(uuid.UUID(value)) == value)
        require(type(self.mib) is int and 16 <= self.mib < 2**43)
        require(type(self.guid) is str and self.guid.isascii() and self.guid.isdecimal())
        require(0 < int(self.guid) < 2**64 and str(int(self.guid)) == self.guid)

    @property
    def volume(self):
        return 'pvc-' + self.claim_uid

    @property
    def target(self):
        return 'iqn.2026-12.me.joyfullee:dc179:' + self.volume

    @property
    def size(self):
        return self.mib << 20

    def grant(self, key):
        self.validate()
        require(type(key) is bytes and len(key) == 32)
        context = json.dumps(['roost-ext4-v1', self.node, self.claim_uid, self.pv_uid,
                              self.pod_uid, self.guid, self.mib], separators=(',', ':')).encode()
        secret = hmac.digest(key, context, 'sha256')
        ident = hashlib.sha256(secret).hexdigest()
        prefix = 'iqn.2026-12.me.joyfullee:'
        return Grant(ident[:32], self.node, prefix + self.node + '-' + ident[:24],
                     self.target, self.volume, self.guid, self.size), secret

    def route(self, *, controller):
        require(os.uname().nodename.split('.')[0] == ('kestrel' if controller else self.node))
        peer = PEERS[self.node]
        dest, device, source = (peer, 'br0', SERVER) if controller else (SERVER, 'end0', peer)
        row, = json.loads(subprocess.check_output(['ip', '-j', 'route', 'get', dest], timeout=5))
        require((row['dst'], row['dev'], row['prefsrc']) == (dest, device, source) and 'gateway' not in row)


def session(pin, peer, uid):
    """Derive a new pair for one controller-selected attachment, not a bearer token."""
    require(type(peer) is bytes and len(peer) == 32)
    require(type(uid) is str and str(uuid.UUID(uid)) == uid)
    return pin.grant(hmac.digest(peer, b'roost-attachment-v1\x00' + uid.encode('ascii'), 'sha256'))


def grouped_session(pin, peer, uid, members):
    """Share a daemon IQN, never a CHAP pair, across a pinned worker set.

    The controller and worker independently supply the same local routing
    table. Bind it to the receipt so an incomplete or stale set fails shut.
    """
    members = tuple(members)
    validate_group(members, pin.node)
    require(replace(pin, pod_uid='receipt') in members)
    rows = sorted((p.claim_uid, p.pv_uid, p.guid, p.mib) for p in members)
    context = json.dumps(['roost-group-v1', pin.node, rows], separators=(',', ':')).encode()
    initiator = 'iqn.2026-12.me.joyfullee:' + pin.node + '-' + hashlib.sha256(context).hexdigest()[:24]
    grant, secret = session(pin, peer, uid)
    return replace(grant, initiator=initiator), secret


def validate_group(members, node):
    require(2 <= len(members) <= 32)
    for entry in members:
        entry.validate(worker=True)
        require(entry.node == node and entry.pod_uid == 'receipt')
    for field in ('claim_uid', 'pv_uid', 'guid'):
        require(len({getattr(entry, field) for entry in members}) == len(members))


def worker_pins(root):
    data = json.loads(private(root, 'publication.json'), object_pairs_hook=unique)
    if isinstance(data, dict):
        pin = Publication(**data)
        pin.validate(worker=True)
        return [pin]
    require(isinstance(data, list) and 2 <= len(data) <= 32)
    pins = [Publication(**row) for row in data]
    validate_group(pins, pins[0].node)
    require(not os.path.lexists(root / 'alternate'))
    require(private(root, 'sessions') == b'until-drain')
    material(root, True)
    return pins


def material(root, derived):
    name, other = ('peer', 'pair') if derived else ('pair', 'peer')
    require(not os.path.lexists(root / other))
    key = private(root, name)
    require(len(key) == 32)
    return key


def load(root, *, worker=False):
    pin = Publication(**json.loads(private(root, 'publication.json'), object_pairs_hook=unique))
    pin.validate(worker=worker)
    return pin
