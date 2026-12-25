"""Disposable regular files only. No devices, mounts, services or live API calls."""
import base64
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import check_controller_maintenance as fixture
import journal_maintenance as j

c = j.c
uid = fixture.uid


class Summary(unittest.TestCase):
    def test_only_exact_report(self):
        text = j.summary_report('/dev/example', False)
        for bad in (text.replace('1886081', '1886082'), text + 'extra\n', text.replace('522711', '522712'), text.replace('Fix? no', ''),
                    text.replace('Pass 4', 'Pass 3'), text.replace('Fix? no', 'Fix? no\nFix? no')):
            with self.assertRaises(RuntimeError):
                j.check_report('/dev/example', bad, False)
        j.check_report('/dev/example', text, False)
        with self.assertRaises(RuntimeError):
            j.check_report('/dev/example', text, True)

    def test_binding(self):
        pin = c.Publication('kite', j.PROD_UID, uid(), uid(), j.PROD_GUID, 8192)
        evidence = dict(summary=j.EXCEPTION, original_sha256=j.ORIGINAL, directory='joyride-2697-joyride')
        self.assertTrue(j.exception('joyride', pin, evidence))
        for ns, other, data in [('test', pin, evidence), ('joyride', replace(pin, guid='123'), evidence),
                                ('joyride', replace(pin, claim_uid=uid()), evidence), ('joyride', pin, dict(evidence, summary=True)),
                                ('joyride', pin, dict(evidence, original_sha256='a'*64)), ('joyride', pin, dict(evidence, directory='other'))]:
            with self.assertRaises(RuntimeError):
                j.exception(ns, other, data)
        self.assertFalse(j.exception('test', pin, {}))

    def test_exact_bytes(self):
        raw = bytearray(1024)
        raw[12:16] = (1886083).to_bytes(4, 'little')
        raw[16:20] = (522710).to_bytes(4, 'little')
        raw[1020:] = j.checksum(bytes(raw))
        with patch.object(j, 'SUPER', j.normalized(raw)):
            after = j.corrected(bytes(raw))
            self.assertEqual(after[12:16], (1886081).to_bytes(4, 'little'))
            self.assertEqual(after[16:20], (522711).to_bytes(4, 'little'))
            self.assertEqual(after[1020:], j.checksum(after))
            self.assertEqual(raw[:12] + raw[20:1020], after[:12] + after[20:1020])
            for pos in (12, 16, 48, 800, 1023):
                bad = raw.copy()
                bad[pos] ^= 1
                with self.assertRaises(RuntimeError):
                    j.corrected(bytes(bad))
            with self.assertRaises(RuntimeError):
                j.corrected(after)

    def test_compare(self):
        with tempfile.TemporaryFile() as a, tempfile.TemporaryFile() as b:
            for fd in (a.fileno(), b.fileno()):
                os.ftruncate(fd, 8192)
            j.compare(a.fileno(), b.fileno(), 8192)
            for pos in (0, 1023, 2048, 8191):
                os.pwrite(a.fileno(), b'x', pos)
                with self.assertRaises(RuntimeError):
                    j.compare(a.fileno(), b.fileno(), 8192)
                os.pwrite(a.fileno(), bytes(1), pos)


