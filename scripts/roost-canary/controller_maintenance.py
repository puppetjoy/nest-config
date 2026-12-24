#!/usr/bin/python3 -IB
"""One retained mixed-boot series. No worker control, target grants or service starts."""
import base64
import fcntl
import hashlib
import inspect as reflection
import json
import os
from pathlib import Path
import re
import resource
import runpy
import sqlite3
import stat
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from types import SimpleNamespace
import uuid

if __name__ == '__main__':
    sys.path.insert(0, '/usr/local/lib/eyrie-storage')
import eyrie_bootstrap as bootstrap
from eyrie_api import ApiError
from eyrie_attachment import Attachment
from eyrie_block import DRIVER, PEERS, Publication, grouped_session, private, unique
from eyrie_controller import binding, boot_id, cold_fence, forget, ledger, resume_release
from eyrie_provision import require
from eyrie_supervisor import controller_members, load_policy

CONFIG = Path('/etc/eyrie-controller')
STATE = Path('/var/lib/eyrie-controller')
ROOT = Path('/run/eyrie-attach')
STORE = bootstrap.ROOT / 'controller'
CLASS = 'roost-production-block'
SCOPE = {'default': ('bitwarden-roost-db', 'bitwarden-mariadb-0', 'LOGGED_IN'),
         'test': ('joyride-test-cnpg-1', 'joyride-test-cnpg-1', 'FREE'),
         'joyride': ('joyride-cnpg-1', 'joyride-cnpg-1', 'FREE')}


def run(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique)


