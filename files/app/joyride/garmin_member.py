"""Project just the managed Garmin fields onto delivery-owned TEST web."""
import argparse
import json
from pathlib import Path

import yaml

from garmin_secrets import NS, check_binding, get, kube, require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    check_binding()
    root = Path(__file__).resolve().parents[3]
    intent = yaml.safe_load((root / 'data/kubernetes/app/joyride/test.yaml').read_text())
    source = intent['resources']['app']['spec']['template']['spec']
    gateway = get(NS, 'deployment', 'garmin-gateway')
    require(gateway['status']['availableReplicas'] == 1)
    require(get(NS, 'service', 'garmin-gateway')['spec']['clusterIP'] == '10.96.0.60')
    live = get('test', 'deployment', 'joyride-test')
    require(live['metadata']['generation'] == live['status']['observedGeneration'])
    require(all(live['status'][key] == 1 for key in ('replicas', 'updatedReplicas', 'availableReplicas')))
    pod = live['spec']['template']['spec']
    web, = pod['containers']
    require(web['name'] == 'web' and web['image'] == gateway['spec']['template']['spec']['containers'][0]['image'])
    require(not any(item['name'].startswith('GARMIN_') for item in web['env']))
    require(not any(key.startswith('GARMIN_') for key in get('test', 'secret', 'joyride-test-runtime')['data']))
    if args.apply:
        secret = get('test', 'secret', 'joyride-test-garmin')
        require(secret['immutable'] and set(secret['data']) == {'GATEWAY_TOKEN', 'TOKEN_KEY'})
        trust = get('test', 'configmap', 'joyride-test-garmin-ca')
        require(trust['data']['7c784f69.0'].strip() == (root / 'files/certs/eyrie.crt').read_text().strip())
        require(get('test', 'ingress', 'joyride-test-garmin')['spec']['ingressClassName'] == 'contour-test')
    require(not pod.get('hostAliases'))
    require(web['envFrom'] == [{'secretRef': {'name': 'joyride-test-runtime'}}])
    require(not any(v['name'] == 'garmin-ca' for v in pod['volumes']))
    container, = source['containers']
    env, = [e for e in container['envFrom'] if e.get('prefix') == 'GARMIN_TEST_']
    mount, = [m for m in container['volumeMounts'] if m['name'] == 'garmin-ca']
    volume, = [v for v in source['volumes'] if v['name'] == 'garmin-ca']
    base = '/spec/template/spec/'
    changes = [{'op': 'test', 'path': '/metadata/resourceVersion', 'value': live['metadata']['resourceVersion']}]
    for path, value in [('hostAliases', source['hostAliases']), ('volumes/0', volume),
                        ('containers/0/envFrom/-', env), ('containers/0/volumeMounts/0', mount)]:
        changes.append({'op': 'add', 'path': base + path, 'value': value})
    command = ('patch', 'deployment', 'joyride-test', '--type=json', '-p', json.dumps(changes), '-o', 'json')
    preview = json.loads(kube('test', *command, '--dry-run=server'))
    pod['hostAliases'] = source['hostAliases']
    volume['configMap']['defaultMode'] = 420
    pod['volumes'].insert(0, volume)
    web['envFrom'].append(env)
    web['volumeMounts'].insert(0, mount)
    require(preview['spec'] == live['spec'])
    if args.apply:
        require(json.loads(kube('test', *command))['spec'] == live['spec'])
        require(get('test', 'deployment', 'joyride-test')['spec'] == live['spec'])
    print('TEST web projection verified' if args.apply else 'TEST web server preview verified')


if __name__ == '__main__':
    main()
