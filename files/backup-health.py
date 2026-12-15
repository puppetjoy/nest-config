"""Read-only Falcon publication and scheduler inventory. Never serve paths or API responses."""
import datetime as dt
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import ssl
import stat
import threading
import time
import urllib.request

ROOT = Path('/nest/backup')
TOKEN = Path('/var/run/secrets/kubernetes.io/serviceaccount')
# namespace, period hours, maximum runtime minutes, weekly net growth budget GiB
POLICY = {
    'hermes': ('ai', 3, 120, 160), 'honcho': ('ai', 3, 30, 10),
    'bitwarden': ('default', 3, 120, 2), 'gitlab': ('default', 3, 120, 40),
    'puppet': ('default', 3, 120, 5),
    'joyride': ('joyride', 3, 60, 24), 'joyride-test': ('test', 3, 60, 32),
    'media': ('media', 24, 120, 50),
    'gitlab-cnpg': ('default', 24, 180, 0), 'gitlab-cnpg-test': ('test', 24, 180, 0),
}
# TEST GitLab is intentionally parked. Only honor the hold while both controls agree.
REVIEW = '2027-01-04T12:00:00Z'


def stamp(value):
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp() if value else 0


def api(path):
    req = urllib.request.Request('https://kubernetes.default.svc/apis/' + path,
                                 headers={'Authorization': 'Bearer ' + (TOKEN / 'token').read_text()})
    with urllib.request.urlopen(req, context=ssl.create_default_context(cafile=str(TOKEN / 'ca.crt')), timeout=12) as response:
        return json.load(response)['items']


def regular(path, size=None):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or (not info.st_size and size != 0) or (size is not None and info.st_size != size):
        raise ValueError('invalid file')
    return info.st_mtime


def published(name, d):
    if name == 'gitlab':
        link = d / 'latest_gitlab_backup.tar'
        target = os.readlink(link)
        if Path(target).name != target or not target.endswith('_gitlab_backup.tar'):
            raise ValueError('selector')
        regular(d / target)
        regular(d / 'gitlab-secrets.yaml')
        return link.lstat().st_mtime  # archive timestamps are preserved by transfer
    if name == 'media':
        return max(regular(p) for p in d.glob('media-config-*.tar.zst'))
    if name in ('hermes', 'joyride', 'joyride-test'):
        hermes = name == 'hermes'
        receipt = max(d.glob('hermes-home-cron-*.json' if hermes else '*.complete.json'), key=lambda p: p.lstat().st_mtime)
        when = regular(receipt)
        record = json.loads(receipt.read_bytes())
        archive = record['archive']
        suffix = '.zip' if hermes else {1: '.tar', 2: '.manifest.json'}[record['schema']]
        if (record['verified' if hermes else 'complete'] is not True or
                archive != receipt.name.removesuffix('.json' if hermes else '.complete.json') + suffix or
                not re.fullmatch('[a-f0-9]{64}', record['sha256'])):
            raise ValueError('receipt')
        regular(d / archive, record['bytes'])
        if not hermes and record['environment'] != ('test' if name.endswith('-test') else 'production'):
            raise ValueError('environment')
        if suffix == '.manifest.json':
            data = (d / archive).read_bytes()
            if hashlib.sha256(data).hexdigest() != record['sha256']:
                raise ValueError('manifest')
            manifest = json.loads(data)
            for obj in [manifest['database'], *manifest['entries'].values()]:
                if obj.get('type', 'file') == 'file' or 'sha256' in obj:
                    if not re.fullmatch('[a-f0-9]{64}', obj['sha256']):
                        raise ValueError('object')
                    regular(d / 'objects-v2' / obj['sha256'], obj['size'])
        return when
    paths = {'bitwarden': ['vaultwarden.sql'], 'honcho': ['metadata.json', 'honcho.dump'],
             'puppet': ['metadata.json', 'puppetdb.dump', 'puppet-ssl.tar.zst']}
    return min(regular(d / p) for p in paths[name])


def usage(d):
    total = 0
    with os.scandir(d) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode):
                total += usage(entry.path)
            elif stat.S_ISREG(info.st_mode):
                total += info.st_blocks * 512
    return total


