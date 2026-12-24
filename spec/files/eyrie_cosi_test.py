"""Exercise the installed supervisor entry point without Podman or Kubernetes."""
import fcntl
from pathlib import Path
import re
import signal
import subprocess
import tempfile
import types
import unittest
from unittest.mock import Mock

SOURCE = Path(__file__).resolve().parents[2] / 'files/scripts/eyrie-cosi.py'
ROLES = ('driver', 'controller', 'sidecar')
PREFIX = 'eyrie-cosi-production-'


class Supervisor(unittest.TestCase):
    def setUp(self):
        c = self.c = types.SimpleNamespace(__name__='cosi')
        c.__file__ = 'eyrie-cosi-production.py'
        exec(compile(SOURCE.read_bytes(), str(SOURCE), 'exec'), vars(c))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c.RUN = Path(tmp.name)
        c.os = Mock()
        c.signal = Mock(SIGTERM=signal.SIGTERM)
        c.refresh = Mock()
        c.storage = Mock(return_value=('storage', 42))
        c.sp = Mock()
        c.sp.check_output.side_effect = self.inventory
        c.sp.Popen.side_effect = self.launch
        self.states = {}
        self.children = {}
        c.STOP.wait = Mock(side_effect=[False, True])


    def inventory(self, args, **kwargs):
        self.assertEqual(args[:3], ['podman', 'ps', '--all'])
        pattern = args[args.index('--filter') + 1].removeprefix('name=')
        self.assertEqual(args[-2:], ['--format', '{{.State}}'])
        return ''.join(state + '\n' for name, state in self.states.items() if re.search(pattern, name))

    def launch(self, args, **kwargs):
        name, = [a.split('=', 1)[1] for a in args if a.startswith('--name=')]
        self.assertNotIn('--replace', args)
        proc = Mock(returncode=125 if name in self.states else None)
        proc.poll.return_value = proc.returncode
        self.children[name] = proc
        return proc

    def test_residues_and_repeat_on_same_storage(self):
        self.states = {PREFIX + role: 'exited' for role in ROLES}
        self.states['eyrie-cosi-test-controller'] = 'running'
        for _ in range(2):
            self.c.STOP.wait.side_effect = [False, True]
            self.c.main()
            self.assertEqual(len(self.children), 3)
            self.assertEqual(len({name.rsplit('-', 1)[1] for name in self.children}), 1)
            for name in self.children:
                self.assertNotIn(name, self.states)
                self.states[name] = 'stopped'
            self.children.clear()
        self.c.sp.run.assert_not_called()

    def test_live_or_uncertain_role_blocks_before_refresh(self):
        for role in ROLES:
            for suffix, state in [('', 'running'), ('-abc', 'paused'), ('-def', 'created'), ('', 'unknown')]:
                with self.subTest(role=role, state=state):
                    self.states = {PREFIX + role + suffix: state}
                    self.c.STOP.wait.side_effect = [True]
                    with self.assertRaisesRegex(RuntimeError, 'COSI'):
                        self.c.main()
                    self.c.refresh.assert_not_called()
                    self.c.sp.Popen.assert_not_called()
                    self.c.sp.run.assert_not_called()

    def test_concurrent_supervisor(self):
        with (self.c.RUN / 'eyrie-cosi-production.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.c.main()
            self.c.refresh.assert_not_called()

    def test_generation_change_during_start(self):
        self.c.storage.side_effect = [('a', 42), ('a', 42), ('b', 42)]
        self.c.main()
        child, = self.children.values()
        child.terminate.assert_called_once_with()
        child.wait.assert_called_once_with(timeout=12)

    def test_generation_pid_change_after_start(self):
        self.c.storage.side_effect = [('a', 42)] * 4 + [('a', 43)]
        self.c.main()
        self.assertEqual(self.c.STOP.wait.call_count, 1)
        self.assertEqual(len(self.children), 3)
        for child in self.children.values():
            child.terminate.assert_called_once_with()
            child.wait.assert_called_once_with(timeout=12)

    def test_inventory_failure_prevents_start(self):
        self.c.sp.check_output.side_effect = subprocess.TimeoutExpired('podman', 10)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.c.main()
        self.c.refresh.assert_not_called()
        self.c.sp.Popen.assert_not_called()

    def test_slow_child_stop_uses_only_private_cidfile(self):
        c = self.c
        c.sp.TimeoutExpired = subprocess.TimeoutExpired

        def slow_driver(args, **kwargs):
            child = self.launch(args, **kwargs)
            if '--entrypoint=/opt/eyrie-s3/bin/driver' in args:
                child.wait.side_effect = subprocess.TimeoutExpired('podman', 12)
            return child

        c.sp.Popen.side_effect = slow_driver
        c.main()
        root, = c.refresh.call_args.args
        c.sp.run.assert_called_once_with(['podman', 'stop', '-t', '3', '--cidfile', str(root / 'driver.cid')], timeout=10)

    def test_sigterm_and_isolation(self):
        c = self.c

        def stop(timeout):
            sig, handler = c.signal.signal.call_args.args
            self.assertEqual(sig, signal.SIGTERM)
            handler(sig, None)
            return c.STOP.is_set()

        c.STOP.wait.side_effect = stop
        c.main()
        root, = c.refresh.call_args.args
        self.assertFalse(root.exists())
        self.assertEqual(len(self.children), 3)
        for role, call, child in zip(ROLES, c.sp.Popen.call_args_list, self.children.values()):
            args, = call.args
            self.assertIn(f'--cidfile={root}/{role}.cid', args)
            if role == 'driver':
                self.assertIn('--network=ns:/proc/42/ns/net', args)
                self.assertNotIn('/auth', ' '.join(args))
            else:
                self.assertIn(f'{root}/{role}:/auth:ro', args)
                self.assertIn('POD_NAMESPACE=roost-s3-production', args)
            child.terminate.assert_called_once_with()
            child.wait.assert_called_once_with(timeout=12)
        c.sp.run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
