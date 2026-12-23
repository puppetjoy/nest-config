"""Publish only display fields to Eagle, never raw inventory or credentials."""
import argparse
from contextlib import closing
import os
import sqlite3
import yaml
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import math
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
import urllib.request

import release_digest as digest

HOSTS = 'builder1 builder2 builder3 eagle falcon gateway hawk kestrel kite merlin osprey owl runner1'.split()
# Planned outages expire; never infer intent from a failed probe.
PLANNED_UNTIL = {}
PDB = 'https://puppetdb.eyrie/pdb/query/v4/'
WATCH = {'Honcho SDK', 'NFS CSI', 'Prometheus', 'Redis', 'ZFS LocalPV', 'Kubernetes', 'MariaDB'}
GITHUB = {
    'Calico': 'projectcalico/calico', 'Contour': 'projectcontour/contour',
    'MetalLB': 'metallb/metallb', 'NFS CSI': 'kubernetes-csi/csi-driver-nfs',
    'Prometheus': 'prometheus/prometheus', 'Puppet': 'OpenVoxProject/openvox-server',
    'ZFS LocalPV': 'openebs/zfs-localpv',
}
# Production controllers only. Missing controllers are not successful deployments.
APPS = {
    'Calico': 'calico-system/calico-node calico-system/calico-kube-controllers',
    'cert-manager': 'cert-manager/cert-manager cert-manager/cert-manager-webhook cert-manager/cert-manager-cainjector',
    'Contour': ' '.join(f'projectcontour/ingress{role}-{part}' for role in ('', '-compute', '-workstations') for part in ('contour', 'envoy')),
    'Flight Deck': 'ai/flight-deck',
    'GitLab': 'default/gitlab-webservice-default default/gitlab-gitaly default/gitlab-sidekiq-all-in-1-v2 default/gitlab-gitlab-shell default/gitlab-kas default/gitlab-valkey default/gitlab-registry',
    'Honcho': 'ai/honcho-api ai/honcho-deriver',
    'Joyride': 'joyride/joyride joyride/joyride-worker joyride/joyride-internal-web',
    'MariaDB': 'default/bitwarden-mariadb',
    'MetalLB': 'metallb-system/metallb-controller metallb-system/metallb-speaker',
    'NFS CSI': 'kube-system/csi-nfs-controller kube-system/csi-nfs-node',
    'PatternKit': 'ai/patternkit ai/patternkit-vault-route ai/patternkit-workbench ai/patternkit-workbench-egress',
    'Plex': 'media/plex',
    'Prometheus': 'monitoring/prometheus-kube-prometheus-stack-prometheus monitoring/kube-prometheus-stack-operator monitoring/kube-prometheus-stack-grafana',
    'Puppet': 'default/puppet-puppetdb default/puppet-puppetserver default/puppet-puppetboard',
    'Redis': 'ai/honcho-redis',
    'Vaultwarden': 'default/bitwarden-vaultwarden',
    'ZFS LocalPV': 'openebs/zfs-localpv-controller openebs/zfs-localpv-node',
}


def attempt(label, fn, default=None):
    try:
        return fn()
    except Exception as exc:
        print(label, type(exc).__name__, file=sys.stderr)
        return default


