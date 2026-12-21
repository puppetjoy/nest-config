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
        self.assertIsNone(row['day'])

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
            if n < 720:
                self.assertIsNone(local['day'])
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


if __name__ == '__main__':
    unittest.main()
