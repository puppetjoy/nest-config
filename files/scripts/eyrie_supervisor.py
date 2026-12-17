"""Reconcile only explicitly admitted claims. Run one pass per timer tick."""
import json
import os
import re
import stat
from pathlib import Path

from eyrie_api import StorageAPI
from dataclasses import dataclass

from eyrie_controller import allocator, reconcile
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

    def validate(self):
        check_transport(self.server, self.wired_integrity)
        require(type(self.ext4) is bool and (not self.ext4 or self.server is None))
        require(self.environment in ('test', 'production'))
        for value in (self.driver, self.storage_class, self.namespace, self.claim):
            require(len(value) <= 253 and all(re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label)
                                             for label in value.split('.')))
        require(re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', self.uid))
        if self.server is not None:
            require(re.fullmatch(r"[a-z0-9][a-z0-9.-]*[a-z0-9]", self.server))
        require(type(self.ceiling_mib) is int and 16 <= self.ceiling_mib < 2**43)


def sweep(directory, api, admissions, *, backend=allocator):
    """Validate the complete local policy before acting. Retry failures on the next pass."""
    entries = tuple(admissions)
    require(entries and len({a.uid for a in entries}) == len(entries))
    require(len({(a.namespace, a.claim) for a in entries}) == len(entries))
    for entry in entries:
        entry.validate()
    results = {}
    for a in entries:
        try:
            pvc = api(f'/api/v1/namespaces/{a.namespace}/persistentvolumeclaims/{a.claim}')
            meta = pvc['metadata']
            require((meta['namespace'], meta['name'], meta['uid']) == (a.namespace, a.claim, a.uid))
            quantity = pvc['spec']['resources']['requests']['storage']
            match = re.fullmatch(r'([1-9][0-9]{0,12})(Mi|Gi|Ti|Pi|Ei)', quantity)
            if match is None:
                raise ValueError('unsupported storage quantity')
            size = int(match[1]) << (10 * 'MGTPE'.index(match[2][0]))
            require(16 <= size <= a.ceiling_mib)
            volume = reconcile(directory, api, a.environment, a.driver, a.storage_class, a.namespace,
                               a.claim, a.uid, size, server=a.server, wired_integrity=a.wired_integrity, backend=backend, ext4=a.ext4)
            results[a.uid] = {'pv': volume['metadata']['uid'], 'mib': size}
        except Exception as exc:
            # Avoid logging request headers, credentials or API response bodies.
            results[a.uid] = {'error': type(exc).__name__}
    return results

def unique(pairs):
    require(len(dict(pairs)) == len(pairs))
    return dict(pairs)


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