def command(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def kube(*args):
    return json.loads(command('kubectl', 'get', *args, '-o', 'json'))


def endpoint(host):
    try:
        with socket.create_connection((host + '.nest', 22), timeout=2):
            return 'Online'
    except socket.gaierror:
        return 'Unknown'
    except OSError:
        return 'Offline'


def fleet(now, pool):
    def records(path):
        return {r['certname']: r for r in json.loads(digest.fetch_bytes(PDB + path, timeout=8))}
    nodes, builds, memory, uptime, loads, cpus, systems = pool.map(
        lambda p: attempt(p, lambda: records(p), {}),
        ['nodes', 'facts/kernelrelease', 'facts/memory', 'facts/system_uptime', 'facts/load_averages', 'facts/processorcount', 'facts/kernel'])
    result = {}
    for host, state in zip(HOSTS, pool.map(endpoint, HOSTS)):
        node = nodes.get(host, {})
        def stamp(key):
            return datetime.fromisoformat(node[key]).timestamp() if node.get(key) else None
        result[host] = dict(state='Planned' if PLANNED_UNTIL.get(host, 0) > now else state,
                            report=node.get('latest_report_status'), noop=node.get('latest_report_noop'),
                            reported=stamp('report_timestamp'), sampled=stamp('facts_timestamp'),
                            os=systems.get(host, {}).get('value'),
                            kernel=builds.get(host, {}).get('value'))
        if -30 <= now - (stamp('facts_timestamp') or 0) < 86400:
            result[host].update(cpu=cpus.get(host, {}).get('value'),
                                total=memory.get(host, {}).get('value', {}).get('system', {}).get('total_bytes'))
        if result[host]['os'] == 'Darwin' and -30 <= now - (stamp('facts_timestamp') or 0) < 360:
            def darwin():
                ram = memory[host]['value']['system']
                return dict(load=100 * loads[host]['value']['5m'] / cpus[host]['value'],
                            ram=100 * ram['used_bytes'] / ram['total_bytes'], uptime=uptime[host]['value']['seconds'])
            result[host].update(attempt(host, darwin, {}))
    return result


def health(obj):
    if not obj:
        return 'Unknown'
    s = obj['status']
    count = obj['spec'].get('replicas', s.get('desiredNumberScheduled'))
    if not count:
        return 'Paused'
    if any(c.get('reason') == 'ProgressDeadlineExceeded' or (c['type'] == 'ReplicaFailure' and c['status'] == 'True') for c in s.get('conditions', [])):
        return 'Failed'
    if s.get('observedGeneration') != obj['metadata']['generation']:
        return 'Changing'
    ready = s.get('numberReady', s.get('readyReplicas', 0))
    if ready < count:
        return 'Degraded' if ready else 'Down'
    if s.get('updatedNumberScheduled', s.get('updatedReplicas', 0)) != count or s.get('numberAvailable', s.get('availableReplicas', 0)) < count:
        return 'Changing'
    return 'Ready'


def stable(value):
    v = str(value).removeprefix('v')
    if not re.fullmatch(r'\d+\.\d+(?:\.\d+){0,2}(?:-\d+)?', v):
        raise ValueError('not a stable version')
    return v


def registry_tags(repo):
    # The PostgreSQL repository exceeds the digest's 10,000-tag cap.
    headers = {'Authorization': 'Bearer ' + digest.ghcr_token(repo)}
    last = ''
    for _ in range(100):
        url = f'https://ghcr.io/v2/{repo}/tags/list?n=1000&last={last}'
        batch = digest.fetch_json(url, headers=headers)['tags']
        yield from batch
        if len(batch) < 1000:
            return
        if batch[-1] == last:
            break
        last = batch[-1]
    raise ValueError('incomplete tag index')


def gitlab():
    versions = [v for path in ('releases', 'patch-releases')
                for entry in digest.parse_atom_feed(f'https://docs.gitlab.com/releases/{path}.xml')
                for v in digest.gitlab_versions_from_title(entry['title'])]
    return max(versions, key=digest.version_key)


def github(repo):
    return digest.fetch_json(f'https://api.github.com/repos/{repo}/releases/latest')['tag_name']


def latest(tags, pattern):
    return max((t for t in tags if re.fullmatch(pattern, t)), key=digest.version_key)


def check(name, current, fetch, previous, now):
    # A failed retry retains a known update but cannot certify currency.
    prior = previous.get(name, {})
    major = (current or '').split('.')[0] if name in ('Redis', 'PostgreSQL') else None
    if prior.get('major') != major:
        prior = {}
    row = dict(prior, current=current, major=major, watch=name in WATCH)
    if 0 <= now - prior.get('attempt', 0) < (1800 if prior.get('error') else 21600):
        return row
    value = attempt(name, lambda: stable(fetch()))
    if value:
        row.update(latest=value, checked=now)
    row.update(error=not value, attempt=now)
    return row


def mariadb():
    base = 'https://downloads.mariadb.org/rest-api/mariadb/'
    branch = max((x['release_id'] for x in digest.fetch_json(base, timeout=8)['major_releases']
                  if x['release_status'] == 'Stable'), key=digest.version_key)
    return latest(digest.fetch_json(base + stable(branch) + '/', timeout=8)['releases'], r'\d+\.\d+\.\d+')


def server_package(image):
    # Resolve the running immutable manifest, not the rolling tag or base OS version.
    repo = 'openvoxproject/openvoxserver'
    ref = image.removeprefix('ghcr.io/' + repo + '@')
    if not re.fullmatch('sha256:[a-f0-9]{64}', ref):
        raise ValueError
    headers = {'Authorization': 'Bearer ' + digest.ghcr_token(repo),
               'Accept': 'application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'}
    base = 'https://ghcr.io/v2/' + repo + '/'
    config = digest.fetch_json(base + 'manifests/' + ref, headers=headers, timeout=8)['config']['digest']
    request = urllib.request.Request(base + 'blobs/' + config)
    request.add_unredirected_header('Authorization', headers['Authorization'])
    with urllib.request.urlopen(request, timeout=8) as response:
        meta = json.loads(response.read(1048576))
    step = next(x['created_by'] for x in meta['history'] if 'openvox-server=${OPENVOXSERVER_VERSION}' in x.get('created_by', ''))
    match = re.search(r' OPENVOXSERVER_VERSION=(\d+\.\d+\.\d+)-', step)
    if not match:
        raise ValueError
    return match[1]


def releases(objects, pg, previous, now, pool, image_id, api):
    def image(key, index=0):
        return objects[key]['spec']['template']['spec']['containers'][index]['image'].split('@')[0].split(':')[-1]
    def puppet():
        prior = previous.get('Puppet', {})
        if image_id and image_id == prior.get('image') and prior.get('current'):
            return prior['current']
        return server_package(image_id)
    def plex():
        return digest.fetch_json('https://plex.eyrie/identity', timeout=8)['MediaContainer']['version'].split('-')[0]
    live = {
        'Calico': lambda: image('calico-system/calico-node'),
        'Contour': lambda: image('projectcontour/ingress-contour'),
        'MetalLB': lambda: image('metallb-system/metallb-controller'),
        'NFS CSI': lambda: image('kube-system/csi-nfs-node', -1),
        'Prometheus': lambda: image('monitoring/prometheus-kube-prometheus-stack-prometheus').removesuffix('-distroless'),
        'Puppet': puppet, 'Plex': plex, 'Kubernetes': lambda: api,
        'ZFS LocalPV': lambda: image('openebs/zfs-localpv-node', -1),
        'GitLab': lambda: image('default/gitlab-webservice-default'),
        'Hermes': lambda: command('/opt/hermes-agent/bin/hermes-python', '-c', 'import hermes_cli; print(hermes_cli.__version__)'),
        'Honcho': lambda: digest.fetch_json('https://honcho.eyrie/openapi.json', timeout=8)['info']['version'],
        'Honcho SDK': lambda: digest.installed_python_package_version('honcho-ai'),
        'MariaDB': lambda: objects['default/bitwarden-mariadb']['metadata']['labels']['app.kubernetes.io/version'],
        'PostgreSQL': lambda: pg['spec']['imageName'].split(':')[-1].split('@')[0],
        'Redis': lambda: image('ai/honcho-redis'),
        'Vaultwarden': lambda: digest.fetch_json('https://bitwarden.eyrie/api/version', timeout=8),
        'cert-manager': lambda: image('cert-manager/cert-manager'),
    }
    upstream = {
        'GitLab': gitlab,
        'Hermes': lambda: github('NousResearch/hermes-agent'),
        'Honcho': lambda: latest(registry_tags('plastic-labs/honcho'), r'v\d+\.\d+\.\d+'),
        'Honcho SDK': lambda: digest.fetch_json('https://pypi.org/pypi/honcho-ai/json')['info']['version'],
        'MariaDB': mariadb,
        'Plex': lambda: digest.fetch_json('https://plex.tv/api/downloads/5.json', timeout=8)['computer']['Linux']['version'].split('-')[0],
        'Kubernetes': lambda: digest.fetch_text('https://dl.k8s.io/release/stable.txt', timeout=8).strip(),
        'PostgreSQL': lambda: latest(registry_tags('cloudnative-pg/postgresql'), major('PostgreSQL') + r'\.\d+(?:-\d+)?'),
        'Redis': lambda: latest(digest.docker_tags('library/redis', major('Redis') + '.'), major('Redis') + r'\.\d+(?:\.\d+)?'),
        'Vaultwarden': lambda: github('dani-garcia/vaultwarden'),
        'cert-manager': lambda: github('cert-manager/cert-manager'),
    }
    upstream.update({name: lambda r=repo: github(r) for name, repo in GITHUB.items()})
    current = dict(zip(live, pool.map(lambda k: attempt(k, lambda: stable(live[k]())), live)))
    def major(key):
        return current[key].split('.')[0]
    result = dict(zip(live, pool.map(lambda k: check(k, current[k], upstream[k], previous, now), live)))
    if result['Puppet']['current']:
        result['Puppet']['image'] = image_id
    return result


SAMPLES = Path('/nest/home/.eagle-wall')
RUNNERS = 'builder1 builder2 builder3 falcon hawk kestrel owl runner1'.split()


def sample(host, now):
    with (SAMPLES / (host + '.json')).open() as stream:
        raw = json.loads(stream.read(32768))
    if not -30 <= now - raw['time'] < 360:
        return {}
    pools = {}
    for name, item in raw['pools'].items():
        if not re.fullmatch(r'[a-zA-Z0-9_.:-]{1,255}', name):
            continue
        state = item['state']
        if not re.fullmatch('[A-Z]+', state) or type(item['io']) is not bool:
            continue
        scan = item['scan'] if item['scan'] in ('SCRUB', 'RESILVER') else None
        values = {k: item[k] for k in ('used', 'free', 'errors')}
        if not all(type(n) is int and n >= 0 for n in values.values()) or values['used'] > 100:
            pools[name] = dict(state=state, scan=scan)
            continue
        if type(item.get('size')) is int and 0 < item['size'] < 2**63:
            values['size'] = item['size']
        pools[name] = dict(state=state, scan=scan, io=item['io'], **values)
    load = float(raw['load'])
    if not math.isfinite(load) or load < 0:
        return {}
    extra = {k: raw[k] for k in ('uptime', 'failed') if type(raw.get(k)) is int and 0 <= raw[k] < 2**40}
    if type(raw.get('ram')) in (int, float) and 0 <= raw['ram'] <= 100:
        extra['ram'] = raw['ram']
    if type(raw.get('used')) is int and type(raw.get('total')) is int and 0 <= raw['used'] <= raw['total'] and 0 < raw['total'] < 2**60:
        extra.update(used=raw['used'], total=raw['total'])
    busy, count = raw.get('cpuUsage') or (None, None)
    if isinstance(count, int) and 0 < count <= 4096 and isinstance(busy, (float, int)) and 0 <= busy <= count:
        extra['cpuUsage'] = [busy, count]
    if raw.get('system') in ('running', 'degraded', 'starting', 'initializing', 'maintenance', 'stopping'):
        extra['system'] = raw['system']
    return dict(**extra, time=raw['time'], pools=pools, load=load,
                apps={k: stable(v) for k, v in raw['apps'].items() if k == 'gitlab-runner'})


def metrics(now, previous, hosts, versions):
    linux = [h for h in HOSTS if h != 'merlin']
    samples = {h: attempt(h, lambda: sample(h, now), {}) for h in linux}
    mounts = attempt('mountpoints', lambda: json.loads(digest.fetch_bytes(PDB + 'facts/mountpoints', timeout=8)), [])
    pools = []
    for host, record in samples.items():
        mounted = next((r['value'] for r in mounts if r['certname'] == host), {})
        names = {m['device'].split('/')[0] for m in mounted.values() if m.get('filesystem') == 'zfs'}
        names.update(p['name'] for p in previous.get('pools', []) if p['host'] == host and p['name'] != '—')
        current = record.get('pools', {})
        for name in (names | current.keys()) or {'—'}:
            pools.append(dict(host=host, name=name, time=record.get('time'), **current.get(name, {})))
        hosts[host].update(sampled=record.get('time'), **{k: record.get(k) for k in ('load', 'ram', 'uptime', 'system', 'failed')})

    def installed(host, app):
        return samples[host].get('apps', {}).get(app)

    runners = set(installed(h, 'gitlab-runner') for h in RUNNERS)
    def runner_latest():
        tags = json.loads(digest.fetch_bytes('https://gitlab.com/api/v4/projects/250833/repository/tags?order_by=version&sort=desc&per_page=30'))
        return latest((t['name'] for t in tags), r'v\d+\.\d+\.\d+')
    seen = sorted(runners - {None}, key=digest.version_key)
    runner = check('GitLab Runner', seen[0] if seen else None, runner_latest, previous.get('versions', {}), now)
    runner.update(mixed=len(seen) > 1, partial=None in runners, sampled=min(samples[h].get('time', 0) for h in RUNNERS))
    versions['GitLab Runner'] = runner
    pairs = [sample.get('cpuUsage') for sample in samples.values()]
    cpu = list(map(sum, zip(*pairs))) if all(pairs) else None
    return pools, aggregate_ram(samples), cpu


def aggregate_ram(samples):
    # Use the exact same Linux cohort for numerator and denominator.
    if not samples or any('used' not in r or 'total' not in r for r in samples.values()):
        return None
    return [sum(r[key] for r in samples.values()) for key in ('used', 'total')]


# Active LocalPV roots and Kestrel's Roost (files and block share one pool).
BACKING = {('falcon', 'data'), ('falcon', 'nest'), ('owl', 'owl'), ('kestrel', 'roost')}
EXPECTED_POOLS = BACKING | {(h, h) for h in HOSTS if h != 'merlin'} | {
    (h, 'data') for h in ('builder1', 'builder2', 'builder3', 'runner1')}
WORKERS = {'eagle', 'kite', 'owl', 'falcon'}


def capacity(hosts, nodes, pools):
    def total(values):
        values = list(values)
        if values and all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in values):
            return sum(values)

    unique = {}
    for pool in pools:
        key = pool['host'], pool['name']
        reading = pool.get('size'), pool.get('free'), pool.get('time')
        if unique.setdefault(key, reading) != reading:
            unique[key] = None  # Conflicting samples cannot establish a total.

    def storage(keys):
        used = size = 0
        times = []
        for key in keys:
            reading = unique.get(key)
            if not reading:
                return None
            capacity, free, stamp = reading
            if not (type(capacity) is int and capacity > 0 and type(free) is int and 0 <= free <= capacity and stamp):
                return None
            used += capacity - free
            size += capacity
            times.append(stamp)
        return dict(used=used, total=size, time=min(times))

    nest = storage(EXPECTED_POOLS | unique.keys())
    shared = storage(BACKING)
    fleet = [hosts.get(h, {}) for h in HOSTS]
    workers = [nodes.get(h, {}).get('capacity', [None, None]) for h in WORKERS | nodes.keys()]
    return dict(nest=[total(h.get('cpu') for h in fleet), total(h.get('total') for h in fleet),
                      nest and nest['total']],
                eyrie=[total(n[0] for n in workers), total(n[1] for n in workers),
                       shared and shared['total']],
                storage=dict(nest=nest, eyrie=shared))


