"""Plan NFS exports for independently admitted, bound shared claims."""
import json
import os
import stat
import subprocess
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

from eyrie_controller import allocator, ledger
from eyrie_provision import provision, require


@dataclass(frozen=True)
class Share:
    dataset: str
    guid: str
    path: str
    fsid: str
    security: str


def _share(db, api, entry, backend, named_only):
    entry.validate()
    require(entry.server and entry.driver == 'nfs.csi.k8s.io')
    fields = [entry.environment, entry.driver, entry.storage_class, entry.namespace, entry.claim, entry.server]
    if entry.wired_integrity:
        fields.append('krb5i')
    row = db.execute('SELECT identity,size,guid,pv,target FROM claims WHERE uid=?', (entry.uid,)).fetchone()
    require(row is not None)
    identity, size, guid, pv, target = row
    require(json.loads(identity) == fields and target is None and guid and pv)
    require(str(uuid.UUID(pv)) == pv and 16 <= size <= entry.ceiling_mib)
    require(not db.execute('SELECT 1 FROM attachments WHERE claim=? OR guid=?', (entry.uid, guid)).fetchone())

    def verify(uid, amount, expected):
        require((uid, amount, expected) == (entry.uid, size << 20, guid))
        return backend(entry.environment, 'files', 'verify', uid, amount, guid)

    volume = provision(lambda path: api(path), verify, entry.driver, entry.storage_class, entry.namespace,
                       entry.claim, entry.uid, size, server=entry.server, wired_integrity=entry.wired_integrity,
                       binding=(pv, guid), named_only=named_only)
    path = volume['spec']['csi']['volumeAttributes']['share']
    dataset = f'roost/eyrie/{entry.environment}/files/pvc-{entry.uid}'
    fsid = str(uuid.uuid5(uuid.NAMESPACE_URL, f'urn:eyrie:{dataset}:{guid}'))
    return Share(dataset, guid, path, fsid, 'krb5i' if entry.wired_integrity else 'krb5p')


@contextmanager
def export_plan(directory, api, admissions, workers, *, backend=allocator, named_only=False):
    """Hold the controller lock through installation. Caller pins cluster,
    wired worker addresses and server, and checks each mounted dataset.
    Never replace an active export set with a partial or empty plan.
    """
    entries = tuple(admissions)
    addresses = tuple(sorted(workers))
    require(addresses and len(set(addresses)) == len(addresses))
    for host in addresses:
        address = IPv4Address(host)
        require(str(address) == host and any(address in IPv4Network(net) for net in
                                             ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))
    require(len({(a.environment, a.server, a.wired_integrity) for a in entries}) == 1)
    require(len({a.uid for a in entries}) == len(entries))
    require(len({(a.namespace, a.claim) for a in entries}) == len(entries))
    with ledger(directory) as db:
        shares = tuple(_share(db, api, a, backend, named_only) for a in sorted(entries, key=lambda a: a.uid))
        require(len({s.guid for s in shares}) == len(shares))
        require(len({s.fsid for s in shares}) == len(shares))

        def line(path, mode, fsid):
            options = (f'{mode},sec={shares[0].security},sync,fsid={fsid},no_subtree_check,'
                       'all_squash,anonuid=65534,anongid=65534')
            return '/run/shares' + path + ' ' + ' '.join(f'{host}({options})' for host in addresses) + '\n'

        exports = line('', 'ro', '0') + ''.join(line(s.path, 'rw', s.fsid) for s in shares)
        yield shares, exports


def _mounts(expected, readonly):
    root = '/run/shares'
    with open('/proc/self/mountinfo', encoding='utf-8', errors='surrogateescape') as stream:
        rows = [line.split() for line in stream]
    rows = [row for row in rows if row[4] == root or row[4].startswith(root + '/')]
    require(len(rows) == len(expected) and {row[4] for row in rows} == expected.keys())
    mounts = {row[4]: row for row in rows}
    require(set(os.listdir(root)) == {path.rsplit('/', 1)[1] for path in expected if path != root})
    for path, share in expected.items():
        row = mounts[path]
        require(row[3] == '/' and os.path.realpath(path, strict=True) == path)
        require({'nosuid', 'nodev', 'noexec'} <= set(row[5].split(',')))
        if share is None:
            require(row[6:8] == ['-', 'tmpfs'])
        else:
            require(row[1] == mounts[root][0] and row[6:9] == ['-', 'zfs', share.dataset])
            require(('ro' if readonly else 'rw') in row[5].split(','))
    return mounts