def evaluate(now, policy, schedule, runs, publication, database=False, parked=False, history=None, metrics=None):
    ns, hours, minutes, _ = policy
    spec = schedule['spec']
    blocked = False
    runtime = 0
    grace = minutes * 60 + 900
    owned = [r for r in runs if any(o['uid'] == schedule['metadata']['uid'] and o.get('controller')
                                     for o in r['metadata'].get('ownerReferences', []))]
    success = stamp(schedule.get('status', {}).get('lastSuccessfulTime'))
    failed = []
    for run in owned:
        status = run.get('status', {})
        start = stamp(run['metadata']['creationTimestamp'])
        conditions = {c['type'] for c in status.get('conditions', []) if c['status'] == 'True'}
        if database and status.get('phase') == 'completed':
            success = max(success, stamp(status.get('stoppedAt')))
        elif 'Failed' in conditions or status.get('phase') in ('failed', 'walArchivingFailing'):
            failed.append(start)
        elif 'Complete' not in conditions:
            runtime = max(runtime, now - start)
            blocked |= bool(run.get('spec', {}).get('suspend')) or runtime > grace
    if not database and any(a['uid'] not in {r['metadata']['uid'] for r in owned} for a in schedule.get('status', {}).get('active', [])):
        blocked = True
    # Some CronJobs keep only one failed Job. Keep the last two distinct
    # failures across scans until success; a restart falls back to API history.
    if history is not None:
        uid = schedule['metadata']['uid']
        failed = sorted(set(history.get(uid, []) + failed))[-2:]
        history[uid] = failed
    recent = sorted({t for t in failed if t > success})
    failure = max(recent, default=0)
    limit = hours * 3600 + grace + (3600 if ns != 'joyride' and not database else 0)
    if metrics is not None:
        metrics['prior_failure_seconds'] = recent[-2] if len(recent) >= 2 else 0
        metrics.update(success_seconds=success, active_seconds=runtime, freshness_limit_seconds=limit,
                       failures_since_success=min(len(recent), 2))
    if spec.get('suspend'):
        return ('maintenance' if parked and now < stamp(REVIEW) else 'suspended'), failure
    if blocked:
        return 'blocked', failure
    if len(recent) >= 2:
        return 'repeated_failure', failure
    if not success or not publication:
        return 'missing', failure
    if max(success, publication) > now + 300 or now - min(success, publication) > limit:
        return 'stale', failure
    return 'healthy', failure


def cadence(expression):
    # Only accept the regular daily/hourly schedules used by Nest. Refuse
    # uneven intervals rather than quietly applying the previous schedule.
    minute, hour, day, month, weekday = expression.split()
    if not 0 <= int(minute) < 60 or (day, month, weekday) != ('*', '*', '*'):
        raise ValueError('unsupported schedule')
    if hour.isdigit() and int(hour) < 24:
        return 24
    span, step = hour.split('/')
    first, last = (0, 23) if span == '*' else map(int, span.split('-'))
    interval = int(step)
    if not (0 <= first <= last < 24 and interval > 0 and 24 % interval == 0 and
            first < interval and last >= first + 24 - interval):
        raise ValueError('uneven schedule')
    return interval


def expiry_overdue(d, schedules, now):
    worker = next((s for s in schedules if s['metadata']['namespace'] == 'monitoring' and
                   s['metadata']['name'] == 'joyride-expiry'), None)
    if (not worker or worker['spec'].get('suspend') or
            now - stamp(worker.get('status', {}).get('lastSuccessfulTime')) > 4 * 3600):
        return True
    holds = json.loads((d / 'holds.json').read_bytes())
    if not isinstance(holds, list) or any(d.glob('*.expiring')):
        return True
    for receipt in sorted(d.glob('*.complete.json'), reverse=True)[2:]:
        stem = receipt.name.removesuffix('.complete.json')
        if now - stamp(stem[:16]) > 7 * 86400 and not any(stem + ext in holds for ext in ('.tar', '.manifest.json')):
            return True
    return False


def generations(name, d):
    # Count candidates by format, not verified recovery points. Never walk
    # payload trees for this gauge. Fixed-name destinations have no history.
    if name in ('joyride', 'joyride-test'):
        return {'tar': sum(1 for _ in d.glob('*.tar')),
                'manifest': sum(1 for _ in d.glob('*.manifest.json'))}
    pattern = {'hermes': 'hermes-home-cron-*.json', 'media': 'media-config-*.tar.zst',
               'gitlab': '[0-9]*_gitlab_backup.tar'}.get(name)
    return {'archive': sum(1 for _ in d.glob(pattern))} if pattern else {}