def quantity(value):
    match = re.fullmatch(r'(\d+(?:\.\d+)?)([a-zA-Z]*)', value)
    if not match:
        raise ValueError
    number, suffix = match.groups()
    return float(number) * {'': 1, 'n': 1e-9, 'u': 1e-6, 'm': .001, 'Ki': 1024, 'Mi': 2**20, 'Gi': 2**30}[suffix]


def usage(values):
    return [quantity(values[k]) for k in ('cpu', 'memory')]


def readings(kind, now):
    rows = json.loads(command('kubectl', 'get', '--raw', '/apis/metrics.k8s.io/v1beta1/' + kind))['items']
    return {(r['metadata'].get('namespace'), r['metadata']['name']): r for r in rows
            if -30 <= now - datetime.fromisoformat(r['timestamp']).timestamp() < 90
            and 0 < float(r['window'].removesuffix('s')) <= 90}


def workloads(objects, pg, now):
    # Walk controller UIDs, not name prefixes (dev, TEST and sidecars overlap).
    owners = {objects[k]['metadata']['uid']: app for app, keys in APPS.items() for k in keys.split() if k in objects}
    if pg:
        owners[pg['metadata']['uid']] = 'PostgreSQL'
    def owner(obj):
        return next((o['uid'] for o in obj['metadata'].get('ownerReferences', []) if o.get('controller')), None)
    for rs in kube('rs', '-A')['items']:
        if owner(rs) in owners:
            owners[rs['metadata']['uid']] = owners[owner(rs)]
    rows = attempt('pod metrics', lambda: readings('pods', now), {})
    groups, images, pods = {}, set(), {}
    for pod in kube('pods', '-A', '--field-selector=status.phase=Running')['items']:
        app = owners.get(owner(pod))
        if not app:
            continue
        meta = pod['metadata']
        if app == 'Puppet':
            images.update(c['imageID'] for c in pod['status'].get('containerStatuses', []) if c['name'] == 'puppet-puppetserver')
        key = meta['namespace'], meta['name']
        pods.setdefault(app, []).append([*key, meta['uid'], pod['spec'].get('hostNetwork', False)])
        groups.setdefault(app, {})[key] = {c['name'] for c in pod['spec']['containers']}
    def total(group):
        values = []
        for key, expected in group.items():
            containers = {c['name']: usage(c['usage']) for c in rows[key]['containers']}
            if not expected <= containers.keys():
                return None
            values.extend(containers.values())
        return list(map(sum, zip(*values)))
    resources = {app: attempt(app, lambda: total(group)) for app, group in groups.items()}
    return resources, next(iter(images)) if len(images) == 1 else None, pods


