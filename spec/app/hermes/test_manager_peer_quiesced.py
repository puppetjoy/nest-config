"""Regression checks for the systemd manager handoff gate."""
import runpy
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch


GUARD = Path(__file__).resolve().parents[3] / 'files/app/hermes/hermes-manager-peer-quiesced.py'
MODULE = runpy.run_path(str(GUARD))
QUIESCED = MODULE['quiesced']
UNIT = 'hermes-gateway@fixture.service'
BASE = dict(Id=UNIT, LoadState='loaded', ActiveState='inactive', SubState='dead',
            UnitFileState='disabled', Job='', MainPID='0', ControlPID='0', RefuseManualStart='no')


class ManagerPeerTest(unittest.TestCase):
    def observed(self, *, require_mask: bool = False, **overrides: str):
        result = '\n'.join(f'{k}={v}' for k, v in (BASE | overrides).items())
        return QUIESCED(result, UNIT, require_mask=require_mask)

    def test_disabled_is_not_enough_for_rollback(self):
        self.assertFalse(self.observed())

    def test_staged_peer_refuses_manual_start(self):
        for state in ('disabled', 'static'):
            with self.subTest(state=state):
                self.assertTrue(self.observed(UnitFileState=state, RefuseManualStart='yes'))

    def test_forward_requires_persistent_mask(self):
        self.assertTrue(self.observed(require_mask=True, LoadState='masked', UnitFileState='masked'))
        self.assertFalse(self.observed(require_mask=True, LoadState='masked', UnitFileState='masked-runtime'))
        self.assertFalse(self.observed(require_mask=True, RefuseManualStart='yes'))

    def test_absent_and_busy_peers(self):
        self.assertTrue(self.observed(LoadState='not-found', UnitFileState=''))
        for field, value in [('Job', '7'), ('MainPID', '12'), ('ControlPID', '21'), ('ActiveState', 'active')]:
            with self.subTest(field=field):
                self.assertFalse(self.observed(RefuseManualStart='yes', **{field: value}))

    def test_poller_peers_use_same_persistent_mask_gate(self):
        for variant in ('', '-dev'):
            for kind in ('service', 'timer'):
                unit = f'hermes-agent-request-gitlab-mr-notes{variant}.{kind}'
                for state, expected in (('masked', 0), ('masked-runtime', 1)):
                    with self.subTest(unit=unit, state=state):
                        fields = BASE | {'Id': unit, 'LoadState': 'masked', 'UnitFileState': state}
                        output = '\n'.join(f'{k}={v}' for k, v in fields.items())
                        with patch('os.geteuid', return_value=1000), patch('pwd.getpwnam') as pw, patch('subprocess.run') as run:
                            pw.return_value.pw_uid = 1000
                            run.return_value = CompletedProcess([], 0, output, '')
                            self.assertEqual(MODULE['main'](['masked-user', 'joy', unit]), expected)
                            self.assertEqual(run.call_args.args[0][:4], ['/usr/bin/systemctl', '--user', 'show', unit])

    def test_unrelated_timer_is_never_queried(self):
        with patch('subprocess.run') as run:
            self.assertEqual(MODULE['main'](['system', 'joy', 'hermes-other.timer']), 1)
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
