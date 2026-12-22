"""Exercise admission and crash reconciliation without model or user data."""
import fcntl
import importlib.util
import multiprocessing
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('bge', Path(__file__).resolve().parents[2] / 'files/host/kestrel/bge.py')
bge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bge)


def interrupted(path, gate, ready):
    bge.GATE = gate
    with patch.object(bge, 'count', int):
        jobs, _ = bge.Scheduler(path).submit(['129'], time.time())
        ready.set()
        jobs[0].result()


class Admission(unittest.TestCase):
    def test_recovery(self):
        with tempfile.TemporaryDirectory() as root, patch.object(bge, 'count', int), patch.object(
                bge, 'embed', side_effect=lambda lane, text, n: lane.encode()) as infer:
            path = Path(root) / 'jobs'
            gate = Path(root) / 'gate'
            bge.GATE = str(gate)
            with gate.open('w') as speech:
                fcntl.flock(speech, fcntl.LOCK_SH)
                ctx = multiprocessing.get_context('spawn')
                ready = ctx.Event()
                proc = ctx.Process(target=interrupted, args=(path, str(gate), ready))
                proc.start()
                try:
                    self.assertTrue(ready.wait(5))
                finally:
                    proc.kill()
                    proc.join()
                service = bge.Scheduler(path)
                jobs, total = service.submit(['129', '128', '129'], time.time())
                self.assertEqual(total, 386)
                self.assertEqual(jobs[1].result(timeout=1), b'short')
                time.sleep(.3)
                self.assertFalse(jobs[0].done())
                self.assertIs(jobs[0], jobs[2])
            self.assertEqual([job.result(timeout=1) for job in jobs], [b'long', b'short', b'long'])
            start = time.time()
            new, _ = service.submit(['8192'], start)
            self.assertEqual(new[0].result(timeout=1), b'long')
            self.assertGreaterEqual(time.time()-start, .25)
            replay, _ = service.submit(['129'], time.time())
            self.assertEqual(replay[0].result(timeout=1), b'long')
            self.assertEqual(infer.call_count, 3)
            self.assertEqual(service.db.execute('SELECT COUNT(text) FROM jobs').fetchone(), (0,))
            with patch.object(bge.time, 'time', return_value=start+70), service.db:
                service.prune()
                self.assertEqual(service.db.execute('SELECT COUNT(*) FROM jobs').fetchone(), (0,))
            service.db.close()


if __name__ == '__main__':
    unittest.main()