def workers(now):
    rows = attempt('node metrics', lambda: readings('nodes', now), {})
    result = {}
    for node in kube('nodes')['items']:
        name, status = node['metadata']['name'], node['status']
        result[name] = dict(cap=usage(status['allocatable']), capacity=usage(status['capacity']),
                            version=status['nodeInfo']['kubeletVersion'].lstrip('v'),
                            used=attempt(name, lambda: usage(rows[None, name]['usage'])))
    return result


def history(previous, key, now, value):
    return [p for p in previous.get(key, []) if 0 < now - p[0] < 7200][-60:] + [[now, value]]


ROOT = Path.home() / '.hermes'
PROFILE = ROOT / 'profiles/talon'


def cached(previous, key, now, fn):
    result = attempt(key, fn)
    if result is not None:
        return dict(result, time=now)
    last = previous.get(key, {})
    return dict(last if now - last.get('time', 0) < 1800 else {}, stale=True)


AGENTS = ('beryl', 'quill', 'star', 'talon')
DAY = 86400


def daily(history, now, activity):
    # Attribute each indivisible counter increment to its observation time.
    # Never prorate the interval straddling the cutoff or bridge a lost tick.
    cutoff = now - DAY
    points = [p for p in history if cutoff < p[0] <= now]
    if activity and 0 < activity[0] <= 180 and (not points or points[-1][0] <= now - activity[0]):
        points.append([now, *activity])
    points = points[-1500:]  # Bound the ConfigMap even under repeated manual runs.
    if not points:
        return points, None
    coverage = sum(min(end - cutoff, duration) for end, duration, _, _ in points)
    if not coverage:  # Only break markers remain.
        return points, None
    return points, [coverage, sum(p[2] for p in points), sum(p[3] for p in points)]


