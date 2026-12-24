#!/usr/bin/env python3
"""Evidence checks and explicit temporary unpublish-only registration. No device access."""
from contextlib import ExitStack, contextmanager
import datetime
import fcntl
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
    disabled = pending = None
    check(not os.path.lexists(LIVE.with_suffix(".new")), "partial runtime")
    for path in STORE.iterdir():
        if path.name in FILES | {'boot'}:
            continue
        if path.name == 'disabled.pending':
            pending = canonical(private(path).decode())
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
                pending=pending, saved=canonical(private(STORE / 'boot').decode()), disabled=disabled, live=LIVE.exists(),
                state=unit['ActiveState'], invocation=unit.get('InvocationID'), used=sorted(used),
                hashes={k: hashlib.sha256(v).hexdigest() for k, v in data.items()},
                series=data['production-series'].decode(), rows=rows,
                iscsi=[str(entry) for name in ('iscsi_session', 'iscsi_connection')
                       for entry in Path('/sys/class', name).iterdir()],
                disks=[d['name'] for d in devices if d['tran'] == 'iscsi' or d['name'].startswith('sd')],
                aliases=os.path.lexists('/dev/eyrie-granted') and (not LIVE.exists() or any(Path('/dev/eyrie-granted').iterdir())),
                mounts=[line.split()[4] for line in Path('/proc/1/mountinfo').read_text().splitlines()
                        if any('pvc-' + row['claim_uid'] in line for row in rows) or '/dev/eyrie-granted' in line])


def verify(pins, phase, before, now, fresh=None):
    host = before['host']
    check(host in ('kite', 'eagle') and now['host'] == host, 'host')
    claims = pins['claims']
    check(len(claims) == 3 and len({c['attachment'] for c in claims.values()}) == 3, 'claim group')
    rows = [dict(node=host, claim_uid=uid, pv_uid=c['pv'], pod_uid='receipt', guid=c['guid'], mib=c['mib'])
            for uid, c in sorted(claims.items())]
    check(before['rows'] == rows and before['series'] == pins['series'], 'wrong admission')
    check(before['state'] == 'active' and before['live'] is True and before['disabled'] is None
          and before['boot'] == before['saved'] and before['invocation'] and before.get('pending') is None, 'invalid baseline')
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
        check(phase in ('held', 'staged', 'active', 'restored') and fresh and canonical(now['boot']) == fresh
              and fresh not in (pins['kite'], pins.get('previous'), pins.get('kestrel')), 'wrong fresh boot')
        check(now.get('pending') == (fresh if phase in ('staged', 'active') else None), 'interrupted restore')
        if phase == 'held':
            check(now['disabled'] == pins['kite'] and now['saved'] == pins['kite'] and now['live'] is False
                  and now['state'] == 'inactive', 'not inhibited')
        elif phase == 'staged':
            check(now['disabled'] == pins['kite'] and now['saved'] == fresh and now['live'] is True
                  and now['state'] == 'inactive', 'not staged')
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


NS = 1_000_000_000


def nanos(value):
    text = str(value)
    if re.fullmatch('[0-9]{19}', text):
        return int(text)
    match = re.fullmatch(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-]\d\d:\d\d)', text)
    if match is None:
        raise ValueError('missing timestamp or timezone')
    stamp, fraction, zone = match.groups()
    return int(datetime.datetime.fromisoformat(stamp + zone).timestamp()) * NS + int((fraction or '').ljust(9, '0'))


def identity(pins, status):
    db, = [c for c in pins['claims'].values() if c['state'] == 'LOGGED_IN']
    attempt = status['metadata']['attempt']
    check(re.fullmatch('[a-f0-9]{64}', status['id']) and status['labels']['io.kubernetes.pod.uid'] == db['pod']
          and status['metadata']['name'] == 'mariadb' and type(attempt) is int and attempt >= 0, 'MariaDB identity')
    path = '/var/log/pods/{namespace}_{name}_{pod}/mariadb/'.format(**db) + str(attempt) + '.log'
    check(status['logPath'] == path, 'wrong log')
    return status['id'], attempt, nanos(status['startedAt']), path


