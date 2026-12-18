#!/usr/bin/env python3
"""Compare reviewed relay destinations to live registrations, without updating trust."""
import json
from pathlib import Path
import subprocess


def get(resources):
    return json.loads(subprocess.check_output([
        'kubectl', '--request-timeout=30s', 'get', resources, '-A', '-o', 'json',
    ]))['items']


def reference(config):
    service = config.get('service')
    if not service or service.get('port', 443) != 443 or config.get('url'):
        raise ValueError('expected a Service reference on port 443')
    return service['namespace'] + '/' + service['name']


def registrations():
    for obj in get('mutatingwebhookconfigurations,validatingwebhookconfigurations,apiservices,crds'):
        for hook in obj.get('webhooks', []):
            yield reference(hook['clientConfig'])
        spec = obj.get('spec', {})
        conversion = spec.get('conversion') or {}
        if conversion.get('strategy') == 'Webhook':
            yield reference(conversion['webhook']['clientConfig'])
        if obj['kind'] == 'APIService' and spec.get('service'):
            yield reference(spec)


def main():
    inventory = json.loads((Path(__file__).resolve().parents[1] / 'files/scripts/eyrie-egress.json').read_text())
    expected = inventory['services']
    changes = set(registrations()) ^ set(expected)
    if changes:
        raise SystemExit('Review changed registrations: ' + ', '.join(sorted(changes)))
    services = {s['metadata']['namespace'] + '/' + s['metadata']['name']: s for s in get('services')}
    for name, address in expected.items():
        service = services[name]
        spec = service['spec']
        if (service['metadata'].get('deletionTimestamp') or spec.get('clusterIP') != address or
                not any(p['port'] == 443 and p['protocol'] == 'TCP' for p in spec['ports'])):
            raise SystemExit('Review Service: ' + name)
    nodes = {n['metadata']['name']: n for n in get('nodes')}
    for name, address in inventory['nodes'].items():
        node = nodes[name]
        status = node['status']
        if (node['metadata'].get('deletionTimestamp') or status['daemonEndpoints']['kubeletEndpoint']['Port'] != 10250 or
                [a['address'] for a in status['addresses'] if a['type'] == 'InternalIP'] != [address] or
                not any(c['type'] == 'Ready' and c['status'] == 'True' for c in status['conditions'])):
            raise SystemExit('Review Node: ' + name)
    print(len(expected), 'registered Services and', len(inventory['nodes']), 'retained nodes match policy')


if __name__ == '__main__':
    main()