def account(snapshot, ledger):
    now = snapshot['time']
    agents = snapshot['agents']
    rows = agents.get('rows', {})
    local = snapshot['inference']
    updated = {}
    for name in (*AGENTS, 'local'):
        panel = local if name == 'local' else agents
        row = local if name == 'local' else rows.get(name, {})
        activity = None
        if panel.get('time') == now and not panel.get('stale'):
            if name == 'local':
                activity = local.get('activity')
            elif len(samples := row.get('samples', [])) >= 2:
                activity = [a - b for a, b in zip(samples[-1], samples[-2])]
        points, day = daily(ledger.get(name, []), now, activity)
        # Retain the end of an unobserved interval until it rolls out, even
        # after the last good point before the break has expired.
        if points and points[-1][0] < now:
            points.append([now, 0, 0, 0])
        gap = any(not point[1] for point in points) or any(
            prev[0] != curr[0] - curr[1] for prev, curr in zip(points, points[1:]))
        updated[name] = points
        row['dayGap'] = gap
        row['day'] = day
    return updated


def token_samples(samples, now, totals):
    # Keep only the last observed pair, including on upgrade from a longer series.
    if None in totals:
        return []
    current = [now, *totals]
    if samples:
        last = samples[-1]
        if 0 < now - last[0] <= 180 and all(a <= b for a, b in zip(last[1:], totals)):
            return [last, current]
    return [current]


def roster(previous, now):
    gateway = json.loads((ROOT / 'gateway_state.json').read_text())
    with closing(sqlite3.connect(f'file:{ROOT}/state.db?mode=ro', uri=True, timeout=1)) as db:
        beat = db.execute('SELECT max(last_heartbeat) FROM gateway_heartbeats').fetchone()[0]
    alive = -10 <= now - (beat or 0) < 100 and gateway['gateway_state'] == 'running'

    def agent(name):
        home = ROOT / 'profiles' / name
        with closing(sqlite3.connect(f'file:{home}/state.db?mode=ro', uri=True, timeout=1)) as db:
            runs = db.execute("SELECT count(*) FROM session_admissions WHERE status='started' "
                              "AND owner_epoch=(SELECT epoch FROM runtime_epoch)").fetchone()[0]
            totals = list(db.execute('SELECT coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0) FROM session_model_usage').fetchone())
        model = yaml.safe_load((home / 'config.yaml').read_text())['model']['default']
        online = name in gateway['served_profiles'] and name not in gateway['parked_profiles']
        state = 'Unknown' if not alive else 'Offline' if not online else 'Active' if runs else 'Idle'
        # Difference cumulative provider accounting, not whole sessions touched in the window.
        prior = previous.get('agents', {})
        samples = [] if prior.get('stale') else prior.get('rows', {}).get(name, {}).get('samples', [])
        return dict(state=state, runs=runs if alive and online else None,
                    model=model if re.fullmatch(r'[\w.:-]{1,48}', model) else None,
                    samples=token_samples(samples, now, totals))
    rows = {name: attempt(name, lambda: agent(name), {}) for name in AGENTS}
    pairs = [((row or {}).get('samples') or [])[-2:] for row in rows.values()]
    rates = None
    if all(len(pair) == 2 and 0 < now - pair[0][0] <= 180 for pair in pairs):
        rates = [sum((b[i] - a[i]) * 60 / (now - a[0]) for a, b in pairs) for i in (1, 2)]
    return dict(rows=rows, trend=history(previous.get('agents', {}), 'trend', now, rates))


def limits():
    # Only export numeric usage fields. GET the official credit list only for a positive balance.
    program = """
import json, time
from datetime import datetime
import agent.account_usage as usage
s = usage.fetch_account_usage('openai-codex', read_only=True)
count = ((s.raw or {}).get('rate_limit_reset_credits') or {}).get('available_count')
if type(count) is not int or count < 0:
    count = None
expiry = None
if count:
    try:
        token, base, account = usage._resolve_codex_usage_credentials(None, None)
        details = usage._get_json(usage._codex_backend_urls(base)[1], usage._codex_headers(token, account), timeout=4)
        dates = [datetime.fromisoformat(c['expires_at']).timestamp() for c in details['credits']
                 if c['status'].lower() == 'available' and c.get('expires_at')]
        if details['available_count'] == count:
            expiry = min((d for d in dates if d > time.time()), default=None)
    except Exception:
        pass  # An unavailable list must not hide the independent usage summary.
print(json.dumps(dict(banked=count, expiry=expiry, windows=[
    [w.label, w.used_percent, w.reset_at.timestamp() if w.reset_at else None]
    for w in s.windows if w.scope == 'account' and w.used_percent is not None])))
"""
    return json.loads(subprocess.check_output(['/opt/hermes-agent/venv/bin/python', '-B', '-c', program],
                      env=dict(os.environ, HERMES_HOME=str(PROFILE)), stderr=subprocess.DEVNULL, timeout=21))


