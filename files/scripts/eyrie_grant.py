"""Bind mutual CHAP to a private CSI attachment, not just to the worker.

The caller supplies a fresh authenticated pairwise secret and a unique
single-use session from outside the receipt. Never persist either secret.
A receipt authenticates metadata, not liveness: the locked target remains
responsible for exclusion, revocation and flushing.
"""
import base64
import hmac
import json
import re
import uuid
from dataclasses import dataclass


def require(ok):
    if not ok:
        raise ValueError('invalid private attachment grant')


@dataclass(frozen=True)
class Grant:
    session: str
    node: str
    initiator: str
    target: str
    volume: str
    guid: str
    size: int

    def _derive(self, secret, uid):
        require(type(secret) is bytes and len(secret) == 32)
        require(type(uid) is str and str(uuid.UUID(uid)) == uid)
        require(re.fullmatch('[0-9a-f]{16,64}', self.session))
        require(re.fullmatch('[a-z0-9][a-z0-9.-]{0,252}', self.node))
        for iqn in (self.initiator, self.target):
            require(re.fullmatch(r'iqn\.[a-z0-9.:-]{1,219}', iqn))
        require(self.initiator != self.target and self.target.endswith(':' + self.volume))
        require(self.volume == 'pvc-' + str(uuid.UUID(self.volume[4:])))
        require(re.fullmatch('[1-9][0-9]{0,19}', self.guid) and int(self.guid) < 2**64)
        require(type(self.size) is int and 16 << 20 <= self.size < 2**64 and self.size % (1 << 20) == 0)
        context = json.dumps([self.session, self.node, self.initiator, self.target,
                              self.volume, self.guid, self.size, uid], separators=(',', ':')).encode()
        # HKDF-SHA256 extract and independent single-block expands.
        key = hmac.digest(b'eyrie-private-grant-v1', secret, 'sha256')

        def expand(label):
            return hmac.digest(key, label + b'\x00' + context + b'\x01', 'sha256')

        def password(label):
            return base64.b64encode(expand(label)[:12]).decode('ascii')

        return uid.encode('ascii') + expand(b'receipt'), (password(b'initiator'), password(b'target'))

    def issue(self, secret, attachment):
        """Prepare credentials under lock. Deliver receipt only after publish."""
        from eyrie_provision import capacity_mib

        require((attachment.node, attachment.volume, attachment.guid) == (self.node, self.volume, self.guid))
        require(capacity_mib(self.size >> 20) == {'storage': attachment.capacity})
        return self._derive(secret, attachment.uid)

    def accept(self, secret, receipt):
        """Authenticate the controller's UID against independent local pins."""
        require(type(receipt) is bytes and len(receipt) == 68)
        uid = receipt[:36].decode('ascii')
        expected, passwords = self._derive(secret, uid)
        require(hmac.compare_digest(expected, receipt))
        return uid, passwords
