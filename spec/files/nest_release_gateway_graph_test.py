#!/usr/bin/env python3
"""Offline CLI with disposable reviewed source and synthetic native reads."""
from dataclasses import replace
import io
import os
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
GRAPH = runpy.run_path(str(HERE / 'nest_release_graph_test.py'))
CONTROL = runpy.run_path(str(HERE / 'nest_release_controller_test.py'))
canonical, pin = CONTROL['canonical'], CONTROL['pin']


class Gateway(unittest.TestCase):
    def setUp(self):
        graph = GRAPH['GraphTest']()
        graph.setUp()
        self.addCleanup(graph.doCleanups)
        f = graph.f
        c = CONTROL['Controller']()
        c.setUp()
        key, self.sign = CONTROL['AUTH']['authority']()
        member = 'stage2-wellsburg-server'
        c.inputs['host'] = c.inputs['target']['host'] = 'gateway'
        expected = c.inputs['expected']
        expected['members'][0]['id'] = member
        for row in expected['consumers']:
            if row['project'] == 'nest/stage2':
                row['members'] = [member]
        c.inputs['target']['predecessor']['member'] = member
        c.inputs['result']['output']['member']['id'] = member
        c.inputs['result']['expectations_digest'] = GRAPH['R']['digest'](expected)
        c.inputs['target']['predecessor']['result_sha256'] = pin(canonical(c.inputs['result']))
        c.inv['outputs'] = {member: c.inputs['result']['output']}
        c.inv['graphs'][0]['members'] = [member]
        observe = c.api['expected_observation']
        p = replace(c.policy, inventory=pin(canonical(c.inv)), compiler=600, publication=601)
        reviewed = observe(p, c.inputs, c.inv)['request']
        for field in ('inputs_sha256', 'public_inputs_sha256'):
            del reviewed[field]
        repo = 'registry.gitlab.joyfullee.me/nest/config/public-controller'
        policy = dict(host='gateway', repository=repo, review_key=key.hex(), request=reviewed)
        self.selection = f.checkout / 'data/release/gateway-controller.json'
        self.fixture = f
        self.selection.write_bytes(canonical(policy))
        f.git('add', '.')
        f.git('commit', '-m', 'Synthetic Gateway selection')
        source = f.git('rev-parse', 'HEAD')
        digest = 'a' * 64
        image = repo + '@sha256:' + digest
        c.inputs['target']['executor'] = dict(source=source, image=image)
        p = replace(p, source=source, image=image, inputs=pin(canonical(c.inputs)))
        p = replace(p, graph=pin(canonical(observe(p, c.inputs, c.inv)['graph'])))
        self.row = observe(p, c.inputs, c.inv)
        c.policy, c.row = p, self.row
        self.assertEqual(c.gate()['host'], 'gateway')
        self.raw = canonical(self.row['request'])
        self.file = f.root / 'request.json'
        self.file.write_bytes(self.raw)
        self.directory = f.checkout / 'release-graph'
        self.statement = dict(kind='nest-gateway-controller-pin-v1', host='gateway', source=source,
                              image=image, request_sha256=pin(self.raw))
        self.env = dict(graph.env, CI_COMMIT_REF_NAME='main', CI_COMMIT_REF_PROTECTED='true',
                        CI_COMMIT_SHA=source, RELEASE_GRAPH_FILE=str(self.file),
                        GATEWAY_CONTROLLER_PIN=digest + '.' + self.sign(canonical(self.statement)).hex())
        self.pipeline = graph.api.pipelines[600]
        self.pipeline['sha'] = source
        self.job = dict(id=601, name='Compile release graph', ref='main', tag=False, status='running',
                        pipeline=self.pipeline, commit=dict(id=source), allow_failure=False)
        self.get = graph.api.get
        self.api = graph.api

    def invoke(self, action='--compile', **changes):
        def get(path):
            return canonical(self.job) if path == 'job' else self.get(path)
        main = GRAPH['G']['main']
        with patch.dict(os.environ, dict(self.env, **changes), clear=True), \
                patch.object(sys, 'argv', ['graph', '--ci', action]), \
                patch.dict(main.__globals__, GitLab=lambda: self.api), patch.object(self.api, 'get', get), \
                patch.object(sys, 'stderr', io.StringIO()), patch.object(sys, 'stdout', io.StringIO()):
            return main()

    def test_publication(self):
        self.job.update(name='Check release graph selection', id=599)
        self.assertEqual(self.invoke('--check-selection', CI_JOB_NAME=self.job['name'], CI_JOB_ID='599'), 0)
        self.assertFalse(self.directory.exists())
        self.job.update(name='Compile release graph', id=601)
        self.assertEqual(self.invoke(), 0)
        expected = {'graph.yml': canonical(self.row['graph']), 'request.json': self.raw,
                    'receipt.json': canonical(self.row['compiler']['receipt'])}
        self.assertEqual({path.name: path.read_bytes() for path in self.directory.iterdir()}, expected)

    def refuse(self, **changes):
        self.assertEqual(self.invoke(**changes), 1)
        self.assertFalse(self.directory.exists())

    def test_route(self):
        for origin in ('web', 'trigger', 'merge_request_event', 'push', 'parent_pipeline'):
            with self.subTest(origin=origin), patch.dict(self.pipeline, source=origin):
                self.refuse(CI_PIPELINE_SOURCE=origin)
        with patch.dict(self.pipeline, source='web'):
            self.refuse()
        with patch.dict(self.job, id=602):
            self.refuse()
        with patch.dict(self.job, allow_failure=True):
            self.refuse()
        for changes in [dict(CI_COMMIT_REF_PROTECTED='false'), dict(CI_COMMIT_BRANCH='topic'),
                        dict(CI_MERGE_REQUEST_IID='1'), dict(CI_PROJECT_ID='4'),
                        dict(CI_COMMIT_TAG='nest-release/' + self.pipeline['sha'], CI_COMMIT_BRANCH='',
                             RELEASE_GRAPH_SNAPSHOT='fixture'), dict(RELEASE_GRAPH='verify-inputs'),
                        dict(RELEASE_GRAPH_NODE='true'), dict(RELEASE_INPUTS='true'), dict(BUILD='stage3'),
                        dict(RELEASE_GRAPH_FUTURE='true'), dict(GIT_STRATEGY='clone'), dict(IMAGE='other'),
                        dict(CONTROLLER_IMAGE='other'), dict(NEST_CONTROLLER_IMAGE='other'), dict(GIT_INDEX_FILE='other'),
                        dict(RELEASE_GRAPH_IMAGE='other'), dict(GATEWAY_HOST='other')]:
            with self.subTest(changes=changes):
                self.refuse(**changes)
        with self.assertRaises(ValueError):
            GRAPH['G']['compile_graph'](self.row['request'], self.env)
        with self.assertRaises(ValueError):
            GRAPH['G']['selection'](self.row['request'])

    def test_exact_request(self):
        request = self.row['request']
        for change in [dict(image='other'), dict(host='gateway'), dict(nodes=[]), dict(script=['true']),
                       dict(kind='nest_release_graph'), dict(worker_sha256='0'*64), dict(scratch_bytes=True),
                       dict(predecessor=dict(request['predecessor'], member='stage2-other')),
                       dict(predecessor=dict(request['predecessor'], override=True))]:
            with self.subTest(change=change):
                raw = canonical(dict(request, **change))
                self.file.write_bytes(raw)
                # Even a signed pin cannot expand the reviewed source selection.
                signature = self.sign(canonical(dict(self.statement, request_sha256=pin(raw))))
                self.refuse(GATEWAY_CONTROLLER_PIN='a'*64 + '.' + signature.hex())
        for raw in (self.raw.rstrip(), b' ' + self.raw, b'{"kind":"other",' + self.raw[1:],
                    canonical(dict(request, inputs_sha256='0'*64)), canonical(dict(request, public_inputs_sha256='0'*64))):
            self.file.write_bytes(raw)
            self.refuse()

    def test_independent_pin(self):
        correct = self.env.pop('GATEWAY_CONTROLLER_PIN')
        self.refuse()
        _, other = CONTROL['AUTH']['authority']()
        for value in ('latest', 'b' + correct[1:], 'a'*64 + '.' + other(canonical(self.statement)).hex(),
                      'a'*64 + '.' + self.sign(canonical(dict(self.statement, source='f'*40))).hex()):
            self.refuse(GATEWAY_CONTROLLER_PIN=value)
        self.selection.unlink()
        self.refuse(GATEWAY_CONTROLLER_PIN=correct)

    def test_untracked_policy_does_not_enable(self):
        f = self.fixture
        f.git('rm', '--cached', 'data/release/gateway-controller.json')
        f.git('commit', '-m', 'No selection in the source object')
        source = f.git('rev-parse', 'HEAD')
        self.pipeline['sha'] = source
        self.job.update(commit=dict(id=source))
        signature = self.sign(canonical(dict(self.statement, source=source)))
        self.assertTrue(self.selection.exists())
        self.refuse(CI_COMMIT_SHA=source, GATEWAY_CONTROLLER_PIN='a'*64 + '.' + signature.hex())


if __name__ == '__main__':
    unittest.main()
