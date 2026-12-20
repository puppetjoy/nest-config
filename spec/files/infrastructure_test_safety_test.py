#!/usr/bin/env python3
"""Isolated safety checks: no Kubernetes or network calls escape these fixtures."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('infrastructure_test', Path(__file__).resolve().parents[2] / 'scripts/infrastructure_test.py')
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


class InfrastructureTestSafety(unittest.TestCase):
    def test_only_live_status_is_available(self):
        with patch.object(m.subprocess, 'run') as run:
            for action in ('inspect-storage', 'start', 'stop', 'guard'):
                with patch('sys.argv', ['script', action]), self.assertRaises(SystemExit) as error:
                    m.main()
                self.assertEqual(error.exception.code, 2)
            run.assert_not_called()
            run.return_value.stdout = '{"items": []}'
            with patch('sys.argv', ['script', 'status']):
                m.main()
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][:4], ['kubectl', '-n', 'test', 'get'])


if __name__ == '__main__':
    unittest.main()
