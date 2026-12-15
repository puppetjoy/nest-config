"""Offline gRPC round trips with a fixture allocator; no Bolt or API access."""
from copy import deepcopy
from pathlib import Path
import json
import tempfile
import uuid
import subprocess
import provision as p


def rejected(fn):
    try:
        fn()
    except PermissionError:
        return
    raise AssertionError('accepted negative case')


def fixture(kind, uid):
    return dict(dataset=f'roost/eyrie/test/{kind}/pvc-{uid}', guid='18446744073709551615', quota=64 << 20)


def items(stem):
    return json.loads(Path(__file__).with_name(stem + '.json').read_text())['items']


ns = str(uuid.uuid4())
pins = {kind: str(uuid.uuid4()) for kind in p.KINDS}
for claim, sc in zip(items('claims'), items('classes')[2:], strict=True):
    kind = claim['metadata']['name']
    uid = pins[kind]
    claim['metadata'].update(uid=uid, annotations={'volume.kubernetes.io/storage-provisioner': p.DRIVER})
    claim['status'] = {'phase': 'Pending'}
    p.eligible(kind, uid, ns, sc, claim)
    rejected(lambda: p.eligible(kind, ns, ns, sc, claim))
    for field, value in [('dataSource', {}), ('volumeName', 'foreign'), ('volumeMode', 'Block')]:
        wrong = deepcopy(claim)
        wrong['spec'][field] = value
        rejected(lambda: p.eligible(kind, uid, ns, sc, wrong))
    rejected(lambda: p.eligible(kind, uid, ns, dict(sc, reclaimPolicy='Delete'), claim))
    handle = p.request(pins, kind, fixture)
    assert p.request(pins, kind, fixture) == handle
    assert p.volume(kind, uid, ns, handle)['spec']['csi']['fsType'] == sc['parameters']['csi.storage.k8s.io/fstype']
    for bad in [dict(guid='18446744073709551616'), dict(dataset='foreign'), dict(quota=0)]:
        rejected(lambda: p.request(pins, kind, lambda k, u: fixture(k, u) | bad))
    with tempfile.TemporaryDirectory() as tmp, p.process([p.BIN / 'controller', *['pvc-' + u for u in pins.values()]], tmp):
        for name in ['pvc-' + ns, 'pvc-' + pins['block' if kind == 'files' else 'files']]:
            result = subprocess.run([p.BIN / 'claim', tmp + '/csi.sock', kind, name], env={}, capture_output=True, timeout=6)
            assert result.returncode != 0 and b'InvalidArgument' in result.stderr
    print(kind, 'passed')
