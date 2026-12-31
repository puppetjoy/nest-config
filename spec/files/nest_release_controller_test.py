#!/usr/bin/env python3
"""Only synthetic observer keys and in-memory metadata. Optional retained negative control."""
import copy
import json
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock

HERE = Path(__file__).resolve().parent
AUTH = runpy.run_path(str(HERE / 'nest_release_payload_auth_test.py'))
SCRIPT = HERE.parents[1] / 'scripts/nest-release-controller.py'
canonical, pin = AUTH['canonical'], AUTH['pin']


class Controller(unittest.TestCase):
    def setUp(self):
        fixture = AUTH['FIX']['PayloadTest']()
        fixture.setUp()
        self.inputs = fixture.inputs
        self.assertTrue(SCRIPT.is_file(), 'no independent pre-construction gate')
        self.api = runpy.run_path(str(SCRIPT))
        public, self.sign = AUTH['authority']()
        expected = self.inputs['expected']
        self.inv: dict = dict(kind='nest_os_inventory', schema=1, promotion_authorized=False,
                        release=expected['release'], sources=expected['sources'],
                        graphs=[dict(graph_pipeline=11, acceptance_job=12, members=['stage2'],
                                     graph_sha256='5'*64, acceptance_digest='sha256:'+'6'*64)],
                        outputs={'stage2': self.inputs['result']['output']})
        self.worker = b'offline worker bytes'
        self.policy = self.api['Policy'](observer=public, inventory=pin(canonical(self.inv)),
            inputs=pin(canonical(self.inputs)), worker=pin(self.worker), public_inputs='d'*64,
            source='c'*40, image=self.inputs['target']['executor']['image'],
            controller='3'*64, graph='4'*64, build_pipeline=17, build_job=18,
            compiler=21, publication=22, bridge=23,
            child=24, job=25, scratch=1048576)
        from dataclasses import replace
        template = self.api['expected_observation'](self.policy, self.inputs, self.inv)
        self.policy = replace(self.policy, graph=pin(canonical(template['graph'])))
        self.row = self.api['expected_observation'](self.policy, self.inputs, self.inv)
        self.spy = Mock(wraps=self.api['PAYLOAD']['construct'])
        self.api['PAYLOAD']['construct'] = self.spy

    def gate(self, row=None, **changes):
        raw = canonical(self.row if row is None else row)
        args = dict(inputs=self.inputs, inventory=self.inv, worker=self.worker,
                    observation=raw, signature=self.sign(raw))
        return self.api['construct'](self.policy, **dict(args, **changes))

    def test_boundary(self):
        other, sign = AUTH['authority']()
        with self.assertRaises(ValueError):
            self.gate(signature=sign(canonical(self.row)))
        self.spy.assert_not_called()
        self.assertEqual(self.gate(), self.spy._mock_wraps(**self.inputs))
        self.spy.assert_called_once()


    def test_signed_but_unsafe(self):
        for path, value in [
            ('bridges.0.pipeline.source', 'merge_request_event'),
            ('bridges.0.downstream_pipeline.protected', False),
            ('bridges.0.downstream_pipeline.id', 26), ('bridges.0.artifact_job', 99),
            ('bridges.0.graph_sha256', 'f'*64), ('bridges.0.allow_failure', True),
            ('compiler.receipt.request_sha256', 'a'*64), ('compiler.status', 'failed'),
            ('jobs.0.pipeline.sha', 'a'*40), ('jobs.0.runner_id', 125),
            ('jobs.0.argv', ['python3', 'checkout/script.py']), ('jobs.0.checkout', True),
            ('jobs.0.controller_sha256', '9'*64), ('jobs.0.resolved_image', 'latest'),
            ('jobs.0.variables.RELEASE_GRAPH_INPUT_JOB', '77'), ('bearer_job', 55),
            ('jobs', self.row['jobs']*2), ('bridges', []), ('trusted', True),
            ('worker.network', 'host'), ('worker.mounts', ['/nest']),
            ('worker.sockets', ['agent']), ('worker.credentials', ['CI_JOB_TOKEN']),
            ('worker.fds', [0, 1, 2, 3]), ('worker.privileged', 0),
            ('worker.executable_sha256', 'e'*64), ('worker.scratch.hard_limit_bytes', None),
            ('worker.env', {'SSH_AUTH_SOCK': '/agent'}), ('worker.capabilities', ['SYS_ADMIN']),
        ]:
            row = copy.deepcopy(self.row)
            obj = row
            *prefix, field = path.split('.')
            for key in prefix:
                obj = obj[int(key) if key.isdigit() else key]
            obj[field] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.gate(row)
        self.spy.assert_not_called()

    def test_graph_artifact(self):
        self.assertIn('graph', self.row, 'missing measured graph bytes binding')
        graph = self.row['graph']
        self.assertEqual(pin(canonical(graph)), self.policy.graph)
        name = 'Freeze release inputs stage3-fixture-host'
        self.assertEqual(graph[name]['tags'], ['builder', 'zen5'])
        changed = copy.deepcopy(self.row)
        changed['graph'][name]['script'] = ['true']
        with self.assertRaises(ValueError):
            self.gate(changed)
        self.spy.assert_not_called()

    def test_native_publication(self):
        receipt = self.row['compiler']['receipt']
        self.assertEqual(receipt.get('nodes'), 1)
        self.assertEqual(self.row['request']['predecessor']['acceptance_job'], 12)
        self.assertEqual(self.row['image_build']['sha'], self.policy.source)
        for key in ('sha', 'image', 'job', 'ref'):
            changed = copy.deepcopy(self.row)
            changed['image_build'][key] = 'other'
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.gate(changed)
        self.spy.assert_not_called()

    def test_pin_mismatch(self):
        for changes in [dict(worker=b'other'), dict(inventory=dict(self.inv, release='other')),
                        dict(inputs=dict(self.inputs, host='other'))]:
            with self.subTest(field=list(changes)), self.assertRaisesRegex(ValueError, 'pin'):
                self.gate(**changes)
        self.spy.assert_not_called()

    def test_unsafe_even_when_pinned(self):
        from dataclasses import replace
        original = self.policy
        for change in [dict(scratch=0), dict(scratch=True), dict(scratch=2**64),
                       dict(child=21), dict(job=22), dict(source='d'*40),
                       dict(image='latest'), dict(controller=''), dict(graph='bad')]:
            self.policy = replace(original, **change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.gate(self.api['expected_observation'](self.policy, self.inputs, self.inv))
        self.spy.assert_not_called()

    def test_inventory_join(self):
        from dataclasses import replace
        for change in [dict(graphs=[]), dict(graphs=self.inv['graphs']*2),
                       dict(outputs={}), dict(release='other'), dict(promotion_authorized=True)]:
            inv = dict(self.inv, **change)
            self.policy = replace(self.policy, inventory=pin(canonical(inv)))
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.gate(inventory=inv)
        self.spy.assert_not_called()


def retained_control(path):
    raw = Path(path).read_bytes()
    case = unittest.TestCase()
    case.assertEqual(pin(raw), 'aa3549b7dae4d6d5b24081d6fcd224ab38a6102d93a66d37d6e8d125d72b57dc')
    inv = json.loads(raw)
    api = runpy.run_path(str(SCRIPT))
    leaves = [k for k in inv['outputs'] if k.startswith('stage2-')]
    case.assertEqual(len(leaves), 12)
    for name in leaves:
        output = inv['outputs'][name]
        api['check_leaf'](inv, name, output, inv['release'], inv['sources'])
        with case.assertRaisesRegex(ValueError, 'legacy'):
            api['check_image'](inv, output['executor']['image'])
        with case.assertRaisesRegex(ValueError, 'legacy'):
            api['check_image'](inv, 'registry.example/alias@' + output['artifacts']['image'].split('@')[1])
    print(f'{len(leaves)} retained Stage 2 joins; refused legacy executors and aliased OS images')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--inventory':
        retained_control(sys.argv[2])
        del sys.argv[1:3]
    unittest.main()
