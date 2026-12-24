#!/usr/bin/env python3
"""Evidence checks and explicit temporary unpublish-only registration. No device access."""
from contextlib import ExitStack, contextmanager
import runpy
import select
import time
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import uuid

DRIVER = 'block.roost.eyrie'
STORE = Path('/var/lib/eyrie-publish')
LIVE = Path('/run/eyrie-publish')
FILES = {'production-series', 'sessions', 'publication.json', 'peer'}


def check(ok, why):
    if not ok:
        raise ValueError(why)


def unique(items):
    check(len(items) == len(dict(items)), 'duplicate key')
    return dict(items)


def run(*args):
    return subprocess.check_output(args, timeout=30, text=True).strip()


def canonical(value):
    check(str(uuid.UUID(value)) == value and uuid.UUID(value).int, 'bad UUID')
    return value


def private(path, empty=False):
    info = path.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and info.st_nlink == 1
          and not info.st_mode & 0o077 and (info.st_size == 0 if empty else 0 < info.st_size <= 16384), path)
    return path.read_bytes()


def snapshot():
    host = socket.gethostname().split('.')[0]
    check(host in ('kite', 'eagle'), 'wrong host')
    for path in (STORE, LIVE):
        if path == LIVE and not os.path.lexists(path):
            continue
        info = path.lstat()
        check(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o077, path)
    data = {name: private(STORE / name) for name in FILES}
    check(len(data['peer']) == 32 and data['sessions'] == b'until-drain', 'admission')
    used = []
    disabled = None
    for path in STORE.iterdir():
        if path.name in FILES | {'boot'}:
            continue
        if path.name == 'disabled':
            disabled = private(path).decode()
            continue
        check(path.name.startswith('used-'), path)
        used.append(canonical(path.name[5:]))
        private(path, empty=True)
    if LIVE.exists():
        check(all(private(LIVE / name) == data[name] for name in FILES), 'runtime drift')
    unit = dict(line.split('=', 1) for line in run('systemctl', 'show', 'eyrie-publish',
                '-p', 'ActiveState', '-p', 'InvocationID', '-p', 'LoadState').splitlines())
    check(unit['LoadState'] == 'loaded', 'unit missing')
    devices = json.loads(run('lsblk', '-Jdn', '-o', 'NAME,TRAN'))['blockdevices']
    rows = json.loads(data['publication.json'], object_pairs_hook=unique)
    sessions = {}
    for session in Path('/sys/class/iscsi_session').iterdir():
        sessions[session.name] = [(session / key).read_text().strip() for key in ('targetname', 'state')]
    return dict(sessions=sessions, host=host, boot=canonical(Path('/proc/sys/kernel/random/boot_id').read_text().strip()),
                saved=canonical(private(STORE / 'boot').decode()), disabled=disabled, live=LIVE.exists(),
                state=unit['ActiveState'], invocation=unit.get('InvocationID'), used=sorted(used),
                hashes={k: hashlib.sha256(v).hexdigest() for k, v in data.items()},
                series=data['production-series'].decode(), rows=rows,
                iscsi=[str(entry) for name in ('iscsi_session', 'iscsi_connection')
                       for entry in Path('/sys/class', name).iterdir()],
                disks=[d['name'] for d in devices if d['tran'] == 'iscsi' or d['name'].startswith('sd')],
                aliases=os.path.lexists('/dev/eyrie-granted') and (not LIVE.exists() or any(Path('/dev/eyrie-granted').iterdir())),
                mounts=[line.split()[4] for line in Path('/proc/1/mountinfo').read_text().splitlines()
                        if any('pvc-' + row['claim_uid'] in line for row in rows) or '/dev/eyrie-granted' in line])


