"""Regression checks for the systemd manager handoff gate."""
import runpy
import unittest
from pathlib import Path


GUARD = Path(__file__).resolve().parents[3] / 'files/app/hermes/hermes-manager-peer-quiesced.py'
QUIESCED = runpy.run_path(str(GUARD))['quiesced']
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


if __name__ == '__main__':
    unittest.main()
