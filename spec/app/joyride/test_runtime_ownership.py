"""Infrastructure ownership/admission contract; no app runtime execution in CI."""
from pathlib import Path
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[3]
APP_KEYS = ('worker', 'app', 'internal_web_app', 'ops_app', 'trusted_test_app')


def app_containers(resources):
    return [c for key in APP_KEYS for c in resources[key]['spec']['template']['spec']['containers']]


class RuntimeOwnership(unittest.TestCase):
    def test_local_backup_data_is_readonly_and_test_only(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/service/joyride-test.yaml').read_text())
        pod = data['resources']['backup']['spec']['jobTemplate']['spec']['template']['spec']
        backup, = pod['containers']
        self.assertEqual(backup['command'], [
            'python3', '-B', '/trusted/backup.py', '--stage-root', '/scratch',
            '--file-source', 'local-readonly', '--format', 'objects-v2',
        ])
        self.assertEqual(data['joyride_operations_image'],
                         'registry.gitlab.joyfullee.me/joy/joyride/app@sha256:'
                         '84ee376636921e0125bb3da608a21a0da9771d053109478c07d1290a5a67ed7b')
        mount, = [m for m in backup['volumeMounts'] if m['mountPath'] == '/data']
        self.assertEqual(mount, {'name': 'source', 'mountPath': '/data', 'readOnly': True})
        volume, = [v for v in pod['volumes'] if v['name'] == mount['name']]
        self.assertEqual(volume, {'name': 'source', 'persistentVolumeClaim': {
            'claimName': 'joyride-test-data', 'readOnly': True,
        }})
        self.assertNotIn('fsGroup', pod.get('securityContext', {}))
        self.assertNotIn('fsGroupChangePolicy', pod.get('securityContext', {}))
        security = backup['securityContext']
        self.assertEqual(security['runAsUser'], 0)
        self.assertIs(security['allowPrivilegeEscalation'], False)
        self.assertIs(security['readOnlyRootFilesystem'], True)
        self.assertEqual(security['capabilities'], {'add': ['DAC_OVERRIDE'], 'drop': ['ALL']})
        prod = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride/joyride.yaml').read_text())
        other_pods = [data['resources']['monitor']['spec']['jobTemplate']['spec']['template']['spec'],
                      prod['resources']['backup']['spec']['jobTemplate']['spec']['template']['spec']]
        for other in other_pods:
            for container in other['containers']:
                self.assertNotIn('/data', [m['mountPath'] for m in container.get('volumeMounts', [])])
                self.assertNotIn('DAC_OVERRIDE', container.get('securityContext', {})
                                 .get('capabilities', {}).get('add', []))

    def test_private_proxy_egress_tracks_isolated_listener_services(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride/test.yaml').read_text())
        resources = data['resources']
        policy = resources['test_access_policy']['spec']
        expected = []
        for key in ('internal_web', 'trusted_test'):
            service = resources[key]['spec']
            expected.append({
                'to': [{'podSelector': {'matchLabels': service['selector']}}],
                'ports': [{'protocol': 'TCP', 'port': service['ports'][0]['targetPort']}],
            })
        self.assertEqual(policy['egress'][:-1], expected)
        self.assertEqual(policy['egress'][-1], {
            'to': [{'namespaceSelector': {'matchLabels': {'kubernetes.io/metadata.name': 'kube-system'}},
                    'podSelector': {'matchLabels': {'k8s-app': 'kube-dns'}}}],
            'ports': [{'protocol': 'UDP', 'port': 53}, {'protocol': 'TCP', 'port': 53}],
        })
        self.assertEqual(policy['ingress'], [{
            'from': [{'ipBlock': {'cidr': '172.22.4.3/32'}}],
            'ports': [{'protocol': 'TCP', 'port': 8443}],
        }])

    def test_test_mail_identity_and_environment_credential_boundary(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride/test.yaml').read_text())
        resources = data['resources']
        secret = resources['runtime']
        self.assertNotIn('EMAIL_HOST_USER', secret['data'])
        self.assertEqual(secret['data']['EMAIL_HOST_PASSWORD'],
                         '%{nest::service::joyride::email_host_password_base64}')
        pod = resources['worker']['spec']['template']['spec']
        for container in app_containers(resources) + [c for c in pod['initContainers'] if 'envFrom' in c]:
            with self.subTest(container=container['name']):
                env = {row['name']: row.get('value') for row in container['env']}
                self.assertEqual(env['EMAIL_HOST'], 'smtp.gmail.com')
                self.assertEqual(env['EMAIL_HOST_USER'], 'joy@joyridedc.com')
                self.assertEqual(env['DEFAULT_FROM_EMAIL'], 'Friday Night Joyride <hello@joyridedc.com>')
                self.assertEqual(env['MAIL_ENABLED'], '1')
                self.assertEqual(env['TEST_MAIL_ALLOWLIST'], 'joy@joyfullee.me,joyfulskater@gmail.com')
                self.assertIn({'secretRef': {'name': '%{nest::kubernetes::service}-runtime'}}, container['envFrom'])
        contract = (ROOT / 'manifests/service/joyride.pp').read_text()
        self.assertIn('$test_smtp_password == undef', contract)
        self.assertIn("$test_smtp_password.unwrap == ''", contract)
        self.assertIn("base64('encode', $test_smtp_password.unwrap).chomp", contract)
        self.assertNotIn("$runtime_secrets.unwrap['EMAIL_HOST_PASSWORD']", contract)
        self.assertNotIn("$runtime_secrets.unwrap['EMAIL_HOST_USER']", contract)
        self.assertNotIn('prod_smtp_password', contract)
        self.assertIn('if !$is_test and !$is_production', contract)
        test_branch, production_branch = contract.split('  if $is_test {', 1)[1].split('  } else {', 1)
        self.assertIn('$test_smtp_password.unwrap', test_branch)
        self.assertNotIn('$production_smtp_password', test_branch)
        self.assertIn('$production_smtp_password.unwrap', production_branch)
        self.assertNotIn('$test_smtp_password', production_branch)

    def test_routing_response_windows_are_scoped_and_private(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride/test.yaml').read_text())
        resources = data['resources']
        ordinary = resources['ingress']
        timeout = 'projectcontour.io/response-timeout'
        windows = {
            'routing_propose_ingress': ('/admin/routing/propose', 'Exact', '45s'),
            'routing_reviews_ingress': ('/admin/routing/reviews', 'Prefix', '60s'),
        }
        for name, (path, path_type, duration) in windows.items():
            ingress = resources[name]
            self.assertEqual(ingress['kind'], 'Ingress')
            self.assertEqual(ingress['metadata']['annotations'], {
                'ingress.kubernetes.io/force-ssl-redirect': 'true', timeout: duration,
            })
            self.assertEqual(ingress['spec']['ingressClassName'], ordinary['spec']['ingressClassName'])
            self.assertEqual(ingress['spec']['tls'], ordinary['spec']['tls'])
            self.assertEqual(ingress['spec']['rules'], [{
                'host': ordinary['spec']['rules'][0]['host'],
                'http': {'paths': [{
                    'path': path, 'pathType': path_type,
                    'backend': {'service': {
                        'name': '%{nest::kubernetes::service}-internal-web', 'port': {'number': 8003},
                    }},
                }]},
            }])
        for name, resource in resources.items():
            if resource.get('kind') == 'Ingress' and name not in windows:
                self.assertNotIn(timeout, resource['metadata'].get('annotations', {}))
        containers = resources['app']['spec']['template']['spec']['containers']
        for container in containers:
            if container['name'] in ('web', 'internal-web'):
                self.assertEqual(container['command'][container['command'].index('--timeout') + 1], '60')

    def test_test_rollout_keeps_serving_version_until_application_ready(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride/test.yaml').read_text())
        deployment = data['resources']['app']['spec']
        self.assertEqual(deployment['replicas'], 1)
        self.assertEqual(deployment['strategy'], {
            'type': 'RollingUpdate', 'rollingUpdate': {'maxUnavailable': 0, 'maxSurge': 1},
        })
        self.assertEqual(deployment['minReadySeconds'], 10)
        pod = deployment['template']['spec']
        self.assertEqual(pod['terminationGracePeriodSeconds'], 150)
        containers = {row['name']: row for row in app_containers(data['resources'])}
        for name in ('web', 'internal-web'):
            self.assertEqual(containers[name]['readinessProbe']['httpGet']['path'], '/sign-in')
        for name in ('web', 'internal-web', 'ops', 'trusted-test'):
            row = containers[name]
            self.assertEqual(row['startupProbe']['failureThreshold'], 60)
            self.assertEqual(row['lifecycle']['preStop']['exec']['command'],
                             ['python', '-c', 'import time; time.sleep(15)'])
            self.assertIn('--graceful-timeout', row['command'])
            self.assertEqual(row['command'][row['command'].index('--graceful-timeout') + 1], '125')

    def test_nest_ci_has_no_application_release(self):
        ci = yaml.safe_load((ROOT / '.gitlab-ci.yml').read_text())
        self.assertFalse(any(name.startswith('Publish Joyride') for name in ci))
        self.assertNotIn('trigger:', (ROOT / '.gitlab-ci.yml').read_text())
        for name in ('release_informational.py', 'release_evidence_runtime.py',
                     'Containerfile.info', 'Containerfile.evidence', 'bootstrap.py',
                     'backup.py', 'monitor.py', 'installed_test_producer.py'):
            self.assertFalse((ROOT / 'files/app/joyride' / name).exists())

    def test_operational_image_is_independently_pinned(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride.yaml').read_text())
        self.assertRegex(data['joyride_operations_image'],
                         r'^registry.gitlab.joyfullee.me/joy/joyride/app@sha256:[0-9a-f]{64}$')

    def test_self_service_delivery_has_only_exact_test_workload_authority(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride/test.yaml').read_text())
        resources = data['resources']
        self.assertEqual(resources['delivery_role']['rules'], [
            {'apiGroups': ['apps'], 'resources': ['deployments'],
             'resourceNames': ['joyride-test-worker', 'joyride-test', 'joyride-test-internal-web',
                               'joyride-test-ops', 'joyride-test-trusted-test'], 'verbs': ['get', 'patch']},
            {'apiGroups': [''], 'resources': ['configmaps'],
             'resourceNames': ['joyride-test-delivery-journal'], 'verbs': ['get', 'update']},
        ])
        self.assertEqual(resources['delivery_role']['metadata']['namespace'], 'test')
        self.assertNotIn('data', resources['delivery_journal'])
        controller = resources['delivery_controller']['spec']
        self.assertEqual(controller['concurrencyPolicy'], 'Forbid')
        pod = controller['jobTemplate']['spec']['template']['spec']
        self.assertEqual(pod['serviceAccountName'], 'joyride-test-delivery')
        self.assertNotIn('envFrom', pod['containers'][0])
        self.assertFalse(resources['artifact_import']['spec']['jobTemplate']['spec']
                         ['template']['spec']['automountServiceAccountToken'])
        self.assertEqual(set(resources['scripts']['binaryData']),
                         {'import_artifacts.py', 'test_delivery_controller.py', 'install_routing_graph.py', 'bootstrap_gate.py', 'cache_routing_graph.py'})
        self.assertRegex(data['joyride_image'], r'@sha256:[0-9a-f]{64}$')
        self.assertFalse(resources['app']['spec']['template']['spec']['automountServiceAccountToken'])

    def test_ordinary_ci_deploy_scope_is_test_only(self):
        data = yaml.safe_load((ROOT / 'data/kubernetes/app/joyride/test.yaml').read_text())
        containers = app_containers(data['resources'])
        for container in containers:
            scopes = next(env['value'] for env in container['env'] if env['name'] == 'OPS_SCOPES').split(',')
            self.assertIn('deploy:test', scopes)
            self.assertNotIn('deploy:production', scopes)
            self.assertNotIn('deploy', scopes)

    def test_backup_admission_has_no_authority_and_helper_is_read_only(self):
        for path in ('data/kubernetes/service/joyride-test.yaml',
                     'data/kubernetes/app/joyride/joyride.yaml'):
            with self.subTest(path=path):
                data = yaml.safe_load((ROOT / path).read_text())
                pod = data['resources']['backup']['spec']['jobTemplate']['spec']['template']['spec']
                initializer, = pod['initContainers']
                self.assertEqual(initializer['image'], "%{lookup('joyride_operations_image')}")
                self.assertEqual(initializer['volumeMounts'], [{'name': 'scripts', 'mountPath': '/trusted'}])
                self.assertNotIn('env', initializer)
                self.assertNotIn('envFrom', initializer)
                self.assertIs(pod['automountServiceAccountToken'], False)
                self.assertIs(initializer['securityContext']['runAsNonRoot'], True)
                self.assertEqual(initializer['command'][:4], ['python', '-I', '-B', '-c'])
                expected_hash = ('b7016a68f34f305d17937c3e2fdff5df0f1a19d1c3da30c9943e91c354514c80'
                                 if path.endswith('joyride-test.yaml') else
                                 '0bd5c397f068b7e9eed784ce48afcd0abf4eeb4ae3b5a11c53aaa04939415f5c')
                self.assertIn(expected_hash, initializer['command'][-1])
                self.assertIn('os.O_EXCL', initializer['command'][-1])
                backup, = pod['containers']
                self.assertEqual(backup['command'][2], '/trusted/backup.py')
                self.assertIs(next(m for m in backup['volumeMounts'] if m['name'] == 'scripts')['readOnly'], True)
                self.assertEqual(next(v for v in pod['volumes'] if v['name'] == 'scripts')['emptyDir'], {'sizeLimit': '1Mi'})

if __name__ == '__main__':
    unittest.main()
