#!/usr/bin/env python3
"""Report live TEST infrastructure state without replaying historical replicas."""
import argparse
import json
import subprocess

PREFIXES = ('gitlab-', 'puppet-', 'registry', 'bitwarden-',
            'kube-prometheus-stack-test-', 'prometheus-kube-prometheus-stack-test-')
CLUSTERS = {'gitlab-cnpg', 'puppet-cnpg'}


def status():
    result = subprocess.run([
        'kubectl', '-n', 'test', 'get',
        'deployment,statefulset,clusters.postgresql.cnpg.io,cronjob,scheduledbackups.postgresql.cnpg.io',
        '-o', 'json',
    ], capture_output=True, text=True, check=True, timeout=60)
    for item in json.loads(result.stdout)['items']:
        name = item['metadata']['name']
        kind = item['kind']
        spec = item['spec']
        observed = item.get('status', {})
        if kind == 'Cluster' and name in CLUSTERS:
            hibernated = any(c['type'] == 'cnpg.io/hibernation' and c['status'] == 'True'
                             for c in observed.get('conditions', []))
            print(name, 'hibernated:', hibernated, 'phase:', observed.get('phase', 'unknown'))
        elif kind in ('Deployment', 'StatefulSet') and (name == 'jump' or name.startswith(PREFIXES)):
            print(name, 'ready/desired:', observed.get('readyReplicas', 0), '/', spec.get('replicas', 1))
        elif kind in ('CronJob', 'ScheduledBackup') and name.startswith(PREFIXES):
            print(name, 'suspended:', spec.get('suspend', False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status',))
    parser.parse_args()
    status()


if __name__ == '__main__':
    main()