def measure(storage):
    # Never delay the publication/scheduler poll with cold directory walks.
    while True:
        for name in POLICY:
            budget = POLICY[name][3]
            if not budget:
                continue
            try:
                storage[name] = (usage(ROOT / name), time.time())
            except OSError as exc:
                print(name, 'allocation', type(exc).__name__, flush=True)
        time.sleep(3600)


def bootstrap(d, code, schedules, jobs, now, controllers):
    worker = next(s for s in schedules if s['metadata']['namespace'] == 'monitoring'
                  and s['metadata']['name'] == 'registry-bootstrap')
    # A small verification stamp advances even when no archive needs replacing.
    verified = regular(d / 'verified')
    if worker['spec'].get('suspend') or not 0 <= now - verified <= 9 * 3600:
        return False
    for job in jobs:
        if (any(o['uid'] == worker['metadata']['uid'] for o in job['metadata'].get('ownerReferences', [])) and
                any(c['type'] == 'Failed' and c['status'] == 'True' and stamp(c['lastTransitionTime']) > verified
                    for c in job.get('status', {}).get('conditions', []))):
            return False
    target = os.readlink(d / 'current')
    if not re.fullmatch(r'kit\.[A-Za-z0-9]{10}', target):
        return False
    kit = d / target
    if not stat.S_ISDIR(kit.lstat().st_mode) or kit.lstat().st_mode & 0o077:
        return False
    sums = (kit / 'SHA256SUMS').read_bytes()
    if hashlib.sha256(sums).hexdigest() != (d / 'verified').read_text().strip():
        return False
    expected = (code / 'registry-bootstrap.images').read_bytes()
    if not expected or (kit / 'images').read_bytes() != expected or (kit / 'README.md').read_bytes() != (code / 'registry-bootstrap.md').read_bytes():
        return False
    names = {'refs', 'images', 'README.md'}
    refs = (kit / 'refs').read_text().splitlines()
    for line, requirement in zip(refs, expected.decode().splitlines(), strict=True):
        digest, source = line.split(' ', 1)
        if not re.fullmatch('[a-f0-9]{64}', digest) or source != requirement:
            return False
        if '@' in source and not source.split()[0].endswith('@sha256:' + digest):
            return False
        names.add(digest + '.tar')
    sources = {line.split()[0] for line in expected.decode().splitlines()}
    for obj in [*schedules, *controllers]:
        spec = obj['spec']
        pod = spec['jobTemplate']['spec'] if 'jobTemplate' in spec else spec
        template = pod['template']['spec']
        for container in template.get('initContainers', []) + template['containers']:
            image = container['image']
            if image.startswith('registry.eyrie/'):
                if ':' not in image:
                    image += ':latest'
                if image not in sources:
                    return False
    checks = {name: sha for sha, name in (line.split('  ') for line in sums.decode().splitlines())}
    if checks.keys() != names:
        return False
    for name, checksum in checks.items():
        path = kit / name
        if regular(path) > verified or not re.fullmatch('[a-f0-9]{64}', checksum):
            return False
        if not name.endswith('.tar') and hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            return False
    return True


