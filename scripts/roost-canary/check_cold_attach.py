"""Offline cold controller and private initiator checks; no host devices or API."""
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, replace
from importlib import import_module
import json
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

SCRIPTS = Path(__file__).resolve().parents[2] / 'files/scripts'
sys.path.insert(0, str(SCRIPTS))
controller = import_module('eyrie_controller')
worker = import_module('eyrie_session')
Admission = import_module('eyrie_supervisor').Admission

attach = SimpleNamespace(**runpy.run_path(str(SCRIPTS / 'eyrie-attach')))
sc = 'roost-production-block'


def uid():
    return str(uuid.uuid4())


class Cold(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old, self.now = uid(), uid()
        self.entries = [Admission('production', attach.DRIVER, sc, ns, 'db', uid(), 64, ext4=True)
                        for ns in ('test', 'joyride')]
        self.pins = [attach.Publication('kite', e.uid, uid(), uid(), str(i), 64)
                     for i, e in enumerate(self.entries, 1)]
        self.enabled, self.fenced, self.objects, self.tickets = [], [], {}, []
        self.objects[attach.Attachment.collection] = dict(metadata={}, items=[])
        self.objects['/apis/storage.k8s.io/v1/storageclasses/' + sc] = dict(
            metadata=dict(uid='class'), provisioner=attach.DRIVER, reclaimPolicy='Retain')
        self.driver, self.node, self.csi = uid(), uid(), uid()
        storage = '/apis/storage.k8s.io/v1/'
        self.objects[storage + 'csidrivers/' + attach.DRIVER] = dict(
            metadata=dict(uid=self.driver, name=attach.DRIVER),
            spec=dict(attachRequired=True, fsGroupPolicy='File', podInfoOnMount=False,
                      requiresRepublish=False, seLinuxMount=False, storageCapacity=False,
                      volumeLifecycleModes=['Persistent']))
        self.objects['/api/v1/nodes/kite'] = dict(metadata=dict(uid=self.node, name='kite'),
            status=dict(conditions=[dict(type='Ready', status='True')]))
        driver = dict(name=attach.DRIVER, nodeID='kite', allocatable=dict(count=2))
        self.objects[storage + 'csinodes/kite'] = dict(metadata=dict(uid=self.csi, name='kite'), spec=dict(drivers=[driver]))
        for entry, pin in zip(self.entries, self.pins):
            self.seed(entry, pin)
        (self.root / 'idle-seconds').write_text('until-drain')
        self.lio = SimpleNamespace(RTSRoot=lambda: SimpleNamespace(targets=[], storage_objects=[], sessions=[]))
        self.enterContext(patch.object(controller, 'boot_id', return_value=self.now))
        self.enterContext(patch.dict(attach.independent.__globals__, boot_id=lambda: self.now,
                                     draining=lambda root: (root / 'drain').exists(),
                                     private=lambda root, name: (root / name).read_bytes()))
        self.enterContext(patch.object(attach.Publication, 'route'))
        self.enterContext(patch.dict(sys.modules, eyrie_lio=SimpleNamespace(
            backstore=lambda *a, **k: nullcontext(), target=lambda *a: nullcontext(SimpleNamespace(generation=1, disconnected=lambda: True)),
            serve_writer=self.writer)))

    def seed(self, entry, pin):
        root = self.root / pin.volume
        root.mkdir()
        (root / 'publication.json').write_text(json.dumps(asdict(replace(pin, node='scheduler', pod_uid='template'))))
        (root / 'class').write_text('class')
        pod = dict(metadata=dict(uid=pin.pod_uid, namespace=entry.namespace, name='db'), status=dict(phase='Running'),
                   spec=dict(nodeName='kite', volumes=[dict(persistentVolumeClaim=dict(claimName=entry.claim))]))
        self.objects[attach.pod_path(entry, 'db')] = pod
        workers = {}
        for i, node in enumerate(attach.PEERS, 1):
            (root / ('peer.' + node)).write_bytes(bytes([i]) * 32)
            digest = attach.pod_digest(dict(pod, spec=dict(pod['spec'], nodeName=node)))
            workers[node] = dict(node_uid=self.node if node == 'kite' else uid(),
                                 csinode_uid=self.csi if node == 'kite' else uid(), pod_sha256=digest)
        (root / 'consumer.json').write_text(json.dumps(dict(pod='db', driver_uid=self.driver, workers=workers)))
        key = (root / 'peer.kite').read_bytes()
        members = [replace(p, pod_uid='receipt') for p in self.pins]
        va = uid()
        grant, secret = attach.grouped_session(pin, key, va, members)
        t, _ = attach.ticket_for(pin, grant, secret, entry, va)
        self.tickets.append(t)
        with controller.ledger(self.root) as db, db:
            fields = ['production', t.driver, sc, t.namespace, t.claim, None, 'ext4']
            db.execute('INSERT INTO claims VALUES (?,?,?,?,?,NULL)', (entry.uid, json.dumps(fields), 64, pin.guid, pin.pv_uid))
            identity = controller.binding(db, t, 'production', sc)
            db.execute('INSERT INTO attachments VALUES (?,?,?,0)', (pin.guid, entry.uid, identity))
            db.execute('INSERT INTO attachment_boot VALUES (?,?)', (identity, self.old))
        obj = dict(metadata=dict(uid=va, name=t.name, resourceVersion='1', finalizers=[t.finalizer]),
                   spec=dict(nodeName=t.node, attacher=t.driver, source=dict(persistentVolumeName=t.volume)),
                   status=dict(attached=True, attachmentMetadata=t._context()))
        self.objects[t.path] = obj
        self.objects[t.collection]['items'].append(obj)
        common = dict(accessModes=['ReadWriteOnce'], storageClassName=sc, volumeMode='Filesystem')
        status = dict(phase='Bound', capacity=dict(storage=t.capacity))
        self.objects['/api/v1/persistentvolumes/' + t.volume] = dict(metadata=dict(uid=t.pv_uid), status=status,
            spec=dict(common, capacity=status['capacity'], persistentVolumeReclaimPolicy='Retain',
                      claimRef=dict(namespace=t.namespace, name=t.claim, uid=t.claim_uid),
                      csi=dict(driver=t.driver, volumeHandle=t.volume, volumeAttributes=dict(guid=t.guid), fsType='ext4')))
        self.objects[f'/api/v1/namespaces/{t.namespace}/persistentvolumeclaims/db'] = dict(
            metadata=dict(uid=t.claim_uid), status=status,
            spec=dict(common, volumeName=t.volume, resources=dict(requests=status['capacity'])))

    def api(self, path, data=None, patch=False):
        obj = self.objects[path.removesuffix('/status')]
        if patch:
            assert data is not None
            self.assertIn(obj['metadata']['uid'], self.fenced)
            for field, value in data.items():
                obj[field].update(value)
        return obj

    @contextmanager
    def writer(self, writer, generation, ticket, *args, lifecycle):
        def enable(t):
            self.assertNotIn(t.uid, self.enabled)
            self.enabled.append(t.uid)
            return t.uid

        def fence(t):
            self.fenced.append(t.uid)
            return t.uid

        with lifecycle(enable, fence):
            yield

    def recover(self):
        sessions = attach.cold_sessions(self.root, self.entries, self.lio, grouped=True)
        def finish(_):
            (self.root / 'drain').write_bytes(b'1')
            for t in self.tickets:
                if t.uid in self.enabled:
                    self.objects[t.path]['metadata']['deletionTimestamp'] = 'now'
        with patch.object(attach.time, 'sleep', finish):
            attach.independent(self.api, self.root, self.root, self.entries, None, lambda: None,
                               recoveries=sessions, grouped=True)

    def test_original_writers_only(self):
        self.recover()
        self.assertEqual(self.enabled, [t.uid for t in self.tickets])
        self.assertEqual(self.enabled, self.fenced)

    def refused(self):
        with self.assertRaisesRegex(RuntimeError, 'reconcile failed'):
            self.recover()
        self.assertEqual(self.enabled, [self.tickets[1].uid])
        self.assertEqual(self.enabled, self.fenced)
        with controller.ledger(self.root) as db:
            self.assertEqual(db.execute('SELECT claim, fenced, boot FROM attachments JOIN attachment_boot USING(identity)').fetchall(),
                             [(self.entries[0].uid, 0, self.old)])

    def test_changed_spec_does_not_skip_peer(self):
        self.objects[attach.pod_path(self.entries[0], 'db')]['spec']['hostNetwork'] = True
        self.refused()

    def test_replaced_pod_cannot_reuse_receipt(self):
        self.objects[attach.pod_path(self.entries[0], 'db')]['metadata']['uid'] = uid()
        self.refused()

    def test_substituted_attachment(self):
        self.objects[self.tickets[0].path]['metadata']['uid'] = uid()
        self.refused()

    def test_competing_attachment(self):
        t = self.tickets[0]
        self.objects[t.collection]['items'].append(dict(metadata=dict(uid=uid()), spec=self.objects[t.path]['spec']))
        self.refused()

    def test_uncertain_backend_stops_admission(self):
        with patch.object(sys.modules['eyrie_lio'], 'backstore', side_effect=RuntimeError) as attempt:
            with self.assertRaisesRegex(RuntimeError, 'reconcile failed'):
                self.recover()
        attempt.assert_called_once()
        self.assertFalse(self.enabled)

    def test_missing_finalizer(self):
        self.objects[self.tickets[0].path]['metadata']['finalizers'] = []
        self.refused()

    def test_renewal_failure_blocks_both(self):
        sessions = attach.cold_sessions(self.root, self.entries, self.lio, grouped=True)
        with self.assertRaisesRegex(RuntimeError, 'reconcile failed'):
            attach.independent(self.api, self.root, self.root, self.entries, None, Mock(side_effect=RuntimeError),
                               recoveries=sessions, grouped=True)
        self.assertFalse(self.enabled)

    def test_current_boot(self):
        with controller.ledger(self.root) as db, db:
            db.execute('UPDATE attachment_boot SET boot=?', (self.now,))
        with self.assertRaises(RuntimeError):
            self.recover()
        self.assertFalse(self.enabled)


class PrivateConfig(unittest.TestCase):
    def test_each_new_record(self):
        # Emulate both private mounts; no /etc or /proc reads or writes.
        roots = ['/etc/iscsi', '/var/lib/iscsi']
        mounts = '\n'.join(f'1 2 0:3 / {path} rw,nodev,nosuid,noexec - tmpfs tmpfs rw' for path in roots)
        paths = {path: Mock() for path in [*roots, '/proc/self/mountinfo']}
        paths['/proc/self/mountinfo'].read_text.return_value = mounts
        for i, root in enumerate(roots):
            path = paths[root]
            path.resolve.return_value = path
            path.iterdir.return_value = []
            path.stat.return_value = path.lstat.return_value = SimpleNamespace(
                st_dev=i, st_ino=1, st_uid=0, st_mode=0o700)
        with tempfile.TemporaryDirectory() as tmp, patch.object(worker, 'Path', paths.__getitem__), \
                patch.object(worker, 'os', wraps=sys.modules['os']) as mock:
            import os
            mock.O_WRONLY, mock.O_CREAT, mock.O_EXCL = os.O_WRONLY, os.O_CREAT, os.O_EXCL
            def local(name):
                self.assertEqual(Path(name).parent, Path(roots[0]))
                return Path(tmp) / Path(name).name
            mock.open.side_effect = lambda name, *args: os.open(local(name), *args)
            mock.replace.side_effect = lambda a, b: os.replace(local(a), local(b))
            grant = SimpleNamespace(node='lab-kite', initiator='iqn.test')
            stage = worker.configure(grant, ('A' * 16, 'B' * 16))
            for password in ('A', 'C'):
                if password == 'C':
                    stage(('C' * 16, 'D' * 16))
                path = Path(tmp) / 'iscsid.conf'
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                config = path.read_text().splitlines()
                self.assertIn('node.session.auth.password = ' + password * 16, config)
                self.assertIn('node.conn[0].timeo.login_timeout = 5', config)
                self.assertEqual([v for v in config if 'replacement_timeout' in v],
                                 ['node.session.timeo.replacement_timeout = 1200'])


if __name__ == '__main__':
    unittest.main()