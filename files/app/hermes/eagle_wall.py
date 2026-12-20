"""Publish only display fields to Eagle, never raw inventory or credentials."""
import argparse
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

import release_digest as digest

HOSTS = 'builder1 builder2 builder3 eagle falcon gateway hawk kestrel kite merlin osprey owl runner1'.split()
# Planned outages expire; never infer intent from a failed probe.
PLANNED_UNTIL = {}
PDB = 'https://puppetdb.eyrie/pdb/query/v4/'
CHARTS = {
    'Calico': ('calico', 'tigera-operator', 'https://docs.tigera.io/calico/charts'),
    'Contour': ('ingress', 'contour', 'https://projectcontour.github.io/helm-charts'),
    'GitLab chart': ('gitlab', 'gitlab', 'https://charts.gitlab.io'),
    'MetalLB': ('metallb', 'metallb', 'https://metallb.github.io/metallb'),
    'NFS CSI': ('csi-driver-nfs', 'csi-driver-nfs', 'https://raw.githubusercontent.com/kubernetes-csi/csi-driver-nfs/master/charts'),
    'Prometheus': ('kube-prometheus-stack', 'kube-prometheus-stack', 'https://prometheus-community.github.io/helm-charts'),
    'Vault chart': ('bitwarden', 'vaultwarden', 'https://guerzon.github.io/vaultwarden'),
    'ZFS LocalPV': ('zfs-localpv', 'zfs-localpv', 'https://openebs.github.io/zfs-localpv'),
}
WATCH = {'GitLab chart', 'Honcho SDK', 'NFS CSI', 'Prometheus', 'Redis', 'Vault chart', 'ZFS LocalPV'}
# Production controllers only. Missing controllers are not successful deployments.
APPS = {
    'Calico': 'calico-system/calico-node calico-system/calico-kube-controllers',
    'cert-manager': 'cert-manager/cert-manager cert-manager/cert-manager-webhook cert-manager/cert-manager-cainjector',
    'Contour': ' '.join(f'projectcontour/ingress{role}-{part}' for role in ('', '-compute', '-workstations') for part in ('contour', 'envoy')),
    'Flight Deck': 'ai/flight-deck',
    'GitLab': 'default/gitlab-webservice-default default/gitlab-gitaly default/gitlab-sidekiq-all-in-1-v2 default/gitlab-gitlab-shell default/gitlab-kas default/gitlab-valkey default/gitlab-registry',
    'Honcho': 'ai/honcho-api ai/honcho-deriver ai/honcho-embeddings',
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
    nodes, loads, cpus, builds = pool.map(lambda p: attempt(p, lambda: records(p), {}),
                                         ['nodes', 'facts/load_averages', 'facts/processorcount', 'facts/kernelrelease'])
    result = {}
    for host, state in zip(HOSTS, pool.map(endpoint, HOSTS)):
        node = nodes.get(host, {})
        def stamp(key):
            return datetime.fromisoformat(node[key]).timestamp() if node.get(key) else None
        means = attempt(host, lambda: {k: round(100 * loads[host]['value'][k] / cpus[host]['value'], 1)
                                       for k in ('1m', '5m', '15m')}, {})
        result[host] = dict(state='Planned' if PLANNED_UNTIL.get(host, 0) > now else state,
                            report=node.get('latest_report_status'), noop=node.get('latest_report_noop'),
                            reported=stamp('report_timestamp'), sampled=stamp('facts_timestamp'),
                            kernel=builds.get(host, {}).get('value'), load=means.get('5m'), means=means)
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
    if not re.fullmatch(r'\d+\.\d+(?:\.\d+)?(?:-\d+)?', v):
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


def releases(objects, pg, previous, now, pool):
    helm = attempt('helm', lambda: json.loads(command('helm', 'list', '-A', '-o', 'json')), [])
    charts = {r['name']: r['chart'] for r in helm if r['namespace'] != 'test' and r['status'] == 'deployed'}
    def image(key):
        return objects[key]['spec']['template']['spec']['containers'][0]['image'].split('@')[0].split(':')[-1]
    live = {
        'GitLab': lambda: image('default/gitlab-webservice-default'),
        'Hermes': lambda: command('/opt/hermes-agent/bin/hermes-python', '-c', 'import hermes_cli; print(hermes_cli.__version__)'),
        'Honcho': lambda: digest.fetch_json('https://honcho.eyrie/openapi.json', timeout=8)['info']['version'],
        'Honcho SDK': lambda: digest.installed_python_package_version('honcho-ai'),
        'MariaDB': lambda: objects['default/bitwarden-mariadb']['metadata']['labels']['helm.sh/chart'].removeprefix('mariadb-'),
        'PostgreSQL': lambda: pg['spec']['imageName'].split(':')[-1].split('@')[0],
        'Redis': lambda: image('ai/honcho-redis'),
        'Vaultwarden': lambda: digest.fetch_json('https://bitwarden.eyrie/api/version', timeout=8),
        'cert-manager': lambda: charts['cert-manager'].removeprefix('cert-manager-'),
    }
    upstream = {
        'GitLab': gitlab,
        'Hermes': lambda: github('NousResearch/hermes-agent'),
        'Honcho': lambda: latest(registry_tags('plastic-labs/honcho'), r'v\d+\.\d+\.\d+'),
        'Honcho SDK': lambda: digest.fetch_json('https://pypi.org/pypi/honcho-ai/json')['info']['version'],
        'MariaDB': lambda: latest(digest.docker_tags('bitnamicharts/mariadb', ''), r'\d+\.\d+\.\d+'),
        'PostgreSQL': lambda: latest(registry_tags('cloudnative-pg/postgresql'), major('PostgreSQL') + r'\.\d+(?:-\d+)?'),
        'Redis': lambda: latest(digest.docker_tags('library/redis', major('Redis') + '.'), major('Redis') + r'\.\d+(?:\.\d+)?'),
        'Vaultwarden': lambda: github('dani-garcia/vaultwarden'),
        'cert-manager': lambda: github('cert-manager/cert-manager'),
    }
    for name, (release, chart, base) in CHARTS.items():
        live[name] = lambda r=release, c=chart: charts[r].removeprefix(c + '-')
        upstream[name] = lambda b=base, c=chart: digest.chart_index_latest(b + '/index.yaml', c)['version']
    current = dict(zip(live, pool.map(lambda k: attempt(k, lambda: stable(live[k]())), live)))
    def major(key):
        return current[key].split('.')[0]
    return dict(zip(live, pool.map(lambda k: check(k, current[k], upstream[k], previous, now), live)))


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
        pools[name] = dict(state=state, scan=scan, io=item['io'], **values)
    load = float(raw['load'])
    if not math.isfinite(load) or load < 0:
        return {}
    return dict(time=raw['time'], pools=pools, load=load,
                apps={k: stable(v) for k, v in raw['apps'].items() if k in ('gitlab', 'gitlab-runner')})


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
        hosts[host].update(load=record.get('load'), sampled=record.get('time'))

    def installed(host, app):
        return samples[host].get('apps', {}).get(app)

    versions['GitLab · Hawk'] = dict(versions['GitLab'], current=installed('hawk', 'gitlab'), sampled=samples['hawk'].get('time'))
    runners = set(installed(h, 'gitlab-runner') for h in RUNNERS)
    def runner_latest():
        tags = json.loads(digest.fetch_bytes('https://gitlab.com/api/v4/projects/250833/repository/tags?order_by=version&sort=desc&per_page=30'))
        return latest((t['name'] for t in tags), r'v\d+\.\d+\.\d+')
    seen = sorted(runners - {None}, key=digest.version_key)
    runner = check('GitLab Runner', seen[0] if seen else None, runner_latest, previous.get('versions', {}), now)
    runner.update(mixed=len(seen) > 1, partial=None in runners, sampled=min(samples[h].get('time', 0) for h in RUNNERS))
    versions['GitLab Runner'] = runner
    history = [p for p in previous.get('linuxHistory', []) if 0 < now - p[0] < 7200]
    loads = [r['load'] for r in samples.values() if r]
    history.append([now, round(sum(loads) / len(loads), 1) if len(loads) == len(linux) else None])
    return pools, history


def snapshot(previous):
    now = int(time.time())
    objects = {m['namespace'] + '/' + m['name']: obj for obj in kube('deploy,sts,ds', '-A')['items'] for m in [obj['metadata']]}
    pg = attempt('CNPG', lambda: kube('cluster.postgresql.cnpg.io', 'honcho-cnpg', '-n', 'ai'), {})
    order = ['Failed', 'Down', 'Degraded', 'Unknown', 'Changing', 'Paused', 'Ready']
    apps = {name: min((health(objects.get(k)) for k in keys.split()), key=order.index) for name, keys in APPS.items()}
    apps['PostgreSQL'] = next(({'True': 'Ready', 'False': 'Down'}.get(c['status'], 'Unknown')
                               for c in pg.get('status', {}).get('conditions', []) if c['type'] == 'Ready'), 'Unknown')
    with ThreadPoolExecutor(6) as pool:
        hosts = fleet(now, pool)
        versions = releases(objects, pg, previous.get('versions', {}), now, pool)
    pools, history = metrics(now, previous, hosts, versions)
    return dict(time=now, apps=apps, versions=versions, hosts=hosts, linuxHistory=history, pools=pools)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--publish', action='store_true')
    args = parser.parse_args()
    raw = command('kubectl', '-n', 'monitoring', 'get', 'configmap', 'eagle-wall', '--ignore-not-found', '-o', 'json')
    old = json.loads(json.loads(raw)['data']['wall.json']) if raw else {}
    data = json.dumps(snapshot(old), separators=(',', ':'))
    if args.publish:
        resource = dict(apiVersion='v1', kind='ConfigMap', metadata=dict(name='eagle-wall', namespace='monitoring'), data={'wall.json': data})
        subprocess.run(['kubectl', 'apply', '--server-side', '--field-manager=eagle-wall', '-f', '-'], input=json.dumps(resource), text=True, check=True, timeout=30)
    else:
        print(data)
