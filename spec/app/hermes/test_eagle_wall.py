"""Run with python3 -B spec/app/hermes/test_eagle_wall.py."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'files/app/hermes'))
wall = __import__('eagle_wall')


class Tokens(unittest.TestCase):
    def test_expiry_restart_and_idle(self):
        points, totals = wall.daily([], 0, None)
        self.assertIsNone(totals)
        for tick in range(120, wall.DAY + 1, 120):
            points, totals = wall.daily(points, tick, [120, 1, 2])
        self.assertEqual(totals, [86400, 720, 1440])
        points = json.loads(json.dumps(points))
        self.assertEqual(wall.daily(points, wall.DAY, [120, 1, 2])[1], totals)
        points, totals = wall.daily(points, wall.DAY + 120, [120, 0, 0])
        self.assertEqual(totals, [86400, 719, 1438])
        self.assertEqual(wall.daily(points, wall.DAY + 360, [240, 80, 90])[1], [86160, 717, 1434])
        self.assertEqual(wall.daily(points, 2 * wall.DAY + 120, None), ([], None))

    def test_agent_pairs_not_overlapping_windows(self):
        row = {'samples': []}
        agents: dict = {'rows': {'star': row}}
        ledger = {}
        for tick in range(0, 1201, 120):
            agents['time'] = tick
            row['samples'] = wall.token_samples(row['samples'], tick, [tick, 0])
            ledger = wall.account(dict(time=tick, agents=agents, inference={}), ledger)
        self.assertEqual(row['day'], [1200, 1200, 0])
        self.assertEqual(len(wall.token_samples(row['samples'], 1320, [1, 1])), 1)
        self.assertEqual(len(wall.token_samples(row['samples'], 1440, [1500, 1])), 1)
        agents['stale'] = True
        updated = wall.account(dict(time=1320, agents=agents, inference={}), ledger)
        self.assertEqual(updated['star'][:-1], ledger['star'])
        self.assertTrue(row['dayGap'])
        self.assertEqual(row['day'], [1200, 1200, 0])

    def test_break_alone_is_not_measured_inactivity(self):
        local: dict = {'time': 240}
        ledger = wall.account(dict(time=240, agents={}, inference=local), {'local': [[120, 0, 0, 0]]})
        self.assertTrue(local['dayGap'])
        self.assertIsNone(local['day'])
        local.update(time=360, activity=[120, 0, 0])
        wall.account(dict(time=360, agents={}, inference=local), ledger)
        self.assertTrue(local['dayGap'])
        self.assertEqual(local['day'], [120, 0, 0])

    def test_jitter_upgrade_and_gap_expiry(self):
        samples = [[n, n, 0] for n in range(0, 961, 120)]
        self.assertEqual(wall.token_samples(samples, 1079, [980, 3]), [[960, 960, 0], [1079, 980, 3]])
        ledger = {}
        local = {}

        def tick(now, activity):
            local.update(time=now, activity=activity)
            ledger.update(wall.account(dict(time=now, agents={}, inference=local), ledger))

        tick(121, [121, 2, 3])
        self.assertEqual(local['day'], [121, 2, 3])
        self.assertFalse(local['dayGap'])
        tick(361, None)
        for n in range(1, 721):
            tick(361 + n * 120, [120, 1, 2])
            self.assertEqual(local['dayGap'], n < 720)
            before_break = 121 > 361 + n * 120 - wall.DAY
            self.assertEqual(local['day'][1:], [n + 2, 2 * n + 3] if before_break else [n, 2 * n])
        self.assertEqual(local['day'], [86400, 720, 1440])

    @patch.object(wall.digest, 'fetch_bytes')
    def test_local_continuity(self, fetch):
        fields = ('prompt_tokens_total tokens_predicted_total prompt_seconds_total tokens_predicted_seconds_total '
                  'requests_processing requests_deferred prompt_tokens_seconds predicted_tokens_seconds').split()
        metrics = ''.join(f'llamacpp:{name} 10\n' for name in fields).encode()
        old = dict(time=0, totals=[5, 7], seconds=[1, 2], model='A')

        def activity(**changes):
            fetch.side_effect = [metrics, b'{"data":[{"id":"A"}]}']
            return wall.inference({'inference': dict(old, **changes)}, 120)['activity']

        self.assertEqual(activity(), [120, 5, 3])
        self.assertIsNone(activity(time=-120))
        self.assertIsNone(activity(model='B'))
        self.assertIsNone(activity(seconds=[11, 2]))
        self.assertIsNone(activity(totals=[5, 20]))
        self.assertIsNone(activity(stale=True))


class ProjectHealth(unittest.TestCase):
    def run_ci(self, number, state, name='verify', source='push', sha='head') -> dict:
        date = f'2026-01-01T00:00:0{number}Z'
        job = dict(name=name, status=state, allowFailure=False, retried=False, finishedAt=date)
        return dict(id=str(number), status=state, sha=sha, source=source, createdAt=date,
                    jobs=dict(nodes=[job], pageInfo=dict(hasNextPage=False)))

    def check(self, *runs, path='nest/example', old=None, schedules=(), age=0):
        obj = dict(repository=dict(commit=dict(sha='head')), push=dict(nodes=[]), runs=dict(nodes=runs),
                   pipelineSchedules=dict(nodes=schedules, pageInfo=dict(hasNextPage=False)))
        return wall.classify(path, 'main', obj, old or {}, wall.stamp('2026-01-01T00:01:00Z') + age)

    def test_head_and_policy(self):
        self.assertEqual(self.check(self.run_ci(1, 'SUCCESS'))['health'], 'Healthy')
        for run in (self.run_ci(1, 'SUCCESS', sha='old'), self.run_ci(1, 'SUCCESS', source='merge_request_event'),
                    self.run_ci(1, 'CANCELED'), self.run_ci(1, 'SKIPPED')):
            self.assertEqual(self.check(run)['health'], 'Degraded')
        skip = self.run_ci(1, 'SKIPPED')
        skip['jobs']['nodes'] = []
        self.assertEqual(self.check(skip, path='nest/gentoo/portage')['health'], 'Unmonitored')
        self.assertEqual(self.check(path='nest/tap')['health'], 'Unmonitored')
        self.assertEqual(self.check(self.run_ci(1, 'RUNNING'))['health'], 'Building')

    def test_retry_and_recovery(self):
        failed = self.run_ci(1, 'FAILED')
        retry = self.run_ci(2, 'RUNNING')
        old = self.check(failed)
        self.assertEqual(self.check(retry, old=old)['health'], 'Failing')
        self.assertEqual(self.check(failed, self.run_ci(2, 'FAILED'))['since'], old['since'])
        self.assertEqual(self.check(failed, self.run_ci(2, 'SUCCESS'))['health'], 'Healthy')
        retry['jobs']['nodes'].append(dict(failed['jobs']['nodes'][0], retried=True))
        self.assertTrue(self.check(retry)['retry'])
        retry['status'] = retry['jobs']['nodes'][0]['status'] = 'SUCCESS'
        self.assertEqual(self.check(retry)['health'], 'Healthy')
        self.assertEqual(self.check(failed, self.run_ci(2, 'SUCCESS', 'other', 'api'))['reason'], 'verify')

    def test_schedule_is_independent(self):
        push = self.run_ci(1, 'SUCCESS')
        daily = self.run_ci(2, 'FAILED', 'contract', 'schedule')
        schedule = dict(active=True, ref='main', cron='17 6 * * *', lastPipeline=dict(id='2'),
                        nextRunAt='2026-01-02T00:00:00Z')
        self.assertEqual(self.check(push, daily, schedules=[schedule])['reason'], 'contract')
        daily['status'] = daily['jobs']['nodes'][0]['status'] = 'SUCCESS'
        self.assertEqual(self.check(push, daily, schedules=[schedule], age=2 * wall.DAY)['health'], 'Degraded')
        self.assertEqual(self.check(push, schedules=[schedule])['health'], 'Degraded')
        self.assertEqual(self.check(push, daily, schedules=[schedule])['health'], 'Healthy')

    def test_partial_and_optional(self):
        run = self.run_ci(1, 'SUCCESS')
        run['jobs']['nodes'].append(dict(run['jobs']['nodes'][0], name='optional', status='FAILED', allowFailure=True))
        self.assertEqual(self.check(run)['health'], 'Healthy')
        run['jobs']['pageInfo']['hasNextPage'] = True
        self.assertEqual(self.check(run)['health'], 'Degraded')
        run['jobs']['pageInfo']['hasNextPage'] = False
        run['jobs']['nodes'] = []
        self.assertEqual(self.check(run)['health'], 'Degraded')

    def test_partial_roster_preserves_public_names_only(self):
        p = dict(id=1, path_with_namespace='nest/example', name='Example', public_jobs=True,
                 builds_access_level='enabled', visibility='public', default_branch='main')
        with patch.object(wall, 'git', return_value=[p, dict(p, visibility='private'), dict(p, public_jobs=False)]), \
             patch.object(wall, 'pipelines', return_value=None), patch.object(wall, 'project_health', return_value=None):
            result = wall.builds()
        self.assertTrue(result['partial'])
        self.assertEqual([(r['name'], r['health']) for r in result['rows']], [('Example', 'Degraded')])


if __name__ == '__main__':
    unittest.main()
