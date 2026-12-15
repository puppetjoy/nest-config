import datetime
import json
from pathlib import Path
import runpy
import tempfile
import unittest


health = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'files/backup-health.py'))
NOW = health['stamp']('2026-12-15T00:00:00Z')


def ago(seconds):
    return datetime.datetime.fromtimestamp(NOW - seconds, datetime.timezone.utc).isoformat()


class BackupHealth(unittest.TestCase):
    def setUp(self):
        self.schedule = {'metadata': {'uid': 'expected'}, 'spec': {}, 'status': {'lastSuccessfulTime': ago(900)}}
        self.job = {'metadata': {'uid': 'run', 'creationTimestamp': ago(600),
                                 'ownerReferences': [{'uid': 'expected', 'controller': True}]}, 'spec': {}}
        self.history = {}

    def check(self, runs=(), publication=NOW, now=NOW, db=False, parked=False):
        return health['evaluate'](now, health['POLICY']['joyride'], self.schedule, runs, publication,
                                  db, parked, self.history)[0]

    def test_publication_and_scheduler_are_both_required(self):
        self.assertEqual(self.check(), 'healthy')
        self.assertEqual(self.check(publication=NOW - 6 * 3600), 'stale')
        self.assertEqual(self.check(publication=0), 'missing')
        self.schedule['status'].clear()
        self.assertEqual(self.check(), 'missing')

    def test_blocked_and_recovered(self):
        self.job['spec']['suspend'] = True
        self.assertEqual(self.check([self.job]), 'blocked')
        self.job['spec'].clear()
        self.job['metadata']['creationTimestamp'] = ago(6000)
        self.assertEqual(self.check([self.job]), 'blocked')
        self.job['metadata']['ownerReferences'][0]['uid'] = 'other'
        self.assertEqual(self.check([self.job]), 'healthy')
        self.schedule['status']['active'] = [{'uid': 'orphan'}]
        self.assertEqual(self.check(), 'blocked')
        self.schedule['status'].pop('active')
        self.assertEqual(self.check(), 'healthy')

    def test_maintenance_requires_parking_and_expires(self):
        self.schedule['spec']['suspend'] = True
        self.assertEqual(self.check(db=True), 'suspended')
        self.assertEqual(self.check(db=True, parked=True), 'maintenance')
        self.assertEqual(self.check(db=True, parked=True, now=health['stamp'](health['REVIEW'])), 'suspended')

    def test_failed_history_one_and_recovery(self):
        self.job['status'] = {'conditions': [{'type': 'Failed', 'status': 'True'}]}
        for _ in range(2):
            self.assertEqual(self.check([self.job]), 'healthy')
        self.job['metadata']['creationTimestamp'] = ago(300)
        self.assertEqual(self.check([self.job]), 'repeated_failure')
        self.schedule['status']['lastSuccessfulTime'] = ago(60)
        self.assertEqual(self.check(), 'healthy')

    def test_database_needs_owned_completion_and_destination(self):
        self.schedule['status'] = {'lastScheduleTime': ago(30)}
        self.assertEqual(self.check(db=True), 'missing')
        self.job['status'] = {'phase': 'completed', 'stoppedAt': ago(60)}
        self.assertEqual(self.check([self.job], db=True, publication=0), 'missing')
        self.assertEqual(self.check([self.job], db=True), 'healthy')
        self.job['metadata']['ownerReferences'][0]['uid'] = 'other'
        self.assertEqual(self.check([self.job], db=True), 'missing')

    def test_schedule_drift(self):
        for expression, hours in [('12 */3 * * *', 3), ('0 2-20/6 * * *', 6), ('31 5 * * *', 24)]:
            self.assertEqual(health['cadence'](expression), hours)
        for expression in ['0 2-12/6 * * *', '0 */7 * * *', '0 1 * * 1']:
            with self.assertRaises(ValueError):
                health['cadence'](expression)

    def test_inventory_and_observation_loss(self):
        from unittest.mock import patch
        collect = health['collect']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'gitlab').mkdir()
            unknown = {'metadata': {'namespace': 'ai', 'name': 'new-backup'}}
            with patch.dict(collect.__globals__, ROOT=root, api=lambda path: [unknown] if path.endswith('cronjobs') else []):
                data = collect({}, {}).decode()
                self.assertIn('nest_backup_unmanaged_schedules 1', data)
                self.assertEqual(data.count('reason="missing_schedule"'), len(health['POLICY']))
            def offline(path):
                raise TimeoutError
            with patch.dict(collect.__globals__, ROOT=root, api=offline), patch('builtins.print'):
                data = collect({}, {}).decode()
                self.assertEqual(data.count('reason="observation_failed"'), len(health['POLICY']))

    def test_receipt_requires_matching_regular_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            receipt = dict(complete=True, archive='a.tar', schema=1, environment='production', bytes=4, sha256='a'*64)
            (root / 'a.complete.json').write_text(json.dumps(receipt))
            with self.assertRaises(FileNotFoundError):
                health['published']('joyride', root)
            (root / 'a.tar').write_bytes(b'data')
            self.assertGreater(health['published']('joyride', root), 0)
            (root / 'a.tar').write_bytes(b'bad')
            with self.assertRaises(ValueError):
                health['published']('joyride', root)


if __name__ == '__main__':
    unittest.main()
