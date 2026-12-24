#!/usr/bin/env python3
"""Offline operator, bearer identity and native snapshot lineage proofs."""

import copy
import hashlib
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
T = runpy.run_path(str(ROOT / 'spec/files/nest_release_graph_test.py'))
S = runpy.run_path(str(ROOT / 'scripts/nest-release-snapshot.py'))
G, R = S['G'], S['R']


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = T['GraphTest']()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        api = self.api = fixture.api
        self.sha = fixture.f.sha
        self.ref = 'nest-release/' + self.sha
        original = copy.deepcopy(api.graph)
        self.release = original['expectations']['release']
        api.graph['snapshot'] = dict(pipeline=400, job=401)
        api.jobs['nest/config', 401] = api.make_job('nest/config', 400, 401, 'Compile release graph')
        api.artifacts['nest/config', 401, 'release-graph/request.json'] = original
        api.artifacts['nest/config', 401, 'release-graph/receipt.json'] = dict(
            kind='nest_release_graph_publication', source=self.sha, pipeline=400, job=401,
            request_sha256=hashlib.sha256(R['canonical'](original)).hexdigest())
        for number in (600, 650, 850):
            api.pipelines[number].update(ref=self.ref, tag=True)
        for rows in api.bridges.values():
            for row in rows:
                for key in ('pipeline', 'downstream_pipeline'):
                    if row[key]['project_id'] == 3:
                        row[key].update(ref=self.ref, tag=True)
        api.pipelines[400] = api.pipeline(400, 'api', 'success')
        api.pipelines[900] = api.pipeline(900, 'parent_pipeline', 'success')
        self.job = dict(api.jobs['nest/config', 601], status='running', ref=self.ref, tag=True,
                        pipeline=copy.deepcopy(api.pipelines[600]))
        self.tag = dict(name=self.ref, protected=True, target=self.sha, commit=dict(id=self.sha), message=None)
        self.rules = [dict(name=self.ref, create_access_levels=[dict(access_level=40)])]
        self.branch = dict(name='main', protected=True, commit=dict(id=self.sha))
        self.project = dict(id=3, path_with_namespace='nest/config', default_branch='main',
                            ci_pipeline_variables_minimum_override_role='maintainer')
        self.twin = []
        self.existing = []
        get = api.get

        def read(path):
            if path == 'job':
                return R['canonical'](self.job)
            if '/repository/tags/' in path:
                return R['canonical'](self.tag)
            if '/repository/branches?' in path:
                return R['canonical'](self.twin)
            return get(path)

        api.get = read
        self.replies = {'': self.project, '/protected_tags?per_page=100': self.rules,
                        '/repository/branches/main': self.branch, '/pipelines/600': api.pipelines[600],
                        '/repository/branches?search=%5Enest-release%2F' + self.sha + '%24': self.twin,
                        '/repository/tags?search=%5Enest-release%2F' + self.sha + '%24': self.existing,
                        '/merge_requests/42': dict(iid=42, target_project_id=3, target_branch='main',
                                                   state='merged', merge_commit_sha=self.sha)}
        api.read = self.replies.__getitem__
        api.submit = Mock(return_value=copy.deepcopy(api.pipelines[600]))
        self.env = dict(fixture.env, CI_COMMIT_TAG=self.ref, CI_COMMIT_REF_NAME=self.ref,
                        RELEASE_GRAPH_SNAPSHOT=self.release)
        del self.env['CI_COMMIT_BRANCH']
        fixture.node_env.update(CI_COMMIT_TAG=self.ref, CI_COMMIT_REF_NAME=self.ref,
                                RELEASE_GRAPH_INPUT_SHA256=hashlib.sha256(R['canonical'](api.graph)).hexdigest())

    def issue(self, created=False):
        return S['issuance'](self.api, self.api.graph, self.sha, 42, self.release, created)

    def test_main_moves_after_issuance_through_acceptance(self):
        self.assertEqual(self.issue()['phase'], 'preflight')
        sealed = self.issue(True)
        self.branch.update(commit=dict(id='f' * 40))
        self.assertEqual(S['submit'](self.api, self.api.graph, sealed)['pipeline'], 600)
        body = self.api.submit.call_args.args[0]
        self.assertEqual(body['ref'], self.ref)
        self.assertEqual([v['key'] for v in body['variables']],
                         ['RELEASE_GRAPH', 'RELEASE_GRAPH_SNAPSHOT', 'RELEASE_GRAPH_FILE'])
        G['compile_graph'](self.api.graph, self.env, self.api)
        pipeline = self.api.pipeline
        def tagged(*args, **kwargs):
            row = pipeline(*args, **kwargs)
            if row['project_id'] == 3:
                row.update(ref=self.ref, tag=True)
            return row
        self.api.pipeline = tagged
        env = self.fixture.completed()
        bridge = R['load'](self.fixture.f.checkout / 'release-inputs/candidate.yml')['Build frozen member']
        self.assertEqual(bridge['trigger']['branch'], 'main')
        self.assertFalse(G['accept_graph'](env, self.api)['promotion_authorized'])

    def test_issuance_fails_closed(self):
        for row, change in ((self.branch, dict(protected=False)), (self.branch, dict(commit=dict(id='a' * 40))),
                            (self.project, dict(ci_pipeline_variables_minimum_override_role='developer')),
                            (self.replies['/merge_requests/42'], dict(state='opened')),
                            (self.rules[0], dict(name='nest-release/*')),
                            (self.rules[0], dict(create_access_levels=[dict(access_level=30)])),
                            (self.rules[0], dict(create_access_levels=[dict(access_level=40, user_id=4)])),
                            (self.api.pipelines[400], dict(tag=True))):
            with self.subTest(change=change), patch.dict(row, change), self.assertRaises(ValueError):
                self.issue()
        for items, extra in ((self.rules, dict(name='*')), (self.existing, self.tag), (self.twin, self.branch)):
            items.append(extra)
            with self.assertRaises(ValueError):
                self.issue()
            items.pop()
        self.api.submit.assert_not_called()

    def test_spoofed_or_unselected_compiler_cannot_publish(self):
        for row, change in ((self.env, dict(RELEASE_GRAPH_SNAPSHOT='')), (self.env, dict(RELEASE_GRAPH='verify-inputs')),
                            (self.env, dict(CI_COMMIT_TAG='', CI_COMMIT_BRANCH='main', RELEASE_GRAPH_SNAPSHOT='')),
                            (self.job, dict(id=602)), (self.job['pipeline'], dict(project_id=4)),
                            (self.api.pipelines[600], dict(tag=False)), (self.api.pipelines[600], dict(ref='main')),
                            (self.api.pipelines[600], dict(source='push')), (self.api.pipelines[600], dict(sha='a' * 40)),
                            (self.tag, dict(protected=False)), (self.tag, dict(message='annotated')),
                            (self.tag, dict(target='f' * 40)), (self.api.pipelines[900], dict(ref=self.ref, tag=True))):
            with self.subTest(change=change), patch.dict(row, change), self.assertRaises(ValueError):
                G['compile_graph'](self.api.graph, self.env, self.api)
        self.assertFalse((self.fixture.f.checkout / 'release-graph').exists())

    def test_mixed_child_or_route_ref_cannot_freeze(self):
        for row in (self.api.pipelines[650], self.api.pipelines[850], self.api.pipelines[600],
                    self.api.bridges[600][0]['downstream_pipeline'], self.api.bridges[850][0]['pipeline']):
            with patch.dict(row, ref='main', tag=False), self.assertRaises(ValueError):
                G['freeze_node'](self.fixture.node_env, self.api)
        self.assertFalse((self.fixture.f.checkout / 'release-inputs').exists())

    def test_main_cannot_be_disguised_as_a_tag_or_vice_versa(self):
        main = dict(self.fixture.env, CI_COMMIT_REF_NAME='main')
        with self.assertRaises(ValueError):
            G['authenticate'](self.api, main, self.sha)
        self.api.pipelines[600].update(ref='main', tag=False)
        self.job.update(tag=False, ref='main', pipeline=self.api.pipelines[600])
        self.assertEqual(G['authenticate'](self.api, main, self.sha), 'main')
        with self.assertRaises(ValueError):
            G['authenticate'](self.api, self.env, self.sha)

    def test_tag_job_without_bearer_never_falls_back_to_glab(self):
        with patch.dict('os.environ', {}, clear=True), patch('subprocess.run') as command:
            with self.assertRaises(ValueError):
                G['GitLab']().get('job')
            command.assert_not_called()

    def test_wrong_release_and_submission_readback(self):
        sealed = self.issue(True)
        with self.assertRaises(ValueError):
            S['submit'](self.api, self.api.graph, dict(sealed, release='wrong'))
        self.api.submit.assert_not_called()
        with patch.dict(self.api.pipelines[600], tag=False), self.assertRaises(ValueError):
            S['submit'](self.api, self.api.graph, sealed)
        self.api.submit.assert_called_once()


if __name__ == '__main__':
    unittest.main()