def observe_db(pins, cid, before=None):
    check(re.fullmatch('[a-f0-9]{64}', cid), 'container ID')
    deadline = time.monotonic() + 25
    while True:
        raw = json.loads(run('crictl', 'inspect', cid), object_pairs_hook=unique)['status']
        if before is None or raw['state'] != 'CONTAINER_RUNNING':
            break
        check(identity(pins, raw) == identity(pins, before) and time.monotonic() < deadline
              and 0 <= time.time_ns() - before['observed'] < 25 * NS,
              'instance drift or shutdown deadline')
        time.sleep(0.25)
    status = {key: raw[key] for key in ('id', 'metadata', 'state', 'startedAt', 'logPath')}
    status['labels'] = {'io.kubernetes.pod.uid': raw['labels']['io.kubernetes.pod.uid']}
    actual, _, _, name = identity(pins, status)
    check(actual == cid, 'container switched')
    if before is not None:
        status.update({key: raw[key] for key in ('exitCode', 'reason', 'finishedAt')})
    with open(name, 'rb', opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW)) as stream:
        info = os.fstat(stream.fileno())
        check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'log type')
        status['file'] = [info.st_dev, info.st_ino]
        status['offset'] = info.st_size
        if before is not None:
            check(0 < info.st_size - before['offset'] <= 1048576, 'log size')
            stream.seek(before['offset'])
            status['log'] = stream.read(1048577).decode()
    status['observed'] = time.time_ns()
    status['boot'] = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    return status


def prescale(pins, pod, before, rehearsal, metrics):
    cid, attempt, started, _ = identity(pins, before)
    spec = pod['spec']
    container, = spec['containers']
    current, = pod['status']['containerStatuses']
    check(not pod['metadata'].get('deletionTimestamp') and spec['nodeName'] == 'kite'
          and pod['metadata']['uid'] == before['labels']['io.kubernetes.pod.uid']
          and current['name'] == container['name'] == 'mariadb' and current['ready'] is True
          and current['containerID'] == 'cri-o://' + cid and current['restartCount'] == attempt
          and nanos(current['state']['running']['startedAt']) // NS == started // NS
          and before['boot'] == pins['kite'] and before['state'] == 'CONTAINER_RUNNING'
          and 0 < started < before['observed'], 'pre-scale instance')
    check(not container.get('lifecycle', {}).get('preStop') and spec['terminationGracePeriodSeconds'] == 30
          and rehearsal['imageID'] == current['imageID'] and current['imageID']
          and type(rehearsal['worst_ms']) is int and 0 < rehearsal['worst_ms'] <= 15000
          and metrics.splitlines() == ['0', '0', 'Innodb_buffer_pool_pages_dirty\t0', '1'], 'shutdown margin')


def shutdown(pins, before, status):
    instance = identity(pins, before)
    check(identity(pins, status) == instance and before['boot'] == pins['kite'] == status['boot']
          and before['state'] == 'CONTAINER_RUNNING' and status['state'] == 'CONTAINER_EXITED'
          and before['file'] == status['file'] and type(status['exitCode']) is int
          and status['exitCode'] == 0 and status['reason'] == 'Completed', 'not clean MariaDB exit')
    start, finish = before['observed'], nanos(status['finishedAt'])
    check(0 < instance[2] < start < finish <= status['observed'] and finish - start <= 25 * NS, 'shutdown window')
    log = status['log']
    check(log.endswith('\n') and len(log.encode()) == status['offset'] - before['offset']
          and not re.search(r'\[ERROR\]|crash|killed|I/O error|ready for connections|timed out|aborted', log, re.I),
          'shutdown log')
    markers = ['Normal shutdown', 'InnoDB: Shutdown completed', 'mariadbd: Shutdown complete']
    seen = []
    last = start
    for line in log.splitlines():
        stamp, stream, flag, message = line.split(' ', 3)
        stamp_ns = nanos(stamp)
        check(stream in ('stdout', 'stderr') and flag == 'F' and last <= stamp_ns <= finish, 'log bounds')
        last = stamp_ns
        found = [m for m in markers if m in message]
        # MariaDB 12.3 omits the engine label on the final checkpoint.
        if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2} [ 0-2][0-9]:[0-5][0-9]:[0-5][0-9] 0 \[Note\] '
                        r'Shutdown completed; log sequence number [0-9]+; transaction id [0-9]+', message):
            found.append(markers[1])
        check(len(found) <= 1, 'ambiguous marker')
        seen.extend(found)
    check(seen == markers, 'shutdown sequence')


def watchdog():
    for unit in ('', 'reboot.target', 'shutdown.target', 'final.target', 'systemd-reboot.service'):
        keys = (['JobTimeoutAction', 'JobTimeoutUSec', 'JobRunningTimeoutUSec', 'FailureAction', 'LoadState'] if unit
                else ['RuntimeWatchdogUSec', 'RebootWatchdogUSec', 'KExecWatchdogUSec'])
        args = ['systemctl', 'show', *([unit] if unit else []), *['--property=' + k for k in keys]]
        values = unique([line.split('=', 1) for line in run(*args).splitlines()])
        if unit:
            check(values['LoadState'] == 'loaded' and values['JobTimeoutAction'] == values['FailureAction'] == 'none'
                  and values['JobTimeoutUSec'] == values['JobRunningTimeoutUSec'] == 'infinity', 'unsafe ' + unit)
        else:
            check(all(values[key] in ('0', '0us') for key in keys), 'manager watchdog enabled')
    for device in Path('/sys/class/watchdog').iterdir():
        check((device / 'state').read_text().strip() == 'inactive', 'armed watchdog')


