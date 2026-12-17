"""Plan NFS exports for independently admitted, bound shared claims."""
import json
import uuid
from contextlib import contextmanager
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


def _share(db, api, entry, backend):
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
                       binding=(pv, guid))
    path = volume['spec']['csi']['volumeAttributes']['share']
    dataset = f'roost/eyrie/{entry.environment}/files/pvc-{entry.uid}'
    fsid = str(uuid.uuid5(uuid.NAMESPACE_URL, f'urn:eyrie:{dataset}:{guid}'))
    return Share(dataset, guid, path, fsid, 'krb5i' if entry.wired_integrity else 'krb5p')

@contextmanager
def export_plan(directory, api, admissions, workers, *, backend=allocator):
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
        shares = tuple(_share(db, api, a, backend) for a in sorted(entries, key=lambda a: a.uid))
        require(len({s.guid for s in shares}) == len(shares))
        require(len({s.fsid for s in shares}) == len(shares))

        def line(path, mode, fsid):
            options = (f'{mode},sec={shares[0].security},sync,fsid={fsid},no_subtree_check,'
                       'all_squash,anonuid=65534,anongid=65534')
            return '/run/shares' + path + ' ' + ' '.join(f'{host}({options})' for host in addresses) + '\n'

        exports = line('', 'ro', '0') + ''.join(line(s.path, 'rw', s.fsid) for s in shares)
        yield shares, exports
