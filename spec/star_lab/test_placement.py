"""Offline placement and replay tests. No device or network needed."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

GPU = Path(__file__).resolve().parents[2] / 'files/star_lab/gpu'
api = runpy.run_path(str(GPU / 'star-place'))
place = api['place']
payload = (b'[[1,2]]', [[1., 2.]])


class Placement(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = (self.root, 'sample', 'pairs', [], payload)
        jobs = patch.dict(api['GPU']['run'].__globals__, JOBS=self.root)
        jobs.start()
        self.addCleanup(jobs.stop)

    def test_both_low_then_falcon_single_flight(self):
        destinations = []
        launches = []

        def dispatch(cmd, **kwargs):
            host = 'cuda' if cmd[0] == '/usr/bin/ssh' else 'hip'
            destinations.append(host)
            response = {'phase': 'not_started'}
            if len(destinations) > 2:
                launches.append(host)
                response = dict(backend=host, arch='sm_89', squared_residuals=[1.])
            return subprocess.CompletedProcess(cmd, 0, json.dumps(response).encode())

        with patch('subprocess.run', side_effect=dispatch), patch('time.sleep') as sleep, \
                patch.dict(place.__globals__, available=lambda: self.fail('local compute gate')), \
                ThreadPoolExecutor(2) as pool:
            a, b = pool.map(lambda _: place(*self.args)['job'], range(2))
        self.assertEqual(a, b)
        self.assertEqual(destinations, ['cuda', 'hip', 'cuda'])
        self.assertEqual(launches, ['cuda'])
        sleep.assert_called_once_with(60)
        self.assertEqual(list(self.root.glob('*.json')), [self.root / (a + '.json')])
        with self.assertRaisesRegex(SystemExit, 'different inputs'):
            place(*self.args[:-1], (b'[[2,3]]', [[2., 3.]]))

    def test_unknown_outcome_is_not_retryable(self):
        with patch('subprocess.run', side_effect=subprocess.TimeoutExpired('ssh', 65)) as run:
            with self.assertRaises(subprocess.TimeoutExpired):
                place(*self.args)
            with self.assertRaisesRegex(SystemExit, 'reconcile'):
                place(*self.args)
            self.assertEqual(run.call_count, 1)

    def test_reject_wrong_answer(self):
        bad = b'{"backend":"cuda","arch":"sm_89","squared_residuals":[9]}'
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0, bad)), \
                self.assertRaisesRegex(SystemExit, 'verification failed'):
            place(*self.args)

    def test_class_limits_and_ambiguous_status(self):
        with patch.dict(api['GPU'], ROOT=self.root), patch('subprocess.call', return_value=75) as run, \
                patch.dict(place.__globals__, available=lambda: 12800):
            self.assertIsNone(api['attempt']('diagnostic', ['false'], None, print))
            run.assert_not_called()
            result = place(self.root, 'unit', 'test', ['false'], None)
            self.assertEqual(result['exit'], 75)
            self.assertIn('MemoryMax=512M', run.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
