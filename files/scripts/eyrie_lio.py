"""Single-writer LIO primitive for a trusted, serial attachment controller.

Use one fresh, exclusively held block object per volume on the trusted wired LAN.
The caller checks the dataset identity and holds the volume lock
until teardown. Never adopt an existing target after a crash: fence it first.
The controller retains the returned capability locally, not in a PV. It must
reconcile the desired attachment before granting and rotate both secrets on
any new grant. This module has no remote command or credential interface.
"""
import fcntl
import json
import os
import re
import secrets
import stat
import subprocess
from pathlib import Path
from contextlib import contextmanager

import rtslib_fb as lio


PORTAL = ('172.22.4.3', 42460)
DIGESTS = ('HeaderDigest', 'DataDigest')


class Conflict(RuntimeError):
    """A stale operation or another active grant."""


def require(condition):
    if not condition:
        raise RuntimeError('unexpected LIO state; quarantine attachment')


@contextmanager
def backstore(environment, claim, guid, size, *, ext4=False):
    """Pin the original allocation, not the possibly rebound claim UID."""
    require(re.fullmatch('[1-9][0-9]{0,19}', guid))
    require(environment in ('test', 'production'))
    require(re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', claim))
    require(type(ext4) is bool)
    name = f'roost/eyrie/{environment}/block/pvc-{claim}'

    def verify():
        receipt = json.loads(subprocess.check_output([
            '/usr/local/sbin/eyrie-allocate', 'verify', environment, 'ext4' if ext4 else 'zvol', claim, str(size), guid
        ], timeout=30))
        require((receipt['dataset'], receipt['guid'], receipt['quota']) == (name, guid, size))
        if ext4:
            require(receipt['ext4_uuid'] == claim)
        device = Path('/dev/zvol', name).resolve(strict=True)
        require(re.fullmatch('/dev/zd[0-9]+', str(device)))
        info = device.stat()
        require(stat.S_ISBLK(info.st_mode))
        sysfs = Path('/sys/class/block', device.name)
        require(not any((sysfs / 'holders').iterdir()))
        require(int((sysfs / 'size').read_text()) * 512 == size)
        return str(device), info.st_rdev

    with open('/run/eyrie-zvol-' + guid + '.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        device, number = verify()
        serial = f'{int(guid):016x}'
        require(len(serial) == 16)
        storage = lio.BlockStorageObject('eyrie-' + serial, device, wwn=serial, exclusive=True)
        try:
            require(os.stat(storage.udev_path).st_rdev == number and storage.wwn == serial)
            require(verify() == (device, number))
            yield storage
        finally:
            storage.delete()


@contextmanager
def cold_probe(ticket, size):
    """Verify exclusive possession after a Kestrel reboot. Never map a LUN."""
    require(os.geteuid() == 0 and os.uname().nodename.split('.')[0] == 'kestrel')
    require(ticket.ext4 and ticket.node in ('eagle', 'kite'))
    root = lio.RTSRoot()
    require(not list(root.targets) and not list(root.sessions) and not list(root.storage_objects))
    with backstore('production', ticket.claim_uid, ticket.guid, size, ext4=True) as storage:
        require(not list(root.targets) and not list(root.sessions))
        require([obj.path for obj in root.storage_objects] == [storage.path])
        yield ticket.uid
    require(not list(root.targets) and not list(root.sessions) and not list(root.storage_objects))


class Writer:
    def __init__(self, group, lun, device):
        self.device = device
        self.group = group
        self.lun = lun
        self.generation = secrets.token_hex(32)
        self.owner = None
        self.failed = False

    def _check(self, generation):
        require(not self.failed)
        if generation != self.generation:
            raise Conflict('stale generation')

    def _policy(self):
        group = self.group
        require(int(group.get_attribute('generate_node_acls')) == 0)
        require(int(group.get_attribute('authentication')) == 1)
        require(group.get_parameter('AuthMethod') == 'CHAP')
        require([item.path for item in group.luns] == [self.lun.path])
        require([(portal.ip_address, int(portal.port)) for portal in group.network_portals] == [PORTAL])
        for parameter in DIGESTS:
            require(group.get_parameter(parameter) == 'CRC32C')

    def _empty(self):
        self._policy()
        require(not self.group.enable and not list(self.group.node_acls))
        # RTSRoot sessions are discovered through ACLs. Check each session
        # before deleting its ACL too; absence afterwards alone isn't proof.
        for session in lio.RTSRoot().sessions:
            require(session['parent_nodeacl'].parent_tpg.path != self.group.path)

    def grant(self, generation, iqn, user, password, mutual_user, mutual_password):
        self._check(generation)
        if self.owner is not None:
            raise Conflict('already attached')
        require(user and mutual_user and user != mutual_user)
        require(password != mutual_password and len(password) == len(mutual_password) == 16)
        self.failed = True
        self._empty()
        acl = lio.NodeACL(self.group, iqn, mode='create')
        acl.chap_userid = user
        acl.chap_password = password
        acl.chap_mutual_userid = mutual_user
        acl.chap_mutual_password = mutual_password
        require((acl.chap_userid, acl.chap_password, acl.chap_mutual_userid, acl.chap_mutual_password)
                == (user, password, mutual_user, mutual_password))
        mapping = lio.MappedLUN(acl, 0, self.lun, False)
        require(not mapping.write_protect and mapping.tpg_lun.path == self.lun.path)
        require([item.node_wwn for item in self.group.node_acls] == [iqn])
        self._policy()
        self.owner = acl
        self.generation = secrets.token_hex(32)
        self.group.enable = True
        require(self.group.enable)
        self.failed = False
        return self.generation

    def disconnected(self):
        # Check this target only. A different volume may still be serving.
        if self.failed or self.owner is None:
            raise Conflict('no active grant')
        require([item.path for item in self.group.node_acls] == [self.owner.path])
        with open(self.owner.path + '/info', encoding='ascii') as info:
            return info.read().strip() == 'No active iSCSI Session for Initiator Endpoint: ' + self.owner.node_wwn

    def revoke(self, generation, iqn):
        self._check(generation)
        if self.owner is None or self.owner.node_wwn != iqn:
            raise Conflict('wrong owner')
        return self.fence(iqn)

    def fence(self, expected_iqn):
        """Supervisor only, after stopping the controller and blocking ingress.

        Do not trust process state on restart. Disable the portal before
        inspecting the kernel grant. Leave ambiguous states quarantined.
        """
        self.failed = True
        self.group.enable = False
        require(not self.group.enable)
        self._policy()
        grants = list(self.group.node_acls)
        require(len(grants) == 1 and grants[0].node_wwn == expected_iqn)
        acl = grants[0]
        # rtslib's session property silently treats read errors as absence.
        with open(acl.path + '/info', encoding='ascii') as info:
            require(info.read().strip() == 'No active iSCSI Session for Initiator Endpoint: ' + expected_iqn)
        # Closing a session is not a durability barrier. Keep the grant
        # quarantined until the original block device acknowledges a flush.
        # Retain the disabled ACL on failure so a supervisor can retry.
        os.fsync(self.device.fileno())
        acl.delete()
        self._empty()
        self.owner = None
        self.generation = secrets.token_hex(32)
        self.failed = False
        return self.generation


@contextmanager
def target(iqn, storage):
    """The caller must abort the context on any non-conflict error."""
    instance = lio.Target(lio.FabricModule('iscsi'), iqn, mode='create')
    try:
        group = lio.TPG(instance, 1, mode='create')
        group.enable = False
        group.set_attribute('generate_node_acls', '0')
        group.set_attribute('authentication', '1')
        group.set_attribute('demo_mode_write_protect', '1')
        group.set_parameter('AuthMethod', 'CHAP')
        for parameter in DIGESTS:
            group.set_parameter(parameter, 'CRC32C')
        lun = lio.LUN(group, 0, storage)
        lio.NetworkPortal(group, *PORTAL, mode='create')
        device = storage.udev_path
        require(re.fullmatch('/dev/zd[0-9]+', device))
        with open(device, 'r+b', buffering=0) as disk:
            info = os.fstat(disk.fileno())
            require(stat.S_ISBLK(info.st_mode) and info.st_rdev == os.stat(device).st_rdev)
            yield Writer(group, lun, disk)
    finally:
        instance.delete()


@contextmanager
def serve_writer(writer, generation, attachment, api, initiator, credentials, *, lifecycle=None):
    """Serve one pinned attachment inside the caller's locked target context.

    Use only trusted inventory inputs and fresh mutual credentials. A stale
    caller must not fence a newer grant. A failed grant or fence invalidates
    this attempt; reconcile under the same lock before reuse.
    """
    writer._check(generation)
    if writer.owner is not None:
        raise Conflict('already attached')
    writer._empty()
    require(writer.lun.storage_object.wwn == f'{int(attachment.guid):016x}')
    from eyrie_provision import capacity_mib

    number = os.fstat(writer.device.fileno()).st_rdev
    sectors = int(Path(f'/sys/dev/block/{os.major(number)}:{os.minor(number)}/size').read_text())
    require(sectors % 2048 == 0 and capacity_mib(sectors // 2048) == {'storage': attachment.capacity})
    active = None

    def enable(pin):
        nonlocal active
        require(pin is attachment)
        active = writer.grant(generation, initiator, *credentials)
        return pin.uid

    def fence(pin):
        require(pin is attachment)
        if active is None:
            # An incomplete grant may have reached the kernel. Disable it,
            # but never attest a clean release on this path.
            writer.failed = True
            writer.group.enable = False
            raise RuntimeError('incomplete grant; reconcile under lock')
        writer.revoke(active, initiator)
        return pin.uid

    # Managed attachments reserve and fence in the durable controller ledger.
    context = attachment.serve(api, enable, fence) if lifecycle is None else lifecycle(enable, fence)
    with context:
        yield
