import datetime as dt
import fcntl
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
import zlib
from unittest.mock import patch

FILES = Path(__file__).resolve().parents[2] / 'files'
expire = runpy.run_path(str(FILES / 'joyride-expiry.py'))['expire']
overdue = runpy.run_path(str(FILES / 'backup-health.py'))['expiry_overdue']
NOW = dt.datetime(2026, 12, 15, tzinfo=dt.timezone.utc)


@patch('time.time', return_value=NOW.timestamp())
class Expiry(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lock = self.root / '.backup.lock'
        self.lock.touch()
        self.holds = self.root / 'holds.json'
        self.holds.write_text('[]')
        self.objects = self.root / 'objects-v2'
        self.objects.mkdir()
        self.shared = self.put(b'shared')
        self.worker = [{'metadata': {'namespace': 'monitoring', 'name': 'joyride-expiry'},
                        'spec': {}, 'status': {'lastSuccessfulTime': NOW.isoformat()}}]
        self.add(0)
        self.add(1)

    def put(self, data):
        digest = hashlib.sha256(data).hexdigest()
        (self.objects / digest).write_bytes(data)
        return {'sha256': digest, 'size': len(data)}

    def add(self, days, cold=False, legacy=False):
        stem = (NOW - dt.timedelta(days=days)).strftime('%Y%m%dT%H%M%SZ-') + 'a' * 32
        archive = stem + ('.tar' if legacy else '.manifest.json')
        unique = self.put(stem.encode())
        record = dict(environment='test', complete=True, archive=archive, schema=1 if legacy else 2)
        if legacy:
            data = stem.encode() + b'shared' * 2
            record['files_sha256'] = self.shared['sha256']
            packed = json.dumps([unique, self.shared, self.shared]).encode()
        else:
            data = json.dumps(dict(schema=2, environment='test', database=unique,
                                   entries={'file': dict(type='file', **self.shared)})).encode()
            packed = zlib.compress(data)
        record.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        (self.root / (stem + '.complete.json')).write_text(json.dumps(record))
        (self.root / (archive + '.cold' if cold else archive)).write_bytes(packed if cold else data)
        return archive, self.objects / unique['sha256']

    def test_week_and_shared_references(self, _):
        boundary, live = self.add(7)
        hold, held = self.add(9, cold=True, legacy=True)
        self.holds.write_text(json.dumps([hold]))
        orphan = self.objects / self.put(b'evidence')['sha256']
        other = self.root / 'unmatched\n.tar'
        other.touch()
        removed = [self.add(8), self.add(10, cold=True), self.add(11, cold=True, legacy=True), self.add(12, legacy=True)]
        self.assertTrue(overdue(self.root, self.worker, NOW.timestamp()))
        self.assertEqual(expire(self.root, 'test'), (4, 3))
        self.assertEqual(expire(self.root, 'test', True), (4, 3))
        for archive, obj in removed:
            self.assertFalse((self.root / archive).exists() or (self.root / (archive + '.cold')).exists())
            if not archive.endswith('.tar') or archive == removed[2][0]:
                self.assertFalse(obj.exists())
        for path in (self.root / boundary, live, held, self.root / (hold + '.cold'), orphan, other, self.objects / self.shared['sha256']):
            self.assertTrue(path.is_file())
        self.assertFalse(overdue(self.root, self.worker, NOW.timestamp()))
        self.assertTrue(overdue(self.root, [], NOW.timestamp()))
        self.assertTrue(overdue(self.root, self.worker, NOW.timestamp() + 18000))
        self.assertEqual(expire(self.root, 'test', True), (0, 0))

    def test_fail_closed(self, _):
        archive, obj = self.add(8)
        with self.lock.open('r+b') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                expire(self.root, 'test', True)
        for name in ('unknown.manifest.json', 'unknown.tar.cold', 'interrupted.expiring'):
            path = self.root / name
            path.touch()
            with self.assertRaises(ValueError):
                expire(self.root, 'test', True)
            path.unlink()
        with self.assertRaises(ValueError):
            expire(self.root, 'production', True)
        self.holds.write_text('["unknown"]')
        with self.assertRaises(ValueError):
            expire(self.root, 'test', True)
        self.holds.write_text('[]')
        obj.unlink()
        obj.symlink_to(self.holds)
        with self.assertRaises(ValueError):
            expire(self.root, 'test', True)
        self.assertTrue((self.root / archive).exists())


if __name__ == '__main__':
    unittest.main()