def task_scan(task, devices):
    status = (task / 'status').read_text()
    check(not re.search(r'^State:\s+D', status, re.M), 'blocked task')
    # Kernel threads have no userspace mm. Do not exempt userspace zombies
    # or silently skip inaccessible tasks; rescan after they have gone.
    if re.search(r'^Kthread:\s+1$', status, re.M):
        return None
    ns = os.readlink(task / 'ns/mnt')
    mounts = (task / 'mountinfo').read_text().splitlines()
    check(mounts and all(line.split()[2] not in devices for line in mounts), 'task mount')
    for line in (task / 'maps').read_text().splitlines():
        major, minor = line.split()[3].split(':')
        check(f'{int(major, 16)}:{int(minor, 16)}' not in devices, 'mapped file')
    opened = [task / key for key in ('cwd', 'root', 'exe')]
    # Keep the iterator open while examining its own directory descriptor.
    fdroot = task / 'fd'
    with os.scandir(fdroot) as entries:
        for entry in entries:
            ref = Path(entry.path)
            dest = os.readlink(ref)
            if dest.startswith('mnt:['):
                yield dest
            info = ref.stat()
            for number in (info.st_dev, info.st_rdev):
                check(f'{os.major(number)}:{os.minor(number)}' not in devices, 'open device or file')
    for ref in opened:
        number = ref.stat().st_dev
        check(f'{os.major(number)}:{os.minor(number)}' not in devices, 'cwd/root/exe')
    yield ns


def no_users(names):
    check(len(names) == len(set(names)) == 3 and all(re.fullmatch('sd[a-z]+', n) for n in names), 'disk set')
    previous = None
    for _ in range(2):
        devices = set()
        for name in names:
            block = Path('/sys/class/block') / name
            devices.add((block / 'dev').read_text().strip())
            check(not any((block / 'holders').iterdir()) and not any(block.glob(name + '[0-9]*'))
                  and (block / 'inflight').read_text().split() == ['0', '0'], 'disk busy')
        check(len(devices) == 3, 'device aliases')
        tasks = {}
        handles = set()
        for proc in Path('/proc').iterdir():
            if proc.name.isdecimal():
                for task in (proc / 'task').iterdir():
                    refs = list(task_scan(task, devices))
                    if refs:
                        handles.update(refs[:-1])
                        tasks[str(task)] = refs[-1]
        check(tasks and handles <= set(tasks.values()), 'unseen namespace handle')
        check(previous is None or previous == (tasks, devices), 'unstable census')
        previous = tasks, devices


def exits(pids, trace, journal, stats):
    counters = []
    for name in ('overrun', 'commit overrun', 'dropped events'):
        values = re.findall(r'^' + name + r':[^\S\n]*(\d+)[^\S\n]*$', stats, re.M)
        check(values and not any(map(int, values)), 'lost tracing evidence: ' + name)
        counters.append(len(values))
    check(len(set(counters)) == 1, 'incomplete CPU statistics')
    # unshare --kill-child propagates a wrapper kill to the broker. The
    # installed Python wrappers log only the exception class, not a traceback.
    check(set(pids) == {'publisher', 'unshare', 'broker', 'daemon'} and len(set(pids.values())) == 4
          and all(type(pid) is int and pid > 1 for pid in pids.values()), 'process identity')
    check(re.search(r'^Registered kite\b', journal, re.M) and not re.search(r'TimeoutExpired|timed out|timeout|SIGKILL|killing process|watchdog',
                                          journal, re.I), 'timeout or insufficient journal')
    exited = []
    for line in trace.splitlines():
        if not line or line.startswith('#'):
            continue
        match = re.search(r'\b(signal_generate|sched_process_exit): .*?\bpid=(\d+)\b', line)
        if match is None or int(match[2]) not in pids.values():
            raise ValueError('unrecognized trace event')
        check(match[1] == 'sched_process_exit', 'kill escalation: ' + line)
        exited.append(int(match[2]))
    check(sorted(exited) == sorted(pids.values()), 'missing or repeated exit')


def load(path):
    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique)