class Images(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.pin = c.Publication('kite', uid(), uid(), uid(), '123', 16)
        self.source = self.root / 'disk'
        self.directory = self.root / 'joyride-lab-test'
        self.directory.mkdir(mode=0o700)
        self.base = self.directory / 'original.img'
        with self.source.open('xb') as output:
            output.truncate(self.pin.size)
        subprocess.run(['mke2fs', '-q', '-t', 'ext4', '-b', '1024', '-O', 'orphan_file', '-U', self.pin.claim_uid,
                        self.source], check=True)
        # Commit a journal transaction targeting a free data block in the fixture.
        (self.root / 'block').write_bytes(b'X' * 1024)
        subprocess.run(['debugfs', '-w', 'disk'], cwd=self.root, check=True, capture_output=True,
                       input=b'journal_open\njournal_write -b 8000 block\njournal_close\nfeature orphan_present\n')
        self.before = j.sha(self.source.read_bytes())
        shutil.copyfile(self.source, self.base)
        self.base.chmod(0o400)
        self.evidence = dict(original_sha256=self.before, fresh=uid(), pins='b'*64)
        self.enterContext(patch.object(j, 'run', return_value='----i----'))
        self.enterContext(patch.object(c, 'private', lambda p, n: (p / n).read_bytes()))

    def window(self, ns='test', guard=lambda _: None):
        j.window(ns, self.pin, self.directory, self.root, self.evidence, self.source, [], guard)

    def test_active_lease_identity(self):
        attacher = self.root / 'attacher.lock'
        peer = self.root / ('eyrie-zvol-' + self.pin.guid + '.lock')
        attacher.touch()
        peer.touch()
        with patch.object(c, 'STATE', self.root), patch.object(j, 'RUN', self.root), \
                patch.object(j, 'run', return_value=str(os.getpid())), c.lock(attacher), c.lock(peer):
            j.live_leases([self.pin])
            peer.rename(self.root / 'old')
            peer.touch()
            with self.assertRaises(RuntimeError):
                j.live_leases([self.pin])

    def test_both_transactions(self):
        for ns in ['test', 'joyride']:
            with self.subTest(ns=ns):
                if ns == 'joyride':
                    shutil.copyfile(self.base, self.source)
                    self.directory = self.root / 'joyride-lab-joyride'
                self.window(ns)
                self.assertEqual(j.sha((self.directory / 'original.img').read_bytes()), self.before)
                self.assertEqual(self.source.read_bytes()[8000*1024:8001*1024], b'X'*1024)
                self.assertTrue((self.root / (ns + '-clean')).exists())
                with self.assertRaises(RuntimeError):
                    self.window(ns)

    def test_uncleared_journal_despite_success(self):
        actual = j.journal
        def incomplete(fd, locks):
            if not os.path.samestat(os.fstat(fd), self.source.stat()):
                actual(fd, locks)
        with patch.object(j, 'journal', incomplete), self.assertRaises(RuntimeError):
            self.window()
        self.assertEqual(j.sha(self.source.read_bytes()), self.before)
        self.assertFalse((self.root / 'test-clean').exists())
        with self.assertRaises(RuntimeError):
            self.window()

    def test_partial_replay_no_repeat(self):
        real = j.journal
        calls = []
        def partial(fd, locks):
            calls.append(fd)
            real(fd, locks)
            if len(calls) == 2:
                raise TimeoutError
        with patch.object(j, 'journal', partial), self.assertRaises(TimeoutError):
            self.window()
        self.assertTrue((self.directory / 'attempt').exists())
        self.assertFalse((self.root / 'test-clean').exists())
        with self.assertRaises(RuntimeError):
            self.window()

    def test_substitution_and_digest(self):
        with patch.object(j, 'run', return_value='----'), self.assertRaises(RuntimeError):
            self.window()
        with patch.dict(self.evidence, original_sha256='0'*64), self.assertRaises(RuntimeError):
            self.window()
        self.base.unlink()
        self.base.symlink_to(self.source)
        with self.assertRaises(OSError):
            self.window()
        self.base.unlink()
        self.base.write_bytes(b'x'*self.pin.size)
        self.base.chmod(0o400)
        self.evidence['original_sha256'] = j.sha(self.base.read_bytes())
        with self.assertRaises(RuntimeError):
            self.window()
        self.assertEqual(self.before, j.sha(self.source.read_bytes()))

    def test_final_fence_failure(self):
        def reject(_):
            if (self.directory / 'journal-trial.img').exists():
                raise RuntimeError('lost exclusion')
        with self.assertRaisesRegex(RuntimeError, 'lost exclusion'):
            self.window(guard=reject)
        self.assertFalse((self.directory / 'attempt').exists())
        self.assertEqual(self.before, j.sha(self.source.read_bytes()))

    def test_rehearsal_failure(self):
        with patch.object(j, 'journal', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.window()
        self.assertEqual(self.before, j.sha(self.source.read_bytes()))
        self.assertFalse((self.directory / 'attempt').exists())

    def test_wrong_uuid(self):
        self.pin = replace(self.pin, claim_uid=uid())
        with self.assertRaises(RuntimeError):
            self.window()


class Gates(unittest.TestCase):
    def setUp(self):
        m = fixture.Mixed('test_series')
        self.addCleanup(m.doCleanups)
        m.setUp()
        self.m = m
        self.pins = json.dumps(m.spec).encode()
        self.proof = m.runtime.with_suffix('.maintenance-' + m.spec['controller'])
        self.enterContext(patch.multiple(j, private=c.private, run=m.run_command, RUN=m.root))
        self.evidence: dict = dict(namespace='test', fresh=m.fresh, pins=j.sha(self.pins), observed=time.time(),
                             backup_sha256='a'*64, worker_fence_sha256='b'*64, backup_verified=True,
                             admission_inhibited=True, original_sha256='c'*64, directory='joyride-lab-test',
                             claim_uid=m.pins[1].claim_uid, guid=m.pins[1].guid)

    def attest(self):
        e = self.evidence
        for role in ['backup', 'worker_fence']:
            raw = json.dumps(dict(pins=e['pins'], claim_uid=e['claim_uid'], guid=e['guid'], fresh=e['fresh'],
                                  verified=True, checked=e['observed'], evidence_sha256='d'*64)).encode()
            (self.proof / (e['namespace'] + '-' + role)).write_bytes(raw)
            e[role + '_sha256'] = j.sha(raw)

    def offline(self):
        self.m.original()
        for action in ('fence-test', 'release-test', 'fence-joyride', 'release-joyride', 'offline'):
            self.m.recover(action)

    def test_seal_and_fences(self):
        self.offline()
        def verify():
            j.controller('test', self.m.spec, self.pins, self.evidence, self.proof, fixture.attach)
        verify()
        for name in ['seal', 'fresh', 'test', 'joyride', 'maria']:
            path = self.proof / name
            raw = path.read_bytes()
            path.write_bytes(b'changed')
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                verify()
            path.write_bytes(raw)
        with patch.object(self.m.kernel, 'sessions', [1]), self.assertRaises(RuntimeError):
            verify()

    def test_local_exclusion(self):
        proc = self.m.root / 'proc'
        thread = proc / '123' / 'task' / '124'
        fds = thread / 'fd'
        fds.mkdir(parents=True)
        mount = thread / 'mountinfo'
        mount.write_bytes(b'1 0 9:2 / /')
        holders = self.m.root / 'zd9' / 'holders'
        holders.mkdir(parents=True)
        (holders.parent / 'dev').write_text('9:2')
        number = os.makedev(9, 2)
        def check():
            j.local_users(Path('zd9'), number, None)
        with patch.multiple(j, PROC=proc, SYS=self.m.root):
            with self.assertRaises(RuntimeError):
                check()
            mount.write_bytes(b'1 0 9:1 / /')
            (holders / 'alias').touch()
            with self.assertRaises(RuntimeError):
                check()
            (holders / 'alias').unlink()
            check()
            status = thread / 'stat'
            original = Path.read_bytes
            def unavailable(path):
                if path == mount:
                    raise OSError(j.errno.EINVAL, 'no namespace')
                return original(path)
            with patch.object(Path, 'read_bytes', unavailable):
                for invalid in (b'124 (fake) Z ) S 1', b'123 (x) Z 1', b'124 (x) D 1',
                                b'124 (x) Z ', b'124 (x) S 1) Z nonsense', b'124 (x) Z 1x'):
                    status.write_bytes(invalid)
                    with self.assertRaises(RuntimeError):
                        check()
                status.write_bytes(b'124 (bolt) Z 1 ' + b' '.join([b'0'] * 48) + b'\n')
                check()
                with patch.object(os, 'readlink', return_value='mnt:[1]'), self.assertRaises(OSError):
                    check()
                (fds / '8').touch()
                with self.assertRaises(RuntimeError):
                    check()
                (fds / '8').unlink()
                sibling = thread.parent / '125'
                sibling.mkdir()
                (sibling / 'mountinfo').write_bytes(b'1 0 9:2 / /')
                with self.assertRaises(RuntimeError):
                    check()
                (sibling / 'mountinfo').unlink()
                sibling.rmdir()
            (fds / '9').touch()
            with patch.object(Path, 'stat', return_value=NS(st_dev=1, st_rdev=number, st_mode=j.stat.S_IFBLK)), self.assertRaises(RuntimeError):
                check()

    def test_leases(self):
        self.offline()
        self.attest()
        raw = json.dumps(self.evidence).encode()
        (self.proof / 'test-window').write_bytes(raw)
        guid = self.m.root / ('eyrie-zvol-' + self.evidence['guid'] + '.lock')
        guid.touch()
        with patch.object(j.runpy, 'run_path', return_value={}), patch.object(j, 'run', side_effect=[
                'kestrel/crypt/var', 'aes-128-gcm available']*2), patch.object(j, 'window') as call:
            for path in [self.m.root / 'attacher.lock', guid]:
                with c.lock(path), self.assertRaises(BlockingIOError):
                    j.main('test', base64.b64encode(self.pins), j.sha(raw))
            call.assert_not_called()

    def test_no_production_before_health(self):
        e = self.evidence
        def gate(ns):
            return j.gate(ns, self.m.spec, self.pins, e, self.proof)
        self.proof.mkdir(mode=0o700)
        self.attest()
        self.assertEqual(gate('test').guid, self.m.pins[1].guid)
        for change in [dict(backup_verified=False), dict(observed=0), dict(claim_uid=self.m.pins[0].claim_uid),
                       dict(admission_inhibited=False), dict(guid='12345'), dict(backup_sha256='0'*64), dict(worker_fence_sha256='1'*64)]:
            with patch.dict(e, change), self.assertRaises(RuntimeError):
                gate('test')
        with self.assertRaises(RuntimeError):
            gate('default')
        e.update(namespace='joyride', claim_uid=self.m.pins[2].claim_uid, guid=self.m.pins[2].guid)
        self.attest()
        with self.assertRaises(FileNotFoundError):
            gate('joyride')
        receipt = json.dumps(dict(pins=e['pins'], fresh=e['fresh'], namespace='test', finished=e['observed']-1)).encode()
        (self.proof / 'test-clean').write_bytes(receipt)
        e.update(test_health_sha256='a'*64, test_clean_sha256=j.sha(receipt), test_health=dict(primary=True, wal=True, durable_readback=True,
                                                                service=True, app=True, worker=True))
        for key in e['test_health']:
            with patch.dict(e['test_health'], {key: False}), self.assertRaises(RuntimeError):
                gate('joyride')
        self.assertEqual(gate('joyride').guid, self.m.pins[2].guid)

    def test_active_peer(self):
        self.offline()
        m = self.m
        m.recover('rearm')
        (m.runtime / 'start-requested').write_bytes(m.spec['series'].encode())
        (m.runtime / 'started').touch()
        old = m.tickets[1]
        new = replace(m.pins[1], pod_uid=uid())
        va = uid()
        group = [replace(p, pod_uid='receipt') for p in m.pins]
        grant, secret = c.grouped_session(new, m.keys['peer.kite'], va, group)
        ticket, _ = fixture.attach.ticket_for(new, grant, secret, m.entries[1], va)
        m.objects[fixture.attach.pod_path(m.entries[1], old.claim)] = dict(
            metadata=dict(namespace='test', uid=new.pod_uid, name=old.claim), status=dict(conditions=[dict(type='Ready', status='True')]),
            spec=dict(nodeName='kite', volumes=[dict(persistentVolumeClaim=dict(claimName=old.claim))]))
        obj = dict(metadata=dict(name=old.name, uid=va, resourceVersion='1', finalizers=[old.finalizer]),
                   spec=dict(nodeName='kite', attacher=old.driver, source=dict(persistentVolumeName=old.volume)),
                   status=dict(attached=True, attachmentMetadata=ticket._context()))
        m.objects[old.path] = obj
        m.objects[old.collection]['items'].append(obj)
        with c.ledger(m.root) as db, db:
            identity = c.binding(db, ticket, 'production', c.CLASS)
            db.execute('INSERT INTO attachments VALUES (?,?,?,0)', (new.guid, new.claim_uid, identity))
            db.execute('INSERT INTO attachment_boot VALUES (?,?)', (identity, m.now))
        serial = f'{int(new.guid):016x}'
        storage = NS(path='store', wwn=serial, name='eyrie-' + serial, udev_path='peer')
        lun = NS(path='lun', lun=0, storage_object=storage)
        acl = NS(path=m.root, node_wwn=grant.initiator, mapped_luns=[NS(write_protect=False, tpg_lun=lun, mapped_lun=0)])
        (m.root / 'info').write_text('Session State: TARG_SESS_STATE_LOGGED_IN')
        m.kernel.targets = [NS(wwn=grant.target, tpgs=[NS(enable=True, luns=[lun], node_acls=[acl])])]
        m.kernel.storage_objects = [storage]
        m.kernel.sessions = [dict(parent_nodeacl=acl, state='LOGGED_IN', connections=[dict(cstate='LOGGED_IN', address=c.PEERS['kite'])])]
        self.evidence.update(invocation='d'*32, active=dict(test=dict(pod=new.pod_uid, node='kite', attachment=va, device=[])))
        def verify():
            j.controller('joyride', m.spec, self.pins, self.evidence, self.proof, fixture.attach)
        with patch.object(c, 'unit'), patch.object(j, 'live_leases'), patch.object(j, 'device_for', return_value='peer'):
            verify()
            with patch.object(storage, 'udev_path', 'wrong'), self.assertRaises(RuntimeError):
                verify()
            with patch.object(m.kernel, 'sessions', []), self.assertRaises(RuntimeError):
                verify()
            with patch.object(acl, 'node_wwn', 'other'), self.assertRaises(RuntimeError):
                verify()
            m.objects[old.collection]['items'].append(dict(spec=dict(attacher=c.DRIVER, source=dict(persistentVolumeName=m.pins[2].volume))))
            with self.assertRaises(RuntimeError):
                verify()


if __name__ == '__main__':
    os.environ['LC_ALL'] = 'C'
    unittest.main()