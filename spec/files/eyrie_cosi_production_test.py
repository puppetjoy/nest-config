"""Disconnected Linux supervisor checks: real child lifetime, no Podman or cluster."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any
import unittest
from unittest.mock import Mock, patch


class Supervision(unittest.TestCase):
    def setUp(self):
        script = Path(__file__).resolve().parents[2] / 'files/scripts/eyrie-cosi-production.py'
        spec = importlib.util.spec_from_file_location('cosi', script)
        assert spec and spec.loader
        c: Any = importlib.util.module_from_spec(spec)
        self.network = ""
        self.c = c
        spec.loader.exec_module(c)
        self.child = subprocess.Popen(['sleep', '60'])
        self.addCleanup(self.child.wait)
        self.addCleanup(self.child.kill)
        self.info = {'Image': c.IMAGE, 'Id': 'a' * 64, 'HostConfig': {'NetworkMode': 'none'},
                     'State': {'Pid': self.child.pid, 'Running': True, 'StartedAt': 'first'}}
        c.RUN = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(c.os, 'chown'))
        self.cgroup = self.enterContext(patch.object(Path, 'read_text', autospec=True))
        self.cgroup.return_value = f"0::/machine.slice/libpod-{self.info['Id']}.scope\n"
        c.refresh = Mock()
        c.time = Mock()
        c.time.monotonic.side_effect = [0, 1800, 1800, 1810]
        c.sp = Mock(TimeoutExpired=subprocess.TimeoutExpired)
        c.sp.check_output.side_effect = self.inspect
        self.roles = [Mock() for _ in range(3)]
        for role in self.roles:
            role.poll.return_value = None
        c.sp.Popen.side_effect = self.roles
        c.STOP.wait = Mock(side_effect=[False, False, True])

    def inspect(self, args, timeout):
        self.assertEqual(args, ['podman', 'container', 'inspect', 'eyrie-s3-production'])
        self.assertEqual(timeout, 10)
        if self.c.STOP.wait.called:
            raise subprocess.TimeoutExpired(args, timeout)
        return json.dumps([self.info])

    def assert_cleanup(self):
        for role in self.roles:
            role.terminate.assert_called_once_with()
            role.wait.assert_called_once_with(timeout=12)
        self.c.sp.run.assert_not_called()
        self.assertFalse(list(self.c.RUN.iterdir()))

    def test_metadata_blocked_through_renewal_and_stop(self):
        self.c.supervise()
        self.assertEqual(self.c.sp.check_output.call_count, 4)
        self.assertEqual(self.c.refresh.call_count, 2)
        self.assertEqual(self.c.STOP.wait.call_count, 3)
        self.assert_cleanup()

    def test_exit_with_reused_pid_and_matching_namespace(self):
        def replace(timeout):
            self.child.kill()
            self.child.wait(timeout=2)
            # Model PID reuse by redirecting the proc lookup to a live peer
            # in the same namespace. Only the real pidfd can detect this.
            samefile = os.path.samefile
            self.enterContext(patch.object(os.path, 'samefile',
                                           lambda path, fd: samefile('/proc/self/ns/net', fd)))
            return False

        self.c.STOP.wait.side_effect = replace
        with self.assertRaisesRegex(RuntimeError, 'S3 process exited'):
            self.c.supervise()
        self.c.refresh.assert_called_once()
        self.assert_cleanup()

    def test_namespace_replacement(self):
        with patch.object(os.path, 'samefile', side_effect=[True] * 6 + [False]):
            with self.assertRaisesRegex(RuntimeError, 'namespace changed'):
                self.c.supervise()
        self.assert_cleanup()

    def test_missing_proc_evidence(self):
        with patch.object(os.path, 'samefile', side_effect=[True] * 6 + [PermissionError()]):
            with self.assertRaises(PermissionError):
                self.c.supervise()
        self.assert_cleanup()

    def test_pidfd_unavailable(self):
        with patch.object(os, 'pidfd_open', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                self.c.supervise()
        self.c.sp.Popen.assert_not_called()

    def test_restart_during_admission(self):
        first = json.dumps([self.info])
        self.info['State']['StartedAt'] = 'second'
        self.c.sp.check_output.side_effect = [first, json.dumps([self.info])]
        self.c.supervise()
        self.c.sp.Popen.assert_not_called()

    def test_stale_inspect_already_reused_pid(self):
        # Both inspect calls agree but this live PID belongs to a different container.
        self.cgroup.return_value = '0::/machine.slice/libpod-' + 'b' * 64 + '.scope\n'
        with self.assertRaisesRegex(RuntimeError, 'S3 cgroup'):
            self.c.supervise()
        self.c.sp.Popen.assert_not_called()

    def test_exit_during_last_launch(self):
        def launch(*args, **kwargs):
            if self.c.sp.Popen.call_count == 3:
                self.child.kill()
                self.child.wait(timeout=2)
            return self.roles[self.c.sp.Popen.call_count - 1]

        self.c.sp.Popen.side_effect = launch
        with self.assertRaises(FileNotFoundError):
            self.c.supervise()
        self.c.STOP.wait.assert_not_called()
        self.assert_cleanup()

    def test_pinned_driver_path_and_stop_fallback(self):
        def stop(timeout):
            args = self.c.sp.Popen.call_args_list[0].args[0]
            network, = [arg.removeprefix('--network=ns:') for arg in args if arg.startswith('--network=ns:')]
            self.assertTrue(network.startswith(f'/proc/{os.getpid()}/fd/'))
            self.assertTrue(os.path.samefile(network, f'/proc/{self.child.pid}/ns/net'))
            self.network = network
            self.c.STOP.set()
            return True

        self.c.STOP.wait.side_effect = stop
        self.roles[0].wait.side_effect = subprocess.TimeoutExpired('driver', 12)
        self.c.supervise()
        self.assertFalse(os.path.exists(self.network))
        root = self.c.refresh.call_args.args[0]
        self.c.sp.run.assert_called_once_with(['podman', 'stop', '-t', '3', '--cidfile',
                                               str(root / 'driver.cid')], timeout=10)

    def test_role_loss(self):
        self.roles[1].poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, 'controller exited'):
            self.c.supervise()
        for role in self.roles:
            role.wait.assert_called_once_with(timeout=12)
        self.roles[0].terminate.assert_called_once()
        self.roles[2].terminate.assert_called_once()

    def test_stop_during_inspect(self):
        def stop(args, timeout):
            if self.c.sp.check_output.call_count == 2:
                self.c.STOP.set()
            return self.inspect(args, timeout)

        self.c.sp.check_output.side_effect = stop
        self.c.supervise()
        self.c.sp.Popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