@contextmanager
def verified_mounts(shares, *, readonly=False):
    """Pin the exact private export tree while installing a locked plan."""
    root = '/run/shares'
    expected = {root: None}
    for share in shares:
        leaf = share.dataset.rsplit('/', 1)[1]
        require(share.path == f'/{leaf}-{share.guid}' and root + share.path not in expected)
        expected[root + share.path] = share
    require(len(expected) > 1)
    rows = _mounts(expected, readonly)
    with ExitStack() as stack:
        for path, share in expected.items():
            fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
            stack.callback(os.close, fd)
            with open(f'/proc/self/fdinfo/{fd}') as info:
                require([line.split()[1] for line in info if line.startswith('mnt_id:')] == [rows[path][0]])
            st = os.fstat(fd)
            owner = (0, 0, 0o755) if share is None else (65534, 65534, 0o700)
            require((st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == owner)
            if share is not None:
                props = 'guid,org.eyrie:claim,encryption,keystatus,sync,sharenfs,sharesmb,canmount,mountpoint'
                values = subprocess.check_output(['zfs', 'get', '-Hp', '-o', 'value', props, share.dataset],
                                                 text=True, timeout=10, env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'})
                require(values.splitlines() == [share.guid, share.dataset.rsplit('/', 1)[1], 'aes-256-gcm',
                                                'available', 'standard', 'off', 'off', 'noauto', 'legacy'])
        require(_mounts(expected, readonly) == rows)
        yield
        require(_mounts(expected, readonly) == rows)


def _effective(shares, addresses):
    # nfs-utils records both global and per-flavor flags. Do not flatten
    # these to a set: a trailing override can change the actual grant.
    for path, mode, fsid in [('', 'ro', '0'), *((s.path, 'rw', s.fsid) for s in shares)]:
        for host in addresses:
            yield (f'/run/shares{path}\t{host}({mode},sync,wdelay,hide,nocrossmnt,secure,root_squash,'
                   f'all_squash,no_subtree_check,secure_locks,acl,no_pnfs,fsid={fsid},anonuid=65534,'
                   f'anongid=65534,sec={shares[0].security},{mode},secure,root_squash,all_squash)')


def _offline():
    with open('/proc/fs/nfsd/threads') as threads, open('/proc/fs/nfsd/portlist') as ports:
        require(threads.read().strip() == '0' and not ports.read())
    with open('/proc/self/mountinfo', errors='surrogateescape') as stream:
        rows = [line.split() for line in stream]
    for path in ('/run', '/var/lib/nfs', '/etc/exports.d', '/etc/exports'):
        fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
        try:
            with open(f'/proc/self/fdinfo/{fd}') as info:
                mount_id, = [line.split()[1] for line in info if line.startswith('mnt_id:')]
        finally:
            os.close(fd)
        matches = [row for row in rows if row[0] == mount_id and row[4] == path]
        require(len(matches) == 1 and matches[0][6:8] == ['-', 'tmpfs'])
        require(matches[0][3] == ('/exports' if path == '/etc/exports' else '/'))
    require(not os.listdir('/etc/exports.d') and os.path.samefile('/etc/exports', '/run/exports'))


def _install(shares, addresses, exports):
    _offline()
    with open('/run/exports', 'r+', encoding='ascii', opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW)) as config:
        info = os.fstat(config.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1 and not info.st_mode & 0o022)
        config.write(exports)
        config.truncate()
        config.flush()
    with open('/etc/exports', encoding='ascii') as active:
        require(active.read() == exports)
    subprocess.run(['exportfs', '-ra'], check=True, timeout=30, env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'})
    _offline()
    with open('/var/lib/nfs/etab', encoding='ascii', newline='') as table:
        require(sorted(table) == sorted(row + '\n' for row in _effective(shares, addresses)))


def install_offline(directory, api, admissions, workers):
    """Rebuild a dedicated private table before starting mountd or nfsd.

    Caller owns the exclusive server and namespace; never serve on failure.
    """
    addresses = tuple(workers)
    with export_plan(directory, api, admissions, addresses) as (shares, exports):
        with verified_mounts(shares):
            _install(shares, addresses, exports)
    return shares