def verify(pins, phase, before, now):
    host = before['host']
    check(host in ('kite', 'eagle') and now['host'] == host, 'host')
    claims = pins['claims']
    check(len(claims) == 3 and len({c['attachment'] for c in claims.values()}) == 3, 'claim group')
    rows = [dict(node=host, claim_uid=uid, pv_uid=c['pv'], pod_uid='receipt', guid=c['guid'], mib=c['mib'])
            for uid, c in sorted(claims.items())]
    check(before['rows'] == rows and before['series'] == pins['series'], 'wrong admission')
    check(before['state'] == 'active' and before['live'] is True and before['disabled'] is None
          and before['boot'] == before['saved'] and before['invocation'], 'invalid baseline')
    for key in ('used', 'hashes', 'rows', 'series'):
        check(before[key] == now[key], key + ' changed')
    if host == 'kite':
        check(before['boot'] == pins['kite'] and before['invocation'] == pins['worker'], 'old worker')
        expected = {'session' + str(c['sid']): ['iqn.2026-12.me.joyfullee:dc179:pvc-' + uid, c['state']]
                    for uid, c in claims.items()}
        check(before['sessions'] == expected, 'session identity')
        check(all(c['attachment'] in before['used'] for c in claims.values()), 'unspent attachment')
    if phase == 'baseline' or host == 'eagle':
        check(now == before, 'baseline drift')
    else:
        check(phase in ('held', 'restored') and canonical(now['boot']) != pins['kite'], 'not rebooted')
        if phase == 'held':
            check(now['disabled'] == pins['kite'] and now['saved'] == pins['kite'] and now['live'] is False
                  and now['state'] == 'inactive', 'not inhibited')
        else:
            check(now['disabled'] is None and now['saved'] == now['boot'] and now['live'] is True
                  and now['state'] == 'active' and now['invocation'] and now['invocation'] != pins['worker'], 'not restored')
    if host == 'eagle' or phase != 'baseline':
        for key in ('iscsi', 'disks', 'mounts'):
            check(now[key] == [], key)
        check(now['sessions'] == {}, 'sessions')
        check(now['aliases'] is False, 'device aliases')


def pods(pins, items, phase):
    """Return only unrelated active Kite pods; stale identities get no blanket age exemption."""
    pending = []
    found = set()
    targets = {(c['namespace'], c['claim']): c for c in pins['claims'].values()}
    for pod in items:
        meta, spec = pod['metadata'], pod['spec']
        ns, uid = meta['namespace'], meta['uid']
        claims = [(ns, v['persistentVolumeClaim']['claimName']) for v in spec.get('volumes', [])
                  if 'persistentVolumeClaim' in v and (ns, v['persistentVolumeClaim']['claimName']) in targets]
        if claims or any(uid == c['pod'] for c in targets.values()):
            check(len(claims) == 1 and phase != 'clean', 'consumer remains or drifted')
            c = targets[claims[0]]
            check((meta['name'], uid, spec.get('nodeName')) == (c['name'], c['pod'], 'kite'), 'substitute consumer')
            check(bool(meta.get('deletionTimestamp')) == (phase == 'drained'), 'unexpected deletion state')
            found.add(uid)
        elif spec.get('nodeName') == 'kite' and pod['status']['phase'] not in ('Succeeded', 'Failed'):
            if not any(o['kind'] == 'DaemonSet' and o.get('controller') is True for o in meta.get('ownerReferences', [])):
                pending.append((ns, meta['name'], uid, meta['resourceVersion']))
    if phase == 'plan':
        check(found == {c['pod'] for c in targets.values()}, 'missing original')
    else:
        check(phase in ('drained', 'clean') and not pending, 'not drained: ' + str(pending))
    return pending


def attachments(pins, items):
    remaining = dict(pins['claims'])
    for obj in items:
        spec, meta = obj['spec'], obj['metadata']
        if spec['attacher'] != DRIVER:
            continue
        volume = spec['source']['persistentVolumeName']
        check(volume.startswith('pvc-') and volume[4:] in remaining, 'unexpected volume')
        c = remaining.pop(volume[4:])
        receipt = bytes.fromhex(obj['status']['attachmentMetadata']['receipt'])
        name = 'csi-' + hashlib.sha256((volume + DRIVER + 'kite').encode()).hexdigest()
        check(meta['name'] == name and spec['nodeName'] == 'kite' and not meta.get('deletionTimestamp')
              and meta['uid'] == c['attachment'] and meta['finalizers'] == [DRIVER + '/fence']
              and obj['status']['attached'] is True and len(receipt) == 68
              and receipt[:36] == c['attachment'].encode(), 'attachment mismatch')
    check(not remaining, 'missing attachment')


def shutdown(pins, cid, status, log):
    db, = [c for c in pins['claims'].values() if c['state'] == 'LOGGED_IN']
    check(status['id'] == cid and status['labels']['io.kubernetes.pod.uid'] == db['pod']
          and status['metadata']['name'] == 'mariadb' and status['state'] == 'CONTAINER_EXITED'
          and type(status['exitCode']) is int and status['exitCode'] == 0 and status['reason'] == 'Completed'
          and int(status['finishedAt']) > int(status['startedAt']) > 0, 'not clean MariaDB exit')
    check(re.search(r'Normal shutdown.*InnoDB: Shutdown completed.*mariadbd: Shutdown complete', log, re.S)
          and not re.search(r'\[ERROR\]|crash|killed|I/O error|ready for connections', log, re.I), 'shutdown log')


