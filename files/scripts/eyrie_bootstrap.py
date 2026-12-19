#!/usr/bin/python3 -IB
"""Enroll once with operator access. Exchange locally without a kubeconfig."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import socket
import stat
import subprocess
import sys
import tempfile
import time
import uuid

if __name__ == '__main__':
    sys.path.insert(0, '/usr/local/lib/eyrie-storage')
from eyrie_api import ApiError, StorageAPI
from eyrie_block import unique
from eyrie_provision import require

ROOT = Path('/srv/eyrie/keys')
CLUSTER = '70772eca-3281-416b-bf8c-95890553dedc'
CA = '9bae83360f5ce50cae5fde9c19f81310d88e3de7413493d5fdb559a9527f74fa'
PREFIX = 'kubernetes.io/service-account.'


def check_host():
    require(os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'kestrel')
    for path in (ROOT.parent, ROOT):
        info = path.lstat()
        require(info.st_uid == info.st_gid == 0 and info.st_mode == stat.S_IFDIR | 0o700)
    def query(*args):
        return subprocess.check_output(args, text=True, timeout=10).strip()
    require(query('findmnt', '-nro', 'SOURCE', '-T', ROOT) == 'kestrel/crypt/srv')
    require(query('zfs', 'get', '-Hp', '-o', 'value', 'encryption', 'kestrel/crypt/srv') == 'aes-128-gcm')
    require(query('findmnt', '-nro', 'FSTYPE', '-M', '/run') == 'tmpfs')


def identity(series, uid, receipt):
    require(re.fullmatch('[a-f0-9]{32}', series))
    ids = receipt.split(',')
    require(len(ids) == 4 and len(set(ids + [uid])) == 5)
    require(all(str(uuid.UUID(key)) == key for key in ids + [uid]))
    return dict(series=series, account=uid, bootstrap=ids[0], secret=ids[-1], receipt=receipt)


def fetch(pin):
    name = 'roost-boot-' + pin['series']
    raw = subprocess.check_output(['/usr/sbin/runuser', '-u', 'joy', '--', '/usr/sbin/kubectl',
                                   '--kubeconfig=/nest/home/kubeconfigs/eyrie.conf', '--request-timeout=15s',
                                   '-n', 'kube-system', 'get', 'secret', name, '-o', 'json'],
                                  stderr=subprocess.DEVNULL, timeout=25)
    item = json.loads(raw, object_pairs_hook=unique)
    meta = item['metadata']
    require(item['type'] == 'kubernetes.io/service-account-token' and not meta.get('deletionTimestamp'))
    require((meta['uid'], meta['namespace'], meta['name']) == (pin['secret'], 'kube-system', name))
    annotations = meta['annotations']
    require(annotations[PREFIX + 'name'] == name and annotations[PREFIX + 'uid'] == pin['bootstrap'])
    require(annotations['eyrie.nest/attachment-uid'] == pin['account'])
    return dict(pin=pin, ca=item['data']['ca.crt'], token=item['data']['token'])


def claims(token):
    require(len(token) <= 4096 and re.fullmatch(rb'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', token))
    payload = token.split(b'.')[1]
    return json.loads(base64.urlsafe_b64decode(payload + b'=' * (-len(payload) % 4)), object_pairs_hook=unique)


def exchange(record, pin):
    require(record['pin'] == pin)
    ca = base64.b64decode(record['ca'], validate=True)
    require(hashlib.sha256(ca).hexdigest() == CA)
    token = base64.b64decode(record['token'], validate=True)
    boot = 'roost-boot-' + pin['series']
    target = 'roost-production-attach-' + pin['series']
    data = claims(token)
    require(data['sub'] == 'system:serviceaccount:kube-system:' + boot)
    require(data['kubernetes.io/serviceaccount/service-account.uid'] == pin['bootstrap'])
    require(data['kubernetes.io/serviceaccount/secret.name'] == boot)
    with tempfile.TemporaryDirectory(dir='/run') as folder:
        path = Path(folder)
        (path / 'ca').write_bytes(ca)
        (path / 'boot').write_bytes(token)
        api = StorageAPI('control-plane.eyrie', 6443, str(path / 'ca'), path / 'boot')
        for route in ('kube-system/secrets/' + boot, 'default/persistentvolumeclaims', 'default/serviceaccounts/' + target):
            try:
                api('/api/v1/namespaces/' + route)
            except ApiError as error:
                require(error.status == 403)
            else:
                raise RuntimeError('unexpected bootstrap privilege')
        reply = api('/api/v1/namespaces/default/serviceaccounts/' + target + '/token',
                    dict(apiVersion='authentication.k8s.io/v1', kind='TokenRequest',
                         metadata=dict(uid=pin['account']), spec=dict(expirationSeconds=900)))
        short = reply['status']['token'].encode('ascii')
        candidate = claims(short)
        require(candidate['sub'] == 'system:serviceaccount:default:' + target)
        require(candidate['kubernetes.io'] == dict(namespace='default', serviceaccount=dict(name=target, uid=pin['account'])))
        require(time.time() + 800 < candidate['exp'] <= time.time() + 930)
        (path / 'short').write_bytes(short)
        probe = StorageAPI('control-plane.eyrie', 6443, str(path / 'ca'), path / 'short')
        cluster = probe('/api/v1/namespaces/kube-system')['metadata']
        require(cluster['uid'] == CLUSTER and not cluster.get('deletionTimestamp'))
        return ca, short


def load(pin):
    check_host()
    path = ROOT / ('attacher-' + pin['series'])
    info = path.lstat()
    require(info.st_uid == info.st_gid == 0 and info.st_mode == stat.S_IFREG | 0o600)
    require(info.st_nlink == 1 and 0 < info.st_size < 16384 and info.st_dev == ROOT.stat().st_dev)
    return exchange(json.loads(path.read_bytes(), object_pairs_hook=unique), pin)


def manage(action, series, uid, receipt):
    pin = identity(series, uid, receipt)
    if action == 'check':
        load(pin)
        return
    require(action in ('preview', 'retain'))
    check_host()
    path = ROOT / ('attacher-' + series)
    require(not os.path.lexists(path))
    record = fetch(pin)
    exchange(record, pin)
    if action == 'retain':
        with tempfile.NamedTemporaryFile(dir=ROOT) as stream:
            stream.write(json.dumps(record).encode())
            stream.flush()
            os.fsync(stream.fileno())
            os.link(stream.name, path)
        fd = os.open(ROOT, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        load(pin)


if __name__ == '__main__':
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.umask(0o077)
    os.environ['PATH'] = '/usr/sbin:/usr/bin:/sbin:/bin'
    try:
        manage(*sys.argv[1:])
    except Exception as error:
        import traceback
        print(type(error).__name__, [line for _, line in traceback.walk_tb(error.__traceback__)], file=sys.stderr)
        raise SystemExit(1) from None
    print('verified', sys.argv[1])