def inference(previous, now):
    metrics = digest.fetch_bytes('https://llm.eyrie/metrics', timeout=5).decode()
    model = json.loads(digest.fetch_bytes('https://llm.eyrie/v1/models', timeout=5))['data'][0]['id']
    values = {k: float(v) for k, v in re.findall(r'^llamacpp:(\w+) ([0-9.eE+-]+)$', metrics, re.M)}
    totals = [values['prompt_tokens_total'], values['tokens_predicted_total']]
    old = previous.get('inference', {})
    activity = None
    seconds = [values['prompt_seconds_total'], values['tokens_predicted_seconds_total']]
    if (old.get('model') == model and old.get('totals') and not old.get('stale')
            and 0 < now - old['time'] <= 180 and old.get('seconds')
            and all(a >= b for a, b in zip(seconds, old['seconds']))):
        deltas = [a - b for a, b in zip(totals, old['totals'])]
        if min(deltas) >= 0:
            activity = [now - old['time'], *deltas]
    speeds = None
    if activity:
        speeds = [n / (a - b) if a > b and n > 0 else None
                  for n, a, b in zip(activity[1:], seconds, old['seconds'])]
    trend = history(old if old.get('model') == model else {}, 'trend', now, speeds)
    return dict(model=model, totals=totals, activity=activity, seconds=seconds, trend=trend, busy=values['requests_processing'], queued=values['requests_deferred'],
                prompt=values['prompt_tokens_seconds'], generation=values['predicted_tokens_seconds'])


def memory():
    node = kube('cluster.postgresql.cnpg.io', 'honcho-cnpg', '-n', 'ai')['status']['currentPrimary']
    sql = """BEGIN READ ONLY; SET LOCAL statement_timeout='4s';
        SELECT (SELECT count(*) FROM messages WHERE deleted_at IS NULL),
               (SELECT count(*) FROM documents WHERE deleted_at IS NULL),
               (SELECT count(*) FROM queue WHERE NOT processed),
               (SELECT count(*) FROM documents WHERE deleted_at IS NULL AND created_at > now()-interval '24 hours');
        COMMIT;"""
    result = command('kubectl', '-n', 'ai', 'exec', node, '-c', 'postgres', '--', 'psql', '-XqAt', '-d', 'honcho', '-c', sql)
    return dict(zip(('messages', 'documents', 'queued', 'growth'), map(int, result.split('|')), strict=True))


def git(*args):
    return json.loads(subprocess.check_output(['/usr/bin/glab', 'api', '--hostname', 'gitlab.joyfullee.me', *args],
                      env=dict(os.environ, GLAB_CONFIG_DIR=str(PROFILE / 'glab')), timeout=7, stderr=subprocess.DEVNULL))


# Sync mirrors have no validation job on an intentionally skipped push. Hermes
# validates a supplied SHA, not the branch on which the controller happens to run.
SYNC_ONLY = {'nest/forks/' + name for name in ('u-root', 'zsbl', 'opensbi', 'fip', 'rkbin', 'u-boot',
                                               'arm-trusted-firmware')} | {'nest/gentoo/haskell', 'nest/gentoo/portage',
                                                                          'nest/gentoo/stage3'}
NO_PUSH = {'nest/tap', 'nest/forks/hermes-agent'}
ACTIVE = {'CREATED', 'WAITING_FOR_RESOURCE', 'PREPARING', 'PENDING', 'RUNNING', 'SCHEDULED'}
HEALTH_QUERY = """query($path: ID!, $branch: String!) {
  project(fullPath:$path) {
    visibility repository {commit(ref:$branch){sha}}
    push:pipelines(ref:$branch,source:"push",first:2){nodes{...run}}
    runs:pipelines(ref:$branch,first:6){nodes{...run}}
    pipelineSchedules(first:20){pageInfo{hasNextPage} nodes{active ref cron nextRunAt lastPipeline{id}}}
  }
}
fragment run on Pipeline {
  id sha source status createdAt
  jobs(first:60){pageInfo{hasNextPage} nodes{name status retried allowFailure finishedAt}}
}"""


def stamp(value):
    return int(datetime.fromisoformat(value).timestamp())


