"""Reconcile only explicitly admitted claims. Run one pass per timer tick."""
import json
import os
import re
import stat
from typing import Any
from pathlib import Path

from eyrie_api import StorageAPI
from dataclasses import asdict, dataclass, replace

from eyrie_controller import allocator, ledger, reconcile
from eyrie_provision import check_transport, require


@dataclass(frozen=True)
class Admission:
    environment: str
    driver: str
    storage_class: str
    namespace: str
    claim: str
    uid: str
    ceiling_mib: int
    server: str | None = None
    wired_integrity: bool = False
    ext4: bool = False
    namespace_uid: str | None = None
    class_uid: str | None = None

    def validate(self):
        check_transport(self.server, self.wired_integrity)
        require(type(self.ext4) is bool and (not self.ext4 or self.server is None))
        require(self.environment in ('test', 'production'))
        for value in (self.driver, self.storage_class, self.namespace, self.claim):
            require(len(value) <= 253 and all(re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                                             for label in value.split('.')))
        if self.uid == 'first':
            pins = (self.namespace_uid, self.class_uid)
        else:
            require(self.namespace_uid is None and self.class_uid is None)
            pins = (self.uid,)
        for pin in pins:
            require(isinstance(pin, str) and re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', pin))
        if self.server is not None:
            require(re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", self.server))
        require(type(self.ceiling_mib) is int and 16 <= self.ceiling_mib < 2**43)


def first_claim(directory, api, admission, pvc):
    """Reserve a named slot before the first allocator effect, including across restarts."""
    meta = pvc['metadata']
    uid = meta['uid']
    a = admission
    require(not meta.get('deletionTimestamp'))
    require((meta['namespace'], meta['name']) == (a.namespace, a.claim))
    require(pvc['spec']['storageClassName'] == a.storage_class)
    resolved = replace(a, uid=uid, namespace_uid=None, class_uid=None)
    require(uid != 'first')
    resolved.validate()
    for path, expected in ((f'/api/v1/namespaces/{a.namespace}', a.namespace_uid),
                           (f'/apis/storage.k8s.io/v1/storageclasses/{a.storage_class}', a.class_uid)):
        obj = api(path)['metadata']
        require(obj['uid'] == expected and not obj.get('deletionTimestamp'))
    slot = json.dumps([a.namespace, a.claim])
    policy = json.dumps(asdict(a), sort_keys=True)
    with ledger(directory) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS admissions (slot TEXT PRIMARY KEY, policy TEXT NOT NULL, uid TEXT UNIQUE NOT NULL)')
        row = db.execute('SELECT policy,uid FROM admissions WHERE slot=?', (slot,)).fetchone()
        if row is None:
            require(pvc['status']['phase'] == 'Pending' and not pvc['spec'].get('volumeName'))
            require('pv.kubernetes.io/bind-completed' not in meta.get('annotations', {}))
            for previous, identity in db.execute('SELECT uid,identity FROM claims'):
                require(previous != uid and json.loads(identity)[3:5] != [a.namespace, a.claim])
            db.execute('INSERT INTO admissions VALUES (?,?,?)', (slot, policy, uid))
        else:
            require(row == (policy, uid))
    return resolved


def sweep(directory, api, admissions, *, backend=allocator):
    """Validate the complete local policy before acting. Retry failures on the next pass."""
    entries = tuple(admissions)
    fixed = [a.uid for a in entries if a.uid != 'first']
    require(entries and len(set(fixed)) == len(fixed))
    require(len({(a.namespace, a.claim) for a in entries}) == len(entries))
    for entry in entries:
        entry.validate()
    results = {}
    for a in entries:
        key = a.uid if a.uid != 'first' else f'{a.namespace}/{a.claim}'
        try:
            pvc = api(f'/api/v1/namespaces/{a.namespace}/persistentvolumeclaims/{a.claim}')
            quantity = pvc['spec']['resources']['requests']['storage']
            match = re.fullmatch(r'([1-9][0-9]{0,12})(Mi|Gi|Ti|Pi|Ei)', quantity)
            if match is None:
                raise ValueError('unsupported storage quantity')
            size = int(match[1]) << (10 * 'MGTPE'.index(match[2][0]))
            require(16 <= size <= a.ceiling_mib)
            class_uid = a.class_uid
            if a.uid == 'first':
                require(pvc['metadata']['uid'] not in fixed)
                a = first_claim(directory, api, a, pvc)
            meta = pvc['metadata']
            require((meta['namespace'], meta['name'], meta['uid']) == (a.namespace, a.claim, a.uid))
            volume = reconcile(directory, api, a.environment, a.driver, a.storage_class, a.namespace,
                               a.claim, a.uid, size, server=a.server, wired_integrity=a.wired_integrity, backend=backend,
                               ext4=a.ext4, class_uid=class_uid)
            results[a.uid] = {'pv': volume['metadata']['uid'], 'mib': size}
        except Exception as exc:
            # Avoid logging request headers, credentials or API response bodies.
            results[key] = {'error': type(exc).__name__}
    return results


def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def controller_members(policy: dict[str, Any], spec: dict[str, Any], scope: str):
    """Bind each ordered block admission to exactly one publication before staging."""
    from eyrie_block import DRIVER, PEERS, Publication, validate_group

    claims: list[dict[str, Any]] = policy['claims']
    require(policy['environment'] == scope and type(claims) is list and 1 <= len(claims) <= 32)
    grouped = len(claims) > 1
    if grouped:
        require(scope == 'production' and set(spec) - {'cfg'} == {'members', 'class', 'series', 'renew'})
        rows: list[dict[str, Any]] = spec['members']
        require(type(rows) is list and len(rows) == len(claims))
        require(all(set(row) == {'publication', 'consumer'} for row in rows))
        common = {key: value for key, value in spec.items() if key != 'members'}
        rows = [dict(common, **row) for row in rows]
        namespaces = {'default', 'joyride', 'test'}
    else:
        require('members' not in spec)
        rows = [spec]
        namespaces = {'production': {'default'}, 'test': {'test'}}[scope]
    entries = [Admission(environment=scope, **claim) for claim in claims]
    for entry, row in zip(entries, rows):
        entry.validate()
        require(entry.namespace in namespaces and entry.storage_class == f'roost-{scope}-block')
        require(entry.driver == DRIVER and entry.ext4 and entry.uid != 'first')
        require(entry.uid == row['publication']['claim_uid'])
    if grouped:
        require(len({(e.namespace, e.claim) for e in entries}) == len(entries))
        require(len({(e.namespace, row['consumer']['pod']) for e, row in zip(entries, rows)}) == len(entries))
        require(len({row['consumer']['driver_uid'] for row in rows}) == 1)
        for node in PEERS:
            peers = [row['consumer']['workers'][node] for row in rows]
            require(len({(peer['node_uid'], peer['csinode_uid']) for peer in peers}) == 1)
            validate_group([replace(Publication(**row['publication']), node=node, pod_uid='receipt') for row in rows], node)
    return list(zip(entries, rows))


def load_policy(config, state):
    """Only local administrators supply policy, CA, token and ledger directories."""
    for path in (config, state, config / 'policy.json', config / 'ca.crt', config / 'token'):
        info = path.lstat()
        directory = path in (config, state)
        require(stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
        require(info.st_uid == 0 and not info.st_mode & 0o077)
    policy = json.loads((config / 'policy.json').read_text(), object_pairs_hook=unique)
    require(set(policy) == {'host', 'port', 'cluster_uid', 'environment', 'claims'})
    require(re.fullmatch(r'[a-z0-9][a-z0-9.-]*[a-z0-9]', policy['host']))
    require(type(policy['port']) is int and 0 < policy['port'] < 65536)
    api = StorageAPI(policy['host'], policy['port'], str(config / 'ca.crt'), config / 'token')
    cluster = api('/api/v1/namespaces/kube-system')['metadata']
    require(cluster['uid'] == policy['cluster_uid'] and not cluster.get('deletionTimestamp'))
    entries = [Admission(environment=policy['environment'], **item) for item in policy['claims']]
    return api, entries


def run(config, state, *, backend=allocator):
    api, entries = load_policy(config, state)
    return sweep(state, api, entries, backend=backend)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        report = run(Path('/etc/eyrie-controller'), Path('/var/lib/eyrie-controller'))
    except Exception as error:
        raise SystemExit(type(error).__name__) from None
    print(json.dumps(report, sort_keys=True))
    raise SystemExit(int(any('error' in result for result in report.values())))
