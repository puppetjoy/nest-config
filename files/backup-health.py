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
    'puppet': ('default', 3, 120, 5), 'registry': ('default', 6, 165, 100),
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
    if name == 'registry':
        target = os.readlink(d / 'current')
        if not re.fullmatch(r'generations/[0-9]{8}T[0-9]{6}-[0-9]+', target):
            raise ValueError('selector')
        root = d / target
        if (root / '.complete').read_text().strip() != root.name or not (root / 'data/docker/registry/v2/blobs').is_dir():
            raise ValueError('incomplete')
        return regular(root / '.complete')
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


def evaluate(now, policy, schedule, runs, publication, database=False, parked=False, history=None):
    ns, hours, minutes, _ = policy
    spec = schedule['spec']
    if parked and spec.get('suspend') and now < stamp(REVIEW):
        return 'maintenance', 0
    if spec.get('suspend'):
        return 'suspended', 0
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
        elif 'Complete' not in conditions and (run.get('spec', {}).get('suspend') or now - start > grace):
            return 'blocked', 0
    if not database and any(a['uid'] not in {r['metadata']['uid'] for r in owned} for a in schedule.get('status', {}).get('active', [])):
        return 'blocked', 0
    # Some CronJobs keep only one failed Job. Keep the last two distinct
    # failures across scans until success; a restart falls back to API history.
    if history is not None:
        uid = schedule['metadata']['uid']
        failed = sorted(set(history.get(uid, []) + failed))[-2:]
        history[uid] = failed
    recent = [t for t in failed if t > success]
    if len(recent) >= 2:
        return 'repeated_failure', max(recent)
    if not success or not publication:
        return 'missing', max(recent, default=0)
    if publication > now + 300 or now - min(success, publication) > hours * 3600 + grace + (3600 if ns != 'joyride' and not database else 0):
        return 'stale', max(recent, default=0)
    return 'healthy', max(recent, default=0)


def measure(storage):
    # Directory walks (particularly cloned registry generations) can take
    # minutes on cold disks. Never delay the publication/scheduler poll.
    while True:
        for name, (_, _, _, budget) in POLICY.items():
            if not budget:
                continue
            try:
                storage[name] = (usage(ROOT / name), time.time())
            except OSError as exc:
                print(name, 'allocation', type(exc).__name__, flush=True)
        time.sleep(3600)


def collect(history, storage):
    now = time.time()
    rows = []
    cache = {}

    def items(path):
        if path not in cache:
            cache[path] = api(path)
        return cache[path]

    for name, policy in POLICY.items():
        ns, hours, minutes, budget = policy
        database = not budget
        key = 'gitlab-cnpg-backup' if database else name + '-backup'
        label = f'producer="{ns}/{key}"'
        failure = publication = 0
        try:
            base = 'postgresql.cnpg.io/v1/' if database else 'batch/v1/'
            schedule = next(x for x in items(base + ('scheduledbackups' if database else 'cronjobs'))
                            if x['metadata']['namespace'] == ns and x['metadata']['name'] == key)
            runs = items(base + ('backups' if database else 'jobs'))
            parked = False
            if database:
                parked = ns == 'test' and any(x['metadata']['name'] == 'gitlab-cnpg' and x['metadata']['namespace'] == ns and
                                              x['metadata'].get('annotations', {}).get('cnpg.io/hibernation') == 'on'
                                              for x in items(base + 'clusters'))
                for store in items('barmancloud.cnpg.io/v1/objectstores'):
                    if store['metadata']['namespace'] == ns and store['metadata']['name'] == 'gitlab-cnpg-backups':
                        window = store.get('status', {}).get('serverRecoveryWindow', {}).get('gitlab-cnpg', {})
                        publication = stamp(window.get('lastSuccessfulBackupTime'))
                        if not parked and publication and publication - stamp(window.get('firstRecoverabilityPoint')) > 17 * 86400:
                            rows.append(f'nest_backup_retention_overdue{{{label}}} 1')
            else:
                d = ROOT / name
                if name in storage:
                    allocated, measured = storage[name]
                    rows.append(f'nest_backup_allocated_bytes{{{label}}} {allocated}')
                    rows.append(f'nest_backup_measured_seconds{{{label}}} {measured}')
                rows.append(f'nest_backup_growth_budget_bytes{{{label}}} {budget * 2**30}')
                if name == 'joyride' and (len(list(d.glob('*.tar'))) > 26 or len(list(d.glob('*.manifest.json'))) > 32):
                    rows.append(f'nest_backup_retention_overdue{{{label}}} 1')
                try:
                    publication = published(name, d)
                except (OSError, ValueError, KeyError, TypeError):
                    publication = 0
            state, failure = evaluate(now, policy, schedule, runs, publication, database, parked, history)
        except StopIteration:
            state = 'missing_schedule'
        except Exception as exc:
            print(name, type(exc).__name__, flush=True)
            state = 'observation_failed'
        rows.append(f'nest_backup_state{{{label},reason="{state}"}} 1')
        rows.append(f'nest_backup_published_seconds{{{label}}} {publication}')
        rows.append(f'nest_backup_failure_seconds{{{label}}} {failure}')
    disk = os.statvfs(ROOT / 'gitlab')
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