def classify(path, branch, obj, previous, now):
    head = obj['repository']['commit']['sha']
    schedules = obj['pipelineSchedules']
    if not head or schedules['pageInfo']['hasNextPage']:
        raise ValueError('Incomplete CI policy')
    runs = {r['id']: r for key in ('push', 'runs') for r in obj[key]['nodes']
            if r['source'] in ('push', 'web', 'api', 'trigger', 'pipeline', 'schedule')}
    ordered = sorted(runs.values(), key=lambda r: int(r['id'].split('/')[-1]), reverse=True)
    current = [r for r in ordered if r['sha'] == head]
    if path in NO_PUSH:
        current = [r for r in current if r['source'] == 'schedule']
    push = next((r for r in current if r['source'] == 'push'), None)
    gap = gap_since = None
    if not push and path not in SYNC_ONLY | NO_PUSH:
        gap = 'Missing branch checks'
    active = [s for s in schedules['nodes'] if s['active'] and s['ref'] == branch]
    if path == 'nest/overlay' and not active:
        gap = 'Daily check missing'
    for schedule in active:
        # Nest currently has daily schedules only. Fail closed on a new cadence.
        latest = runs.get((schedule['lastPipeline'] or {}).get('id'))
        if not re.fullmatch(r'\d+ \d+ \* \* \*', schedule['cron']):
            gap = 'Unknown check cadence'
        elif not latest or latest['sha'] != head:
            gap = 'Scheduled checks missing'
        elif now - stamp(latest['createdAt']) > DAY + 3600 or stamp(schedule['nextRunAt']) < now - 3600:
            gap = 'Daily check overdue'
            gap_since = min(stamp(latest['createdAt']) + DAY, stamp(schedule['nextRunAt']))

    # Replay attempts oldest first. A different job (e.g. another release
    # target) cannot resolve a failure. Retried attempts supply onset only.
    failed = dict(previous.get('blockers', {}))
    building = passed = False
    latest_runs = {}
    for run in current:
        names = tuple(sorted(j['name'] for j in run['jobs']['nodes'] if not j['allowFailure'] and not j['retried']))
        key = (run['source'], names if run['source'] not in ('push', 'schedule') else ())
        latest_runs.setdefault(key, run['id'])
    # On a new head, carry the last broken branch through a rebuild or
    # cancellation, not arbitrary historical failures before a green push.
    prior = []
    if path not in NO_PUSH | SYNC_ONLY and (not push or push['status'] != 'SUCCESS'):
        for run in ordered:
            if run in current:
                continue
            if run['status'] == 'SUCCESS' and run['source'] == 'push':
                break
            if run['status'] == 'FAILED':
                prior.append(run)
    for run in reversed(current + prior):
        jobs = run['jobs']
        incomplete = jobs['pageInfo']['hasNextPage'] or any(j['allowFailure'] is None or j['retried'] is None for j in jobs['nodes'])
        if incomplete:
            gap = 'Incomplete job list'
        required = [j for j in jobs['nodes'] if j['allowFailure'] is False]
        live = [j for j in required if j['retried'] is False]
        for job in sorted(required, key=lambda j: not j['retried']):
            name = job['name']
            if job['status'] == 'FAILED':
                since = stamp(job['finishedAt']) if job['finishedAt'] else None
                if name not in failed or since and (not failed[name] or since < failed[name]):
                    failed[name] = since
            elif (job['status'] == 'SUCCESS' and not job['retried'] and run in current
                  and not incomplete and job['finishedAt']
                  and stamp(job['finishedAt']) >= (failed.get(name) or 0)):
                failed.pop(name, None)
        if run not in current:
            continue
        # Only the latest attempt of an equivalent set of checks determines
        # progress and gaps; retain failures while a retry is in flight.
        if run['id'] not in latest_runs.values():
            continue
        state = run['status']
        if state in ACTIVE:
            building = True
        elif state == 'SKIPPED' and path in SYNC_ONLY and not live:
            continue
        elif state == 'SUCCESS' and live and all(j['status'] == 'SUCCESS' and j['finishedAt'] for j in live):
            passed = True
        elif state == 'FAILED' and not any(j['status'] == 'FAILED' for j in live):
            gap = 'Blocking job unavailable'
        elif state != 'FAILED':
            missing = next((j for j in live if j['status'] != 'SUCCESS'), None)
            gap_since = stamp(missing['finishedAt']) if missing and missing['finishedAt'] else None
            gap = (missing['name'] if missing else 'Branch checks') + ' · ' + (state.lower() if state != 'SUCCESS' else 'incomplete')
    if failed:
        name = min(failed, key=lambda k: failed[k] or now)
        return dict(health='Failing', reason=name, since=failed[name], blockers=failed, retry=building)
    if gap:
        return dict(health='Degraded', reason=gap, since=gap_since)
    return dict(health='Building' if building else 'Healthy' if passed else 'Unmonitored')


def project_health(project, previous):
    path, branch = project['path_with_namespace'], project['default_branch']
    response = git('graphql', '-f', 'query=' + HEALTH_QUERY, '-f', 'path=' + path, '-f', 'branch=' + branch)
    obj = response['data']['project']
    if response.get('errors') or obj['visibility'] != 'public':
        raise ValueError('CI unavailable')
    return classify(path, branch, obj, previous, time.time())


def pipelines(project):
    fields = """fragment jobFields on CiJob {id name stage{name} runner{id} startedAt finishedAt createdAt status pipeline{... on Pipeline{source}}}"""
    query = """query($path: ID!) {
      project(fullPath:$path) {
        name visibility
        jobs(statuses:[RUNNING,PENDING,WAITING_FOR_RESOURCE,PREPARING],first:20){
          pageInfo{hasNextPage}
          nodes{...jobFields}
        }
      }
    }""" + fields
    # GitLab permits only one Project.jobs selection per operation. Keep the active page independent.
    recent = """query($path: ID!) { project(fullPath:$path) { visibility
        recent:jobs(statuses:[SUCCESS,FAILED,CANCELED],first:12){
          nodes{...jobFields}
        }
      }
    }""" + fields
    path = project['path_with_namespace']
    obj = git('graphql', '-f', 'query=' + query, '-f', 'path=' + path)['data']['project']
    if obj['visibility'] != 'public':
        return None
    result = dict(name=obj['name'].strip(), jobs=[], more=obj['jobs']['pageInfo']['hasNextPage'])
    done = attempt('recent', lambda: git('graphql', '-f', 'query=' + recent, '-f', 'path=' + path)['data']['project'])
    if done and done['visibility'] != 'public':
        return None
    result['historyPartial'] = not done
    seen = set()
    for job in obj['jobs']['nodes'] + (done['recent']['nodes'] if done else []):
        if job['id'] in seen:
            continue
        seen.add(job['id'])
        if job['finishedAt'] and time.time() - stamp(job['finishedAt']) > 86400:
            continue
        runner = job['runner']
        result['jobs'].append(dict(name=job['name'][:64], stage=job['stage']['name'][:32], status=job['status'],
                                   mr=job['pipeline'].get('source') == 'merge_request_event',
                                   runner=runner['id'].split('/')[-1] if runner else None,
                                   finished=stamp(job['finishedAt']) if job['finishedAt'] else None,
                                   since=stamp(job['startedAt'] or job['createdAt'])))
    return result