def load(path):
    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique)


def routes(pins, before, now, fresh):
    check(now['host'] == 'kite' and now['boot'] == fresh, 'wrong cleanup host or boot')
    verify(pins, 'held', before, now)
    group = []
    for row in now['rows']:
        key = canonical(row['claim_uid'])
        pod = canonical(pins['claims'][key]['pod'])
        volume = 'pvc-' + key
        env = dict(h='kite', kubelet='host', admittedPod=pod, access='ro',
                   target='iqn.2026-12.me.joyfullee:dc179:' + volume)
        group.append((volume, row['guid'], env))
    return group


@contextmanager
def endpoint(binary, args, env, path, greeting):
    # No resume state, no broker and no positive response is possible. A publish
    # request either fails validation or gets deny; stop the whole window on it.
    check(not os.path.lexists(path), 'existing endpoint')
    child = subprocess.Popen([binary, *args], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    if child.stdin is None or child.stdout is None:
        raise RuntimeError('missing pipes')
    try:
        check(child.stdin.write(b'deny\n') == 5, 'deny')
        child.stdin.close()
        check(select.select([child.stdout], [], [], 10)[0] and child.stdout.readline(32) == greeting, 'startup')
        identity = path.lstat()
        check(stat.S_ISSOCK(identity.st_mode) and identity.st_uid == 0 and identity.st_nlink == 1
              and not identity.st_mode & 0o077, 'unsafe socket')
        try:
            yield child
        finally:
            check(os.path.samestat(identity, path.lstat()), 'socket changed')
            path.unlink()
    finally:
        if child.poll() is None:
            child.terminate()
        child.wait(timeout=10)
        child.stdout.close()
        child.stdin.close()


def cleanup(pins, before, fresh):
    # Only run interactively from a reviewed, isolated Python invocation on Kite.
    check(os.geteuid() == 0 and sys.flags.isolated and os.path.samefile('/proc/1/ns/mnt', '/proc/self/ns/mnt'), 'context')
    os.umask(0o077)
    lib = Path('/usr/local/lib/eyrie-worker')
    worker = runpy.run_path(str(lib / 'eyrie-publish'))
    root = Path('/run/eyrie-csi')
    with worker['exclusive']():
        group = routes(pins, before, snapshot(), fresh)
        root.mkdir(mode=0o700)
        os.chdir(root)
        with ExitStack() as stack:
            children = []
            args = ['route']
            for volume, guid, env in group:
                args.extend((volume, guid))
                path = root / (volume + '.' + guid + '.sock')
                children.append(stack.enter_context(endpoint(lib / 'node', ['serve', volume, guid], env, path, b'ready\n')))
            children.append(stack.enter_context(endpoint(lib / 'node', args, dict(h='kite', kubelet='host', groupSize='3'),
                                                         root / 'node.sock', b'grouped 3\n')))
            registrar = stack.enter_context(worker['register']())
            end = time.monotonic() + 180
            while time.monotonic() < end:
                check(all(c.poll() is None for c in [registrar, *children]), 'frontend stopped')
                check(not select.select([c.stdout for c in children], [], [], 1)[0], 'unexpected publication or EOF')
                paths = [Path('/var/lib/kubelet/pods') / c['pod'] / 'volumes/kubernetes.io~csi' / ('pvc-' + key)
                         for key, c in pins['claims'].items()]
                if not any(os.path.lexists(path) for path in paths):
                    break
            else:
                raise TimeoutError('CSI paths still present')
        os.chdir('/')
        root.rmdir()
        routes(pins, before, snapshot(), fresh)


if __name__ == '__main__':
    action, *args = sys.argv[1:]
    if action == 'cleanup-only':
        sealed, baseline, fresh = args
        cleanup(json.loads(sealed, object_pairs_hook=unique), json.loads(baseline, object_pairs_hook=unique), fresh)
    elif action == 'snapshot':
        print(json.dumps(snapshot(), sort_keys=True))
    elif action in ('plan', 'drained', 'clean'):
        pins = load(args[0])
        if action == 'plan':
            attachments(pins, json.loads(run('kubectl', 'get', 'volumeattachments', '-o', 'json'))['items'])
        for row in pods(pins, json.loads(run('kubectl', 'get', 'pods', '-A', '-o', 'json'))['items'], action):
            print(*row)
    elif action == 'shutdown':
        pins, cid, status, log = args
        shutdown(load(pins), cid, load(status), Path(log).read_text())
    else:
        check(action in ('baseline', 'held', 'restored'), 'unknown phase')
        pins, before, now = args
        verify(load(pins), action, load(before), load(now))
