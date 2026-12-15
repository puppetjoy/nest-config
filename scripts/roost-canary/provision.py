"""Single-pass reconciler. Only create retained volumes for two pinned PVCs."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import struct
import subprocess as sp
import sys
import tempfile
import time
from publish_guard import DRIVER, NS, UUID

BIN = Path('build/roost-bin').resolve()
KINDS = {'files': ('ReadWriteMany', 'nfs4'), 'block': ('ReadWriteOnce', 'ext4')}
IDENTITY = 'storage.kubernetes.io/csiProvisionerIdentity'
EYRIE = '70772eca-3281-416b-bf8c-95890553dedc'


def require(ok, reason):
    if not ok:
        raise PermissionError(reason)


def create(resource, dry=True):
    endpoints = {
        'Namespace': '/api/v1/namespaces',
        'CSIDriver': '/apis/storage.k8s.io/v1/csidrivers',
        'StorageClass': '/apis/storage.k8s.io/v1/storageclasses',
        'PersistentVolumeClaim': f'/api/v1/namespaces/{NS}/persistentvolumeclaims',
        'PersistentVolume': '/api/v1/persistentvolumes',
    }
    # Strict server validation without depending on the aggregated OpenAPI v2 document.
    url = endpoints[resource['kind']] + '?fieldValidation=Strict' + ('&dryRun=All' if dry else '')
    return json.loads(sp.check_output(['kubectl', '--request-timeout=12s', 'create', '--raw', url, '-f', '-'],
                                      input=json.dumps(resource).encode()))


def api(*args):
    output = sp.check_output(['kubectl', '--request-timeout=10s', *args, '-o', 'json'])
    return json.loads(output) if output else {}


def eligible(kind, uid, ns, sc, claim):
    mode, fs = KINDS[kind]
    name = NS + '-' + kind
    require(UUID.fullmatch(uid) and UUID.fullmatch(ns), 'pin')
    require(sc['metadata']['name'] == name and sc['provisioner'] == DRIVER and
            sc['parameters'] == {'kind': kind, 'csi.storage.k8s.io/fstype': fs} and
            sc['reclaimPolicy'] == 'Retain' and sc['volumeBindingMode'] == 'Immediate' and
            not any(sc.get(k) for k in ('mountOptions', 'allowedTopologies', 'allowVolumeExpansion')) and
            not any(k.endswith('/is-default-class') for k in sc['metadata'].get('annotations', {})), 'class')
    m = claim['metadata']
    require((m['namespace'], m['name'], m['uid']) == (NS, kind, uid) and
            m['annotations']['volume.kubernetes.io/storage-provisioner'] == DRIVER and
            not any(x['metadata'].get('deletionTimestamp') for x in (sc, claim)), 'claim identity')
    require(claim['spec'] == {'accessModes': [mode], 'resources': {'requests': {'storage': '32Mi'}},
                              'storageClassName': name, 'volumeMode': 'Filesystem'} and
            claim['status']['phase'] == 'Pending', 'not a new claim')


def pending(kind, uid, ns):
    require(api('get', 'ns', 'kube-system')['metadata']['uid'] == EYRIE, 'wrong cluster')
    meta = api('get', 'ns', NS)['metadata']
    require(meta['uid'] == ns and not meta.get('deletionTimestamp'), 'namespace')
    require(not api('get', 'pods', '-n', NS)['items'], 'unexpected consumer')
    sc = api('get', 'sc', NS + '-' + kind)
    claim = api('get', 'pvc', kind, '-n', NS)
    eligible(kind, uid, ns, sc, claim)
    require(api('get', 'pv', 'pvc-' + uid, '--ignore-not-found') == {}, 'PV exists')
    return sc['metadata']['uid'], claim['metadata']['resourceVersion']


def allocate(kind, uid, *guid):
    args = ['bolt', 'script', 'run', 'scripts/roost-canary/allocate.py', 'verify' if guid else 'create',
            kind, uid, *guid, '--targets', 'kestrel', '--run-as', 'root', '--format', 'json']
    proc = sp.run(args, stdout=sp.PIPE, timeout=38, check=False)
    if proc.returncode:
        print(args, proc.stdout.decode(), file=sys.stderr)
        raise RuntimeError('Bolt allocation failed')
    entry, = json.loads(proc.stdout)['items']
    require(entry['status'] == 'success' and entry['target'] == 'kestrel', 'Bolt result')
    result = json.loads(entry['value']['stdout'])
    require(result['dataset'] == f'roost/eyrie/test/{kind}/pvc-{uid}' and result['quota'] == 64 << 20 and
            (not guid or guid == (result['guid'],)), 'allocation')
    return result


@contextmanager
def process(args, cwd):
    with sp.Popen(args, cwd=cwd, stdout=sp.PIPE, env={}, umask=0o077) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.kill()


def request(pins, kind, callback):
    name = 'pvc-' + pins[kind]
    with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as broker:
        broker.bind(tmp + '/alloc.sock')
        broker.listen(1)
        broker.settimeout(6)
        with process([BIN / 'controller', *['pvc-' + pins[k] for k in KINDS]], tmp) as server, \
                process([BIN / 'claim', tmp + '/csi.sock', kind, name], tmp) as client:
            conn, _ = broker.accept()
            with conn:
                conn.settimeout(3)
                peer = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                require(peer[:2] == (server.pid, os.getuid()), 'peer')
                with conn.makefile('rb') as stream:
                    require(json.loads(stream.readline(128)) == [kind, name], 'controller request')
                result = callback(kind, pins[kind])
                conn.sendall(json.dumps(result).encode() + b'\n')
            data, _ = client.communicate(timeout=5)
            handle = f'test:{kind}:{name}:' + result['guid']
            require(client.returncode == 0 and data.decode().strip() == handle, 'CSI result')
            return handle


def volume(kind, uid, ns, handle):
    mode, fs = KINDS[kind]
    return {'apiVersion': 'v1', 'kind': 'PersistentVolume',
            'metadata': {'name': 'pvc-' + uid, 'annotations': {'pv.kubernetes.io/provisioned-by': DRIVER}},
            'spec': {'persistentVolumeReclaimPolicy': 'Retain', 'accessModes': [mode], 'volumeMode': 'Filesystem',
                     'capacity': {'storage': '32Mi'}, 'storageClassName': NS + '-' + kind,
                     'claimRef': {'apiVersion': 'v1', 'kind': 'PersistentVolumeClaim', 'name': kind,
                                  'namespace': NS, 'uid': uid},
                     'csi': {'driver': DRIVER, 'volumeHandle': handle, 'fsType': fs, 'volumeAttributes': {IDENTITY: ns}},
                     'nodeAffinity': {'required': {'nodeSelectorTerms': [{'matchExpressions': [
                         {'key': 'kubernetes.io/hostname', 'operator': 'In', 'values': ['eagle', 'kite']}]}]}}}}


def verify_bound(kind, uid, ns):
    claim = api('get', 'pvc', kind, '-n', NS)
    v = api('get', 'pv', 'pvc-' + uid)
    handle = v['spec']['csi']['volumeHandle']
    guid = handle.split(':')[-1]
    require(handle == f'test:{kind}:pvc-{uid}:{guid}' and guid.isascii() and guid.isdigit() and
            0 < int(guid) < 2**64 and str(int(guid)) == guid, 'invalid handle')
    require(claim['metadata']['uid'] == uid and claim['spec']['volumeName'] == 'pvc-' + uid and
            claim['status']['phase'] == v['status']['phase'] == 'Bound' and
            not any(x['metadata'].get('deletionTimestamp') for x in (claim, v)) and
            v['spec'] == volume(kind, uid, ns, handle)['spec'], 'binding mismatch')
    allocate(kind, uid, guid)
    return handle


def main(ns, files, block):
    pins = {'files': files, 'block': block}
    require(len(set(pins.values())) == 2 and all(UUID.fullmatch(i) for i in (ns, files, block)), 'pins')
    require(api('get', 'ns', 'kube-system')['metadata']['uid'] == EYRIE and
            api('get', 'ns', NS)['metadata']['uid'] == ns, 'cluster or namespace')
    versions = {}
    for k, u in pins.items():
        if api('get', 'pvc', k, '-n', NS)['status']['phase'] == 'Bound':
            print('verified', verify_bound(k, u, ns), flush=True)
        else:
            versions[k] = pending(k, u, ns)
    for kind in versions:
        uid = pins[kind]
        require(pending(kind, uid, ns) == versions[kind], 'changed before allocation')
        handle = request(pins, kind, allocate)
        print(handle, flush=True)
        allocate(kind, uid, handle.split(':')[-1])
        pv = volume(kind, uid, ns, handle)
        preview = create(pv)
        require(preview['spec'] == pv['spec'], 'admission changed PV')
        require(pending(kind, uid, ns) == versions[kind], 'changed before binding')
        created = create(pv, dry=False)
        for _ in range(30):
            actual = api('get', 'pv', 'pvc-' + uid)
            claim = api('get', 'pvc', kind, '-n', NS)
            require(created['metadata']['uid'] == actual['metadata']['uid'] and
                    claim['metadata']['uid'] == uid and actual['spec'] == pv['spec'], 'binding drift')
            if actual['status']['phase'] == claim['status']['phase'] == 'Bound' and claim['spec']['volumeName'] == 'pvc-' + uid:
                print(kind, 'Bound Retain', flush=True)
                break
            time.sleep(1)
        else:
            raise TimeoutError('binding')


if __name__ == '__main__':
    main(*sys.argv[1:])