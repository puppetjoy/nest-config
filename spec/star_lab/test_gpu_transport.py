"""Offline boundaries; run with python3 -I spec/star_lab/test_gpu_transport.py."""
import io
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

GPU = Path(__file__).resolve().parents[2] / 'files/star_lab/gpu'
api = runpy.run_path(str(GPU / 'star-gpu'))
job = 'cuda-' + 'a' * 32


class Transport(unittest.TestCase):
    def test_no_ambient_identity_or_host_enrollment(self):
        args = api['remote']('status ' + job)
        self.assertEqual(args[:3], ['/usr/bin/ssh', '-F', '/dev/null'])
        self.assertEqual(args[-4:], ['-i', '/etc/star-gpu/key', 'joy@falcon.nest', 'status ' + job])
        for option in ('IdentitiesOnly=yes', 'IdentityAgent=none', 'ControlPath=none',
                       'StrictHostKeyChecking=yes', 'UserKnownHostsFile=/dev/null',
                       'GlobalKnownHostsFile=/etc/ssh/ssh_known_hosts', 'ClearAllForwardings=yes'):
            self.assertIn('-o' + option, args)

    def test_fixed_unit_and_executable(self):
        args = api['dispatch'](f'run {job} 10 sm_89')
        self.assertEqual(args[-7:], ['/usr/bin/python3', '-I', str(GPU / 'star-gpu'),
                                    '--compute', 'cuda', '10', 'sm_89'])
        for prop in ('MemoryMax=512M', 'MemorySwapMax=0', 'RuntimeMaxSec=45', 'TasksMax=64'):
            self.assertIn('--property=' + prop, args)
        self.assertIn('--unit=star-lab-' + job, args)
        for action, verb in [('cancel', 'stop'), ('status', 'show'), ('inactive', 'is-active')]:
            cmd = api['dispatch'](action + ' ' + job)
            self.assertEqual(cmd[:3], ['/usr/bin/systemctl', '--user', verb])
            self.assertEqual(cmd[-1], 'star-lab-' + job + '.service')

    def test_no_generic_commands(self):
        for request in ['', 'sh', 'sftp', 'cancel other.service', 'status hip-' + '0'*32,
                        f'run {job} 11 sm_89', f'run {job} 0 auto', f'run {job} 1 sm_89 --help',
                        f'cancel {job}\n', f'status {job};id', f'status {job}/../x']:
            with self.subTest(request=request), self.assertRaises(SystemExit):
                api['dispatch'](request)

    def test_data_only(self):
        for data in [b'print(1)', b'[[true,0]]', b'[[1e13,0]]', b'[[NaN,0]]', b'[["1",0]]',
                     b'[' + b'[1,2],'*65536 + b'[1,2]]', b' '*1048577]:
            with patch('sys.stdin', io.TextIOWrapper(io.BytesIO(data))), self.assertRaises((ValueError, SystemExit)):
                api['inputs']()

    def test_hip_busy_refusal(self):
        admit = runpy.run_path(str(GPU / 'kernel.py'))['admit']
        with patch.object(Path, 'glob', return_value=[Path('sensor')]), \
                patch.object(Path, 'read_text', side_effect=['MemAvailable: 20000000 kB', '70']), \
                self.assertRaisesRegex(SystemExit, 'GPU busy'):
            admit(True)


if __name__ == '__main__':
    unittest.main()