def put(path, raw):
    with path.open('xb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    require(private(path.parent, path.name) == raw)


@contextmanager
def lock(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(os.path.samestat(os.fstat(fd), path.lstat()))
        yield
    finally:
        os.close(fd)


def validate(spec, fresh):
    require(set(spec) == {'worker', 'controller', 'series', 'kite', 'kestrel', 'previous', 'claims'})
    require(all(re.fullmatch('[a-f0-9]{32}', spec[k]) for k in ('worker', 'controller', 'series')))
    boots = [spec[k] for k in ('kite', 'kestrel', 'previous')] + ([fresh] if fresh is not None else [])
    require(len(set(boots)) == len(boots) and all(str(uuid.UUID(x)) == x for x in boots))
    rows: dict[str, dict] = spec['claims']
    require(isinstance(rows, dict) and len(rows) == 3 and {r['namespace'] for r in rows.values()} == SCOPE.keys())
    for row in rows.values():
        require(set(row) == set('pv guid pod attachment mib seq sid dev state namespace claim name'.split()))
        require((row['claim'], row['name'], row['state']) == SCOPE[row['namespace']])
        require(all(type(row[k]) is int and row[k] > 0 for k in ('seq', 'sid', 'mib')))
        require(re.fullmatch('[0-9]+:[0-9]+', row['dev']))
        require(all(str(uuid.UUID(row[k])) == row[k] for k in ('pod', 'attachment')))
    for field in ('pod', 'attachment', 'seq', 'sid', 'dev'):
        require(len({row[field] for row in rows.values()}) == 3)


def unit(spec, active):
    fields = dict(line.split('=', 1) for line in run('systemctl', 'show', 'eyrie-attach.service',
                  '-p', 'InvocationID,MainPID,ActiveState,Result,ExecMainStatus,DropInPaths,NeedDaemonReload').splitlines())
    require(fields['InvocationID'] == spec['controller'] and not fields['DropInPaths'] and fields['NeedDaemonReload'] == 'no')
    if active:
        require(fields['ActiveState'] == 'active' and int(fields['MainPID']) > 1)
    else:
        require([fields[k] for k in ('ActiveState', 'MainPID', 'Result', 'ExecMainStatus')] == ['failed', '0', 'exit-code', '1'])


def empty():
    from eyrie_lio import lio
    root = lio.RTSRoot()
    require(not list(root.targets) and not list(root.sessions) and not list(root.storage_objects))
    require(not run('ss', '-Hlt', 'sport = :42460'))


def pods():
    # The narrow service account can only GET named Pods. Do not expand its RBAC.
    def get(*args):
        return run('/usr/sbin/runuser', '-u', 'joy', '--', '/usr/sbin/kubectl',
                   '--kubeconfig=/nest/home/kubeconfigs/eyrie.conf', '--request-timeout=15s', *args)
    require(get('get', 'namespace', 'kube-system', '-o', 'jsonpath={.metadata.uid}') == bootstrap.CLUSTER)
    for namespace in SCOPE:
        result = decode(get('get', '--raw=/api/v1/namespaces/' + namespace + '/pods'))
        require(not result['metadata'].get('continue'))
        for pod in result['items']:
            require(pod['metadata']['namespace'] == namespace)
            yield pod


def absent(api, path):
    try:
        api(path)
    except ApiError as error:
        require(error.status == 404)
    else:
        raise RuntimeError('expected exact object disappearance')


def expected(spec, members, key, attach):
    rows = spec['claims']
    require(len(members) == 3 and {entry.uid for entry, _ in members} == rows.keys())
    group = [replace(Publication(**item['publication']), node='kite', pod_uid='receipt') for _, item in members]
    tickets = {}
    for (entry, item), pin in zip(members, group):
        row = rows[entry.uid]
        require((entry.namespace, entry.claim, item['consumer']['pod']) == (row['namespace'], row['claim'], row['name']))
        require((pin.guid, pin.pv_uid, pin.mib) == (row['guid'], row['pv'], row['mib']))
        require(item['publication']['node'] == 'scheduler' and item['publication']['pod_uid'] == 'template')
        actual = replace(pin, pod_uid=row['pod'])
        grant, secret = grouped_session(actual, key, row['attachment'], group)
        ticket, _ = attach.ticket_for(actual, grant, secret, entry, row['attachment'])
        tickets[entry.namespace] = ticket
    return tickets, group


def listed_attachments(api) -> Iterator[dict]:
    # Typed list items omit the TypeMeta returned by a named GET.
    listing = api(Attachment.collection)
    require(listing.get('kind') == 'VolumeAttachmentList' and listing.get('apiVersion') == 'storage.k8s.io/v1')
    require(not listing['metadata'].get('continue'))
    for obj in listing['items']:
        require('kind' not in obj and 'apiVersion' not in obj)
        yield dict(obj, kind='VolumeAttachment', apiVersion=listing['apiVersion'])


def observe(api, spec, tickets, fresh, peer):
    active = fresh is None
    node = api('/api/v1/nodes/kite')
    require(node['metadata']['uid'] == peer['node_uid'] and not node['metadata'].get('deletionTimestamp'))
    require(node['status']['nodeInfo']['bootID'] == (spec['kite'] if active else fresh))
    if not active:
        require(node['spec'].get('unschedulable') is True)
    found = []
    for pod in pods():
        meta = pod['metadata']
        t = tickets[meta['namespace']]
        if any(v.get('persistentVolumeClaim', {}).get('claimName') == t.claim for v in pod['spec'].get('volumes', [])):
            require(active and meta['uid'] == spec['claims'][t.claim_uid]['pod'])
            found.append(t.namespace)
    require(sorted(found) == (sorted(tickets) if active else []))
    related = [v for v in listed_attachments(api) if v['spec']['attacher'] == DRIVER or
               v['spec']['source'].get('persistentVolumeName') in {t.volume for t in tickets.values()}]
    result = {}
    with closing(sqlite3.connect(f'file:{STATE}/claims.db?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        records = {claim: (guid, identity, fenced) for claim, guid, identity, fenced in
                   db.execute('SELECT claim,guid,identity,fenced FROM attachments')}
        boots = dict(db.execute('SELECT identity,boot FROM attachment_boot'))
        require(records.keys() <= spec['claims'].keys() and boots.keys() == {r[1] for r in records.values()})
        for ns, t in tickets.items():
            row = spec['claims'][t.claim_uid]
            identity = binding(db, t, 'production', CLASS)
            t._bound(api)
            require(api('/api/v1/persistentvolumes/' + t.volume)['spec']['storageClassName'] == CLASS)
            path = f'/api/v1/namespaces/{ns}/pods/' + row['name']
            if active:
                obj = api(path)
                require(obj['metadata']['uid'] == row['pod'] and not obj['metadata'].get('deletionTimestamp'))
                require(obj['spec']['nodeName'] == 'kite')
            else:
                absent(api, path)
            matches = [v for v in related if v['metadata']['name'] == t.name]
            if t.claim_uid not in records:
                require(not active and not matches)
                absent(api, t.path)
                result[ns] = 'gone'
                continue
            guid, original, fenced = records[t.claim_uid]
            require((guid, original) == (t.guid, identity))
            require(boots[identity] == spec['kestrel' if ns == 'default' else 'previous'])
            require(not active or not fenced)
            if not matches:
                require(fenced == 1)
                absent(api, t.path)
                result[ns] = 'missing'
                continue
            obj, = matches
            related.remove(obj)
            require(obj == api(t.path))
            status = obj['status']
            attached = status.get('attached', False)
            require(type(attached) is bool and (attached or fenced == 1))
            require(not status.get('attachError') and not status.get('detachError'))
            require(status.get('attachmentMetadata', {}) == (t._context() if attached else {}))
            meta, finals = t._protected(api, not active, attached)
            require(finals == [t.finalizer] and meta['resourceVersion'] == obj['metadata']['resourceVersion'])
            result[ns] = 'fenced' if fenced else 'live'
        require(not related)
    return result


def release(api, ticket, missing, inspect):
    # A finalizer PATCH may have committed even if its response was lost.
    # Never forget on an API error: insist on both list and named readback.
    def checked(path, body=None, *, patch=False):
        if patch:
            require(inspect() == 'fenced')
        reply = api(path, body, patch=patch)
        if patch and path == ticket.path:
            require(inspect() == 'missing')
        return reply

    if missing:
        require(inspect() == 'missing')
        with ledger(STATE) as db:
            forget(db, ticket, binding(db, ticket, 'production', CLASS))
    else:
        resume_release(STATE, checked, 'production', CLASS, ticket)


def step(action, api, tickets, group, spec, inspect, proof, probe):
    states = inspect()
    maria = states.pop('default')
    if action == 'finish-maria':
        require(maria in ('fenced', 'missing') and set(states.values()) == {'live'})
        ns = 'default'
    else:
        require(maria == 'gone')
        if action in ('offline', 'rearm'):
            require(set(states.values()) == {'gone'})
            for ns in states:
                require(private(proof, ns) == tickets[ns].uid.encode())
            return
        verb, ns = action.split('-')
        require(ns in states and verb in ('fence', 'release'))
        other = 'joyride' if ns == 'test' else 'test'
        require(states[other] == ('live' if ns == 'test' else 'gone'))
        if ns == 'joyride':
            require(private(proof, other) == tickets[other].uid.encode())
        if verb == 'fence':
            require(states[ns] == 'live')
            @contextmanager
            def exclusive(ticket, size):
                with probe(ticket, size) as uid:
                    require(inspect()[ns] == 'live')
                    yield uid
                    require(inspect()[ns] == 'live')

            cold_fence(STATE, api, replace(tickets[ns], receipt=None), spec['previous'], exclusive, group=group)
            require(inspect()[ns] == 'fenced')
            return
        require(states[ns] in ('fenced', 'missing'))
    ticket = tickets[ns]
    with probe(ticket, spec['claims'][ticket.claim_uid]['mib'] << 20) as uid:
        require(uid == ticket.uid)
        state = inspect()[ns]
        require(state == (maria if ns == 'default' else states[ns]))
        if ns != 'default':
            if not os.path.lexists(proof / ns):
                require(state == 'fenced')
                put(proof / ns, ticket.uid.encode())
            require(private(proof, ns) == ticket.uid.encode())
        release(api, ticket, state == 'missing', lambda: inspect()[ns])
    require(inspect()[ns] == 'gone')

def runtime(root, spec, stage, members, keys, consumed):
    series = spec['series'].encode()
    top = {'production-series': series, 'retained': series, 'sessions': b'until-drain', 'independent': b'grouped',
           'idle-seconds': b'until-drain', 'cfg': stage['cfg'].encode(), 'renew.json': json.dumps(stage['renew']).encode()}
    old = {'start-requested': series, 'cold-start': spec['kestrel'].encode()} if consumed else {}
    for name, value in {**top, **old}.items():
        require(private(root, name) == value)
    if consumed:
        marker = (root / 'started').lstat()
        require(stat.S_ISREG(marker.st_mode) and marker.st_size == marker.st_uid == 0 and marker.st_nlink == 1)
    slots = {}
    for entry, item in members:
        volume = 'pvc-' + entry.uid
        directory = root / volume
        values = dict(keys, **{'class': stage['class'].encode(), 'publication.json': json.dumps(item['publication']).encode(),
                               'consumer.json': json.dumps(item['consumer']).encode()})
        names = {child.name for child in directory.iterdir()}
        require(names == set(values) or (consumed and names == set(values) - {'consumer.json'}))
        require(all(private(directory, name) == values[name] for name in names))
        slots[volume] = values
    require({child.name for child in root.iterdir()} == set(top) | set(old) | set(slots) | ({'started'} if consumed else set()))
    return top, slots


def stage_new(spec, stage, members, keys, top, slots, proof, archive):
    pending = proof / 'next'
    if not os.path.lexists(archive):
        pending.mkdir(mode=0o700)
        for name, raw in top.items():
            put(pending / name, raw)
        for volume, files in slots.items():
            (pending / volume).mkdir(mode=0o700)
            for name, raw in files.items():
                put(pending / volume / name, raw)
        runtime(pending, spec, stage, members, keys, False)
        ROOT.rename(archive)
    # If interrupted between renames, only finish an exact previously staged tree.
    if not os.path.lexists(ROOT):
        runtime(pending, spec, stage, members, keys, False)
        pending.rename(ROOT)
    require(not os.path.lexists(pending))
    runtime(ROOT, spec, stage, members, keys, False)
    runtime(archive, spec, stage, members, keys, True)


def refresh(bundle, active):
    # Use the retained, UID-scoped exchange, not restore or a long-lived service token.
    stage = bundle['stage']
    pin = stage['renew']
    require(pin == dict(cluster_uid=bootstrap.CLUSTER, namespace='default', uid=pin['uid'],
                        name='roost-production-attach-' + stage['series']))
    policy = bundle['policy']
    require((policy['host'], policy['port'], policy['cluster_uid']) == ('control-plane.eyrie', 6443, bootstrap.CLUSTER))
    ca, token = bootstrap.load(bootstrap.identity(stage['series'], pin['uid'], bundle['bootstrap_receipt']))
    require(private(CONFIG, 'ca.crt') == ca)
    if not active:
        old = private(CONFIG, 'token')
        require(not os.path.lexists(CONFIG / 'token.new'))
        path = CONFIG / 'maintenance-token'
        put(path, token)
        require(private(CONFIG, 'token') == old)
        path.replace(CONFIG / 'token')
        require(private(CONFIG, 'token') == token)


def recover(action, spec, fresh, attach, original):
    from eyrie_lio import cold_probe
    require('group' in reflection.signature(cold_fence).parameters)
    active = action == 'seal'
    require(active == (fresh is None))
    validate(spec, fresh)
    bootstrap.check_host()
    require(Path('/proc/self/ns/mnt').samefile('/proc/1/ns/mnt'))
    require(boot_id() == spec['kestrel'] == private(STORE, 'boot').decode())
    require(private(STORE, 'production-series') == spec['series'].encode() and not os.path.lexists(STORE / 'disabled'))
    raw = private(STORE, 'bundle')
    bundle = decode(raw)
    dataset = 'roost/eyrie/production/block/pvc-' + bundle['state_uid']
    require(STATE.is_mount() and stat.S_ISREG((STATE / 'claims.db').lstat().st_mode))
    require(run('findmnt', '-nro', 'SOURCE', '-M', STATE) == dataset)
    require(run('zfs', 'get', '-Hp', '-o', 'value', 'guid', dataset) == bundle['state_guid'])
    require(run('findmnt', '-nro', 'FSTYPE', '-T', CONFIG) == 'tmpfs')
    require(decode(private(CONFIG, 'policy.json')) == bundle['policy'])
    stage = decode(private(CONFIG, 'stage.json'))
    require(stage == dict(bundle['stage'], cfg=stage['cfg']) and stage['series'] == spec['series'])
    require(re.fullmatch(r'/run/roost-config\.[A-Za-z0-9]{8}', stage['cfg']) and CONFIG.samefile(stage['cfg']))
    members = controller_members(bundle['policy'], stage, 'production')
    keys = {'peer.' + node: private(STORE, 'peer.' + node) for node in PEERS}
    require(len(set(keys.values())) == 2 and all(len(value) == 32 for value in keys.values()))
    tickets, group = expected(spec, members, keys['peer.kite'], attach)
    proof = ROOT.with_suffix('.maintenance-' + spec['controller'])
    archive = proof / 'spent'
    root = archive if os.path.lexists(archive) else ROOT
    require(root == ROOT or action == 'rearm')
    seal = hashlib.sha256(original + raw + keys['peer.kite'] + keys['peer.eagle']).digest()
    with lock(root):
        unit(spec, active)
        top, slots = runtime(root, spec, stage, members, keys, True)
        logs = run('journalctl', '--no-pager', '-b', '-o', 'cat', '_SYSTEMD_INVOCATION_ID=' + spec['controller']).splitlines()
        maria = tickets['default']
        require(logs.count('Published ' + maria.uid) == 1)
        require(any(line.startswith('Slot failed ' + tickets['test'].claim_uid + ' ') for line in logs))
        if not active:
            empty()
            require(private(proof, 'seal') == seal)
            if os.path.lexists(proof / 'fresh'):
                require(private(proof, 'fresh') == fresh.encode())
        refresh(bundle, active)
        api, entries = load_policy(CONFIG, STATE)
        require(entries == [entry for entry, _ in members])
        storage = '/apis/storage.k8s.io/v1/'
        consumer = members[0][1]['consumer']
        for path, uid in [(storage + 'storageclasses/' + CLASS, stage['class']),
                          (storage + 'csidrivers/' + DRIVER, consumer['driver_uid'])]:
            meta = api(path)['metadata']
            require(meta['uid'] == uid and not meta.get('deletionTimestamp'))
        require(attach.renewal(CONFIG, root, api, entries) is not None)

        def inspect():
            return observe(api, spec, tickets, fresh, members[0][1]['consumer']['workers']['kite'])

        if active:
            require(set(inspect().values()) == {'live'})
            unit(spec, True)
            proof.mkdir(mode=0o700)
            put(proof / 'seal', seal)
            return
        states = inspect()
        if action == 'status':
            print(json.dumps(states, sort_keys=True))
            return
        if not os.path.lexists(proof / 'fresh'):
            put(proof / 'fresh', fresh.encode())
        if not os.path.lexists(proof / 'maria'):
            if states['default'] == 'gone':
                require(logs.count('Fenced and released ' + maria.uid) == 1)
            else:
                require(action == 'finish-maria' and states['default'] in ('fenced', 'missing'))
                require(any(line.startswith('Slot failed ' + maria.claim_uid + ' ') for line in logs))
            require(states['test'] == states['joyride'] == 'live')
            put(proof / 'maria', maria.uid.encode())
        require(private(proof, 'maria') == maria.uid.encode())
        step(action, api, tickets, group, spec, inspect, proof, cold_probe)
        empty()
        unit(spec, False)
        if action == 'rearm':
            require(set(inspect().values()) == {'gone'})
            stage_new(spec, stage, members, keys, top, slots, proof, archive)


if __name__ == '__main__':
    os.umask(0o077)
    os.environ['PATH'] = '/usr/sbin:/usr/bin:/sbin:/bin'
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    action, boot, encoded = sys.argv[1:]
    pins = base64.b64decode(encoded, validate=True)
    require(action in ('seal', 'status', 'finish-maria', 'fence-test', 'release-test', 'fence-joyride', 'release-joyride', 'offline', 'rearm'))
    attach = SimpleNamespace(**runpy.run_path('/usr/local/sbin/eyrie-attach'))
    with lock(STORE):
        if action == 'seal':
            recover(action, decode(pins), None if boot == '-' else boot, attach, pins)
        else:
            with lock(STATE / 'attacher.lock'):
                recover(action, decode(pins), boot, attach, pins)
    print('Verified', action)