def node_boot(node, fresh):
    check(node['metadata']['name'] == 'kite' and node['spec']['unschedulable'] is True
          and node['status']['nodeInfo']['bootID'] == canonical(fresh) and not node['status'].get('volumesInUse')
          and [c['status'] for c in node['status']['conditions'] if c['type'] == 'Ready'] == ['True'], 'node drift')


def durable(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def stage_inputs(native, fresh):
    # The installed restore rejects disabled. Use its validators and exclusive
    # writes, but keep both boot interlocks across the two renames.
    stage = LIVE.with_suffix('.new')
    put = native['put']
    stage.mkdir(mode=0o700)
    for key in FILES:
        put(stage / key, private(STORE / key))
    series = native['check'](stage, 'kite', False)
    for name in ('retained', 'start-requested'):
        put(stage / name, series)
    put(STORE / 'disabled.pending', fresh.encode())
    durable(STORE)
    put(STORE / 'boot.new', fresh.encode())
    (STORE / 'boot.new').replace(STORE / 'boot')
    durable(STORE)
    native['stale']()
    check(not os.path.lexists(LIVE), 'runtime appeared')
    stage.rename(LIVE)


def release(action, pins, before, fresh, invocation=None):
    check(os.geteuid() == 0 and sys.flags.isolated and before['host'] == 'kite'
          and os.path.samefile('/proc/1/ns/mnt', '/proc/self/ns/mnt'), 'context')
    os.umask(0o077)
    lib = Path('/usr/local/lib/eyrie-worker')
    native = runpy.run_path(str(lib / 'eyrie-block-boot'))
    lock = os.open(lib, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(run('findmnt', '-nro', 'FSTYPE', '-T', '/run') == 'tmpfs', 'runtime')
        dataset = run('findmnt', '-nro', 'SOURCE', '-t', 'zfs', '-T', '/var/lib')
        check(run('zfs', 'get', '-Ho', 'value', 'encryptionroot,keystatus', dataset) == 'kite/crypt\navailable'
              and STORE.stat().st_dev == STORE.parent.stat().st_dev, 'store')
        if action == 'commit':
            now = snapshot()
            verify(pins, 'active', before, now, fresh)
            check(now['invocation'] == invocation, 'publisher changed')
            (STORE / 'disabled.pending').unlink()
            durable(STORE)
            verify(pins, 'restored', before, snapshot(), fresh)
            return
        check(action == 'activate' and not os.path.lexists('/run/eyrie-csi'), 'unexpected runtime')
        with runpy.run_path(str(lib / 'eyrie-publish'))['exclusive']():
            verify(pins, 'held', before, snapshot(), fresh)
            stage_inputs(native, fresh)
            verify(pins, 'staged', before, snapshot(), fresh)
            # Native boot.check rejects disabled.pending, but retained() permits
            # this boot's explicit start. Never automatically retry any failure.
            (STORE / 'disabled').unlink()
            durable(STORE)
        subprocess.run(['systemctl', 'start', 'eyrie-publish.service'], check=True)
        verify(pins, 'active', before, snapshot(), fresh)
    finally:
        os.close(lock)


def routes(pins, before, now, fresh):
    check(now['host'] == 'kite' and now['boot'] == fresh, 'wrong cleanup host or boot')
    verify(pins, 'held', before, now, fresh)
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
    elif action in ('activate', 'commit'):
        pins, before, fresh, *extra = args
        release(action, json.loads(pins, object_pairs_hook=unique), json.loads(before, object_pairs_hook=unique), fresh, *extra)
    elif action == 'node':
        node_boot(json.loads(run('kubectl', 'get', 'node', 'kite', '-o', 'json')), args[0])
    elif action == 'watchdog':
        watchdog()
    elif action == 'no-users':
        no_users(args)
    elif action == 'exits':
        processes, trace, journal, stats = args
        exits(load(processes), Path(trace).read_text(), Path(journal).read_text(), Path(stats).read_text())
    elif action == 'observe-db':
        pins, cid, *prior = args
        print(json.dumps(observe_db(json.loads(pins, object_pairs_hook=unique), cid,
                                    json.loads(prior[0], object_pairs_hook=unique) if prior else None)))
    elif action == 'prescale':
        pins, pod, before, rehearsal, metrics = args
        prescale(load(pins), load(pod), load(before), load(rehearsal), Path(metrics).read_text())
    elif action == 'shutdown':
        shutdown(*map(load, args))
    else:
        check(action in ('baseline', 'held', 'active', 'restored'), 'unknown phase')
        pins, before, now, *fresh = args
        verify(load(pins), action, load(before), load(now), *fresh)