def builds(previous=None):
    prior = {row.get('project'): row for row in (previous or {}).get('rows', [])}
    projects = []
    while True:
        page = git('groups/nest/projects?include_subgroups=true&with_shared=false&archived=false&visibility=public'
                   f'&per_page=100&page={len(projects) // 100 + 1}')
        projects.extend(page)
        if len(page) < 100:
            break
    public = [p for p in projects if p.get('public_jobs') and p.get('builds_access_level') == 'enabled'
              and p['visibility'] == 'public' and p['path_with_namespace'].startswith('nest/') and p.get('default_branch')]

    def collect(project):
        old = prior.get(project['id'], {})
        row = attempt('jobs', lambda: pipelines(project)) or dict(name=project['name'].strip(), jobs=[], historyPartial=True)
        result = attempt('health', lambda: project_health(project, old))
        if not result:
            result = dict(health='Degraded', reason='Checks unavailable', incomplete=True)
            if old.get('blockers'):
                result.update(health='Failing', reason=old['reason'], since=old.get('since'), blockers=old['blockers'])
        return dict(row, project=project['id'], **result)

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(collect, public))
    for project, row in zip(public, rows):
        if sum(p['name'].strip().casefold() == row['name'].casefold() for p in public) > 1:
            row['name'] += ' · ' + project['namespace']['name']
    return dict(rows=rows, partial=not public or any(row.get('incomplete') for row in rows))


def runners():
    def runner(r):
        detail = attempt('runner', lambda: git('runners/' + str(r['id'])), {})
        tags = detail.get('tag_list', [])
        role = next((label for tag, label in [('r10k', 'R10k'), ('builder', 'Build'), ('owl', 'CI'),
                                             ('runner', 'CI'), ('amd64', 'CI')] if tag in tags), None)
        version = attempt('version', lambda: stable(detail.get('version')))
        return dict(id=r['id'], arch=detail.get('architecture'), role=role,
                    host=r['description'] if r['description'] in RUNNERS else 'Runner', version=version,
                    state='Paused' if r['paused'] else 'Offline' if r['status'] != 'online' else
                    {'active': 'Busy', 'idle': 'Online'}.get(r.get('job_execution_status'), 'Unknown'))
    with ThreadPoolExecutor(3) as pool:
        return dict(rows=list(pool.map(runner, git('groups/nest/runners?per_page=100'))))


def snapshot(previous):
    now = int(time.time())
    objects = {m['namespace'] + '/' + m['name']: obj for obj in kube('deploy,sts,ds', '-A')['items'] for m in [obj['metadata']]}
    pg = attempt('CNPG', lambda: kube('cluster.postgresql.cnpg.io', 'honcho-cnpg', '-n', 'ai'), {})
    order = ['Failed', 'Down', 'Degraded', 'Unknown', 'Changing', 'Paused', 'Ready']
    apps = {name: min((health(objects.get(k)) for k in keys.split()), key=order.index) for name, keys in APPS.items()}
    embeddings = attempt('BGE-M3', lambda: digest.fetch_json('http://172.22.4.3:18083/health', timeout=3), {})
    if embeddings.get('ready') is not True and apps['Honcho'] == 'Ready':
        apps['Honcho'] = 'Degraded'
    apps['PostgreSQL'] = next(({'True': 'Ready', 'False': 'Down'}.get(c['status'], 'Unknown')
                               for c in pg.get('status', {}).get('conditions', []) if c['type'] == 'Ready'), 'Unknown')
    api = attempt('API', lambda: stable(json.loads(command('kubectl', 'get', '--raw', '/version'))['gitVersion']))
    apps['Kubernetes'] = 'Ready' if attempt('readyz', lambda: command('kubectl', 'get', '--raw', '/readyz')) == 'ok' else 'Unknown'
    with ThreadPoolExecutor(6) as pool:
        hosts = fleet(now, pool)
        resources, image, pods = attempt('workloads', lambda: workloads(objects, pg, now), ({}, None, {}))
        nodes = attempt('workers', lambda: workers(now), {})
        cache = previous.get('versions', {}) if previous.get('appVersions') else {}
        versions = releases(objects, pg, cache, now, pool, image, api)
    pools, ram, cpu = metrics(now, previous, hosts, versions)
    complete = WORKERS <= nodes.keys() and all(n['used'] for n in nodes.values())
    trends = {key: history(previous, key, now, sum(n['used'][i] for n in nodes.values()) if complete else None)
              for i, key in enumerate(('cores', 'workingSet'))}
    sources = dict(agents=lambda: roster(previous, now), inference=lambda: inference(previous, now), memory=memory, limits=limits,
                   builds=lambda: builds(previous.get('builds')), runners=runners)
    with ThreadPoolExecutor(6) as pool:
        panels = dict(zip(sources, pool.map(lambda k: cached(previous, k, now, sources[k]), sources)))
    return dict(**panels, fleetCPU=history(previous, 'fleetCPU', now, cpu[0] if cpu else None), cpu=cpu,
                time=now, apps=apps, versions=versions, appVersions=True, hosts=hosts, pools=pools,
                ioPods=pods, resources=resources, workers=nodes, capacity=capacity(hosts, nodes, pools), ram=ram,
                weighted=history(previous, 'weighted', now, 100 * ram[0] / ram[1] if ram else None), **trends)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    raw = command('kubectl', '-n', 'monitoring', 'get', 'configmap', 'eagle-wall', '--ignore-not-found', '-o', 'json')
    files = json.loads(raw)['data'] if raw else {}
    current = snapshot(json.loads(files.get('wall.json', '{}')))
    ledger = account(current, json.loads(files.get('tokens.json', '{}')))
    data = json.dumps(current, separators=(',', ':'))
    if args.publish:
        resource = dict(apiVersion='v1', kind='ConfigMap', metadata=dict(name='eagle-wall', namespace='monitoring'),
                        data={'wall.json': data, 'tokens.json': json.dumps(ledger, separators=(',', ':'))})
        subprocess.run(['kubectl', 'apply', '--server-side', '--field-manager=eagle-wall', '-f', '-'], input=json.dumps(resource), text=True, check=True, timeout=30)
    else:
        print(data)