def collect(history, storage):
    now = time.time()
    rows = []
    cache = {}

    def items(path):
        if path not in cache:
            cache[path] = api(path)
        return cache[path]

    expected = set()
    for name, policy in POLICY.items():
        ns, hours, minutes, budget = policy
        database = not budget
        key = 'gitlab-cnpg-backup' if database else name + '-backup'
        label = f'producer="{ns}/{key}"'
        expected.add((database, ns, key))
        metrics: dict[str, float] = dict(expected=1, allocation_expected=int(not database), cadence_seconds=hours * 3600,
                                         runtime_budget_seconds=minutes * 60, grace_seconds=900)
        failure = publication = 0
        try:
            base = 'postgresql.cnpg.io/v1/' if database else 'batch/v1/'
            schedule = next(x for x in items(base + ('scheduledbackups' if database else 'cronjobs'))
                            if x['metadata']['namespace'] == ns and x['metadata']['name'] == key)
            runs = items(base + ('backups' if database else 'jobs'))
            expression = schedule['spec']['schedule']
            if database:
                seconds, expression = expression.split(maxsplit=1)
                if seconds != '0':
                    raise ValueError('unsupported seconds')
            else:
                metrics['deadline_seconds'] = schedule['spec']['jobTemplate']['spec'].get('activeDeadlineSeconds', 0)
            metrics['scheduled_interval_seconds'] = cadence(expression) * 3600
            parked = False
            if database:
                parked = ns == 'test' and any(x['metadata']['name'] == 'gitlab-cnpg' and x['metadata']['namespace'] == ns and
                                              x['metadata'].get('annotations', {}).get('cnpg.io/hibernation') == 'on'
                                              for x in items(base + 'clusters'))
                for store in items('barmancloud.cnpg.io/v1/objectstores'):
                    if store['metadata']['namespace'] == ns and store['metadata']['name'] == 'gitlab-cnpg-backups':
                        window = store.get('status', {}).get('serverRecoveryWindow', {}).get('gitlab-cnpg', {})
                        publication = stamp(window.get('lastSuccessfulBackupTime'))
                        first = stamp(window.get('firstRecoverabilityPoint'))
                        if first and publication:
                            metrics['recovery_window_seconds'] = publication - first
                        if not parked and first and publication and publication - first > 10 * 86400:
                            rows.append(f'nest_backup_retention_overdue{{{label}}} 1')
            else:
                d = ROOT / name
                if name in storage:
                    allocated, measured = storage[name]
                    rows.append(f'nest_backup_allocated_bytes{{{label}}} {allocated}')
                    rows.append(f'nest_backup_measured_seconds{{{label}}} {measured}')
                rows.append(f'nest_backup_growth_budget_bytes{{{label}}} {budget * 2**30}')
                counts = generations(name, d)
                for kind, count in counts.items():
                    rows.append(f'nest_backup_generations{{{label},format="{kind}"}} {count}')
                if name in ('joyride', 'joyride-test'):
                    try:
                        overdue = expiry_overdue(d, items('batch/v1/cronjobs'), now)
                    except (OSError, ValueError, TypeError, KeyError):
                        overdue = True
                    metrics['retention_overdue'] = int(overdue)
                try:
                    publication = published(name, d)
                except (FileNotFoundError, ValueError, KeyError, TypeError):
                    publication = 0
            state, failure = evaluate(now, policy, schedule, runs, publication, database, parked, history, metrics)
        except StopIteration:
            state = 'missing_schedule'
        except Exception as exc:
            print(name, type(exc).__name__, flush=True)
            state = 'observation_failed'
        for metric, value in metrics.items():
            rows.append(f'nest_backup_{metric}{{{label}}} {value}')
        rows.append(f'nest_backup_state{{{label},reason="{state}"}} 1')
        rows.append(f'nest_backup_published_seconds{{{label}}} {publication}')
        rows.append(f'nest_backup_failure_seconds{{{label}}} {failure}')
    try:
        controllers = [obj for kind in ('deployments', 'statefulsets', 'daemonsets') for obj in items('apps/v1/' + kind)]
        covered = bootstrap(ROOT / 'registry-bootstrap', Path('/code'), items('batch/v1/cronjobs'), items('batch/v1/jobs'), now, controllers)
    except Exception as exc:
        print('registry-bootstrap', type(exc).__name__, flush=True)
        covered = False
    rows.append(f'nest_backup_registry_bootstrap {int(covered)}')
    unseen = sum(1 for path, schedules in cache.items() if path.endswith(('cronjobs', 'scheduledbackups'))
                 for obj in schedules if (path.endswith('scheduledbackups') or obj['metadata']['name'].endswith('-backup'))
                 and (path.endswith('scheduledbackups'), obj['metadata']['namespace'], obj['metadata']['name']) not in expected)
    if 'batch/v1/cronjobs' in cache and 'postgresql.cnpg.io/v1/scheduledbackups' in cache:
        rows.append(f'nest_backup_unmanaged_schedules {unseen}')
    disk = os.statvfs(ROOT / 'gitlab')
    rows.append(f'nest_backup_capacity_bytes {disk.f_blocks * disk.f_frsize}')
    rows.append(f'nest_backup_available_bytes {disk.f_bavail * disk.f_frsize}')
    rows.append(f'nest_backup_scan_seconds {now}')
    return ('\n'.join(rows) + '\n').encode()


class Handler(http.server.BaseHTTPRequestHandler):
    data = b''

    def do_GET(self):
        if self.path != '/metrics':
            return self.send_error(404)
        self.send_response(200 if self.data else 503)
        self.send_header('Content-Type', 'text/plain; version=0.0.4')
        self.end_headers()
        self.wfile.write(self.data)

    def log_message(self, format, *args):
        pass


if __name__ == '__main__':
    server = http.server.ThreadingHTTPServer(('', 9108), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    history = {}
    storage = {}
    threading.Thread(target=measure, args=(storage,), daemon=True).start()
    while True:
        Handler.data = collect(history, storage)
        time.sleep(300)
