"""Offline mixed controller qualification. All kernel, Kubernetes and unit boundaries isolated."""
import base64
from contextlib import contextmanager, nullcontext, redirect_stdout
from copy import deepcopy
from dataclasses import asdict, replace
from io import StringIO
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import uuid

SCRIPTS = Path(__file__).resolve().parents[2] / 'files/scripts'
sys.path.insert(0, str(SCRIPTS))
import eyrie_controller as controller
from eyrie_supervisor import Admission
import controller_maintenance as m

attach = NS(**runpy.run_path(str(SCRIPTS / 'eyrie-attach')))
sc = m.CLASS


def uid():
    return str(uuid.uuid4())


class Mixed(unittest.TestCase):
    iqn: str

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runtime = self.root / 'eyrie-attach'
        self.runtime.mkdir()
        self.old, self.now, self.before, self.fresh = uid(), uid(), uid(), uid()
        self.entries = [Admission('production', m.DRIVER, sc, ns, data[0], uid(), 64, ext4=True)
                        for ns, data in m.SCOPE.items()]
        self.pins = [m.Publication('kite', e.uid, uid(), uid(), str(i), 64) for i, e in enumerate(self.entries, 1)]
        self.objects, self.tickets, self.members, self.events = {}, [], [], []
        self.lose = None
        self.objects[attach.Attachment.collection] = dict(kind='VolumeAttachmentList', apiVersion='storage.k8s.io/v1', metadata={}, items=[])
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
        driver = dict(name=attach.DRIVER, nodeID='kite', allocatable=dict(count=3))
        self.objects[storage + 'csinodes/kite'] = dict(metadata=dict(uid=self.csi, name='kite'), spec=dict(drivers=[driver]))
        for entry, pin in zip(self.entries, self.pins):
            self.seed(entry, pin)
        self.node_obj: dict = self.objects['/api/v1/nodes/kite']
        self.node_obj.update(spec=dict(unschedulable=True))
        self.node_obj['status']['nodeInfo'] = dict(bootID=self.before)
        self.spec: dict = dict(series='a'*32, worker='b'*32, controller='c'*32, previous=self.old,
                         kestrel=self.now, kite=self.before, claims={})
        for i, (pin, t) in enumerate(zip(self.pins, self.tickets)):
            name, pod, state = m.SCOPE[t.namespace]
            self.spec['claims'][t.claim_uid] = dict(namespace=t.namespace, claim=name, name=pod, state=state,
                pod=pin.pod_uid, attachment=t.uid, pv=pin.pv_uid, guid=pin.guid, mib=64, seq=i+1, sid=i+5, dev=f'8:{i}')
        self.keys = {'peer.' + n: bytes([i])*32 for i, n in enumerate(attach.PEERS, 1)}
        self.store, self.config = self.root / 'store', self.root / 'cfg'
        self.store.mkdir()
        self.config.mkdir()
        self.account = dict(namespace='default', name='roost-production-attach-' + self.spec['series'], uid=uid(),
                            cluster_uid=m.bootstrap.CLUSTER)
        stage = {'series': self.spec['series'], 'class': 'class', 'members': [item for _, item in self.members],
                 'renew': self.account}
        policy = dict(cluster_uid=m.bootstrap.CLUSTER, environment='production', host='control-plane.eyrie', port=6443,
                      claims=[{k: v for k, v in asdict(e).items() if k != 'environment'} for e in self.entries])
        self.bundle: dict = dict(policy=policy, stage=stage, state_uid=uid(), state_guid='99', bootstrap_receipt=','.join(uid() for _ in range(4)))
        self.cfg = '/run/roost-config.12345678'
        series = self.spec['series'].encode()
        for directory, files in [(self.store, dict(self.keys, bundle=json.dumps(self.bundle).encode(), boot=self.now.encode(),
                                                     **{'production-series': series})),
                                 (self.config, {'stage.json': json.dumps(dict(stage, cfg=self.cfg)).encode(),
                                                'policy.json': json.dumps(policy).encode(), 'ca.crt': b'ca', 'token': self.token()}),
                                 (self.runtime, {'production-series': series, 'start-requested': series, 'retained': series,
                                    'cold-start': self.now.encode(), 'started': b'', 'cfg': self.cfg.encode(),
                                    'sessions': b'until-drain', 'idle-seconds': b'until-drain', 'independent': b'grouped',
                                    'renew.json': json.dumps(self.account).encode()})]:
            for name, raw in files.items():
                (directory / name).write_bytes(raw)
        (self.root / 'attacher.lock').touch()
        def private(root, name):
            return (root / name).read_bytes()
        self.enterContext(patch.multiple(m, STATE=self.root, ROOT=self.runtime, CONFIG=self.config, STORE=self.store,
            private=private, load_policy=lambda *_: (self.api, self.entries), run=self.run_command, boot_id=lambda: self.now,
            pods=lambda: [v for k, v in self.objects.items() if '/pods/' in k]))
        self.enterContext(patch.object(Path, 'is_mount', return_value=True))
        self.enterContext(patch.object(Path, 'samefile', return_value=True))
        self.enterContext(patch.object(m.bootstrap, 'check_host'))
        self.exchange = self.enterContext(patch.object(m.bootstrap, 'load', side_effect=lambda _: (b'ca', self.token())))
        self.enterContext(patch.object(controller, 'boot_id', return_value=self.now))
        self.enterContext(patch.dict(attach.independent.__globals__, boot_id=lambda: self.now, private=private,
            load_policy=m.load_policy, draining=lambda r: (r / 'drain').exists()))
        self.enterContext(patch.object(m.Publication, 'route'))
        self.kernel = NS(targets=[], storage_objects=[], sessions=[])
        self.enterContext(patch.dict(sys.modules, rtslib_fb=NS(RTSRoot=lambda: self.kernel)))
        import eyrie_lio as lio
        self.lio = lio
        self.enterContext(patch.object(lio, 'backstore', self.storage))
        self.enterContext(patch.object(lio, 'target', self.target))
        self.enterContext(patch.object(lio.os, 'geteuid', return_value=0))
        self.enterContext(patch.object(lio.os, 'uname', return_value=NS(nodename='kestrel')))
        original_stat = Path.lstat
        def owner(path):
            info = original_stat(path)
            if path.name != 'started':
                return info
            return NS(st_mode=info.st_mode, st_uid=0, st_size=info.st_size, st_nlink=info.st_nlink)
        self.enterContext(patch.object(Path, 'lstat', owner))
        self.logs = StringIO()
        self.failed = False

    def token(self):
        name = self.account['name']
        data = {'sub': 'system:serviceaccount:default:' + name, 'iss': 'issuer', 'aud': ['server'],
                'exp': int(time.time()) + 900, 'jti': uid(), 'kubernetes.io': dict(namespace='default',
                    serviceaccount=dict(name=name, uid=self.account['uid']))}
        return b'x.' + base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b'=') + b'.x'

    def run_command(self, *args):
        if args[0] == 'systemctl':
            fields = dict(InvocationID=self.spec['controller'], DropInPaths='', NeedDaemonReload='no',
                          ActiveState='failed' if self.failed else 'active', MainPID='0' if self.failed else '123',
                          Result='exit-code', ExecMainStatus='1')
            return chr(10).join(k+'='+v for k,v in fields.items())
        if args[0] == 'journalctl':
            return self.logs.getvalue()
        if args[0] == 'findmnt':
            return 'tmpfs' if args[-1] == self.config else 'roost/eyrie/production/block/pvc-' + self.bundle['state_uid']
        return {'zfs': '99', 'ss': ''}[args[0]]

    def seed(self, entry, pin):
        podname = m.SCOPE[entry.namespace][1]
        root = self.runtime / pin.volume
        root.mkdir()
        (root / 'publication.json').write_text(json.dumps(asdict(replace(pin, node='scheduler', pod_uid='template'))))
        (root / 'class').write_text('class')
        pod = dict(metadata=dict(uid=pin.pod_uid, namespace=entry.namespace, name=podname), status=dict(phase='Running'),
                   spec=dict(nodeName='kite', volumes=[dict(persistentVolumeClaim=dict(claimName=entry.claim))]))
        self.objects[attach.pod_path(entry, podname)] = pod
        workers = {}
        for i, node in enumerate(attach.PEERS, 1):
            (root / ('peer.' + node)).write_bytes(bytes([i]) * 32)
            digest = attach.pod_digest(dict(pod, spec=dict(pod['spec'], nodeName=node)))
            workers[node] = dict(node_uid=self.node if node == 'kite' else self.old,
                                 csinode_uid=self.csi if node == 'kite' else self.now, pod_sha256=digest)
        (root / 'consumer.json').write_text(json.dumps(dict(pod=podname, driver_uid=self.driver, workers=workers)))
        self.members.append((entry, dict(publication=json.loads((root / 'publication.json').read_bytes()),
                                         consumer=json.loads((root / 'consumer.json').read_bytes()))))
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
        self.objects[f'/api/v1/namespaces/{t.namespace}/persistentvolumeclaims/{t.claim}'] = dict(
            metadata=dict(uid=t.claim_uid), status=status,
            spec=dict(common, volumeName=t.volume, resources=dict(requests=status['capacity'])))

    def api(self, path, data=None, patch=False):
        key = path.removesuffix('/status')
        if key not in self.objects:
            raise m.ApiError('GET', 404)
        obj = self.objects[key]
        if patch:
            assert data is not None
            meta = obj['metadata']
            for field in ('uid', 'resourceVersion'):
                self.assertEqual(meta[field], data['metadata'][field])
            meta['resourceVersion'] = str(int(meta['resourceVersion']) + 1)
            event = 'status' if path != key else 'final'
            self.events.append(event)
            if event == 'status':
                obj['status'] = dict(data['status'])
                if obj['status']['attachmentMetadata'] is None:
                    del obj['status']['attachmentMetadata']
            else:
                meta['finalizers'] = data['metadata']['finalizers']
                if not meta['finalizers']:
                    del self.objects[key]
                    self.objects[m.Attachment.collection]['items'].remove(obj)
            if self.lose == event:
                self.lose = None
                raise TimeoutError('lost reply')
        if key.startswith(m.Attachment.collection + '/'):
            return dict(deepcopy(obj), kind='VolumeAttachment', apiVersion='storage.k8s.io/v1')
        return deepcopy(obj)

    @contextmanager
    def storage(self, env, claim, guid, size, *, ext4):
        self.assertEqual((env, size, ext4), ('production', 64 << 20, True))
        obj = NS(path=claim, wwn=f'{int(guid):016x}')
        self.kernel.storage_objects.append(obj)
        self.events.append('exclusive ' + claim)
        try:
            yield obj
        finally:
            self.kernel.storage_objects.remove(obj)

    @contextmanager
    def target(self, iqn, storage):
        lun = NS(path='lun', storage_object=storage)
        group = NS(enable=False, node_acls=[], luns=[lun], network_portals=[NS(ip_address=self.lio.PORTAL[0], port=42460)],
                   get_parameter=lambda key: 'CHAP' if key == 'AuthMethod' else 'CRC32C',
                   get_attribute=lambda key: int(key == 'authentication'))
        def acl(group, name, mode):
            item = NS(path=str(self.root), node_wwn=name)
            self.iqn = name
            (self.root / 'info').write_text('session active')
            group.node_acls.append(item)
            def delete():
                self.assertFalse(group.enable)
                self.events.append('revoke')
                group.node_acls.remove(item)
            item.delete = delete
            return item
        original = Path.read_text
        def text(path, *args, **kwargs):
            if str(path).startswith('/sys/dev/block/'):
                return str(64 << 11)
            return original(path, *args, **kwargs)
        with (self.root / 'device').open('wb') as device, patch.object(Path, 'read_text', text), patch.multiple(
                self.lio.lio, create=True, NodeACL=acl, MappedLUN=lambda *args: NS(write_protect=False, tpg_lun=lun)):
            self.writer = self.lio.Writer(group, lun, device)
            yield self.writer

    def recover(self, action):
        with m.lock(self.store), (nullcontext() if action == 'seal' else m.lock(self.root / 'attacher.lock')):
            m.recover(action, self.spec, None if action == 'seal' else self.fresh, attach, json.dumps(self.spec).encode())

    def original(self, fail_flush=False):
        test = self.entries[1]
        for entry in self.entries[1:]:
            self.objects[attach.pod_path(entry, entry.claim)]['spec']['hostNetwork'] = True
        sessions = attach.cold_sessions(self.root, self.entries, self.lio.lio, grouped=True)
        fsync = os.fsync
        def flush(fd):
            if hasattr(self, 'writer') and not self.writer.device.closed and fd == self.writer.device.fileno():
                self.events.append('flush')
                if fail_flush:
                    raise OSError('device flush failed')
            fsync(fd)
        def reboot(_):
            if hasattr(self, 'iqn') and not self.failed:
                if self.node_obj['status']['nodeInfo']['bootID'] == self.before:
                    self.recover('seal')
                    for t in self.tickets:
                        del self.objects[f'/api/v1/namespaces/{t.namespace}/pods/' + m.SCOPE[t.namespace][1]]
                        self.objects[t.path]['metadata']['deletionTimestamp'] = 'now'
                    self.node_obj['status']['nodeInfo']['bootID'] = self.fresh
                    self.events.append('boot')
                else:
                    self.assertEqual(self.events[-1], 'boot')
                    (self.root / 'info').write_text('No active iSCSI Session for Initiator Endpoint: ' + self.iqn)
                    self.events.append('disconnect')
        with redirect_stdout(self.logs), patch.object(os, 'fsync', flush), patch.object(attach.time, 'sleep', reboot), \
                self.assertRaisesRegex(RuntimeError, 'reconcile failed'), m.lock(self.root / 'attacher.lock'):
            attach.independent(self.api, self.root, self.runtime, self.entries, None, lambda: None, recoveries=sessions, grouped=True)
        self.failed = True
        self.assertIn('Slot failed ' + test.uid, self.logs.getvalue())
        if fail_flush:
            self.assertEqual(self.events[1:], ['boot', 'disconnect', 'flush'])
        else:
            self.assertEqual(self.events[1:5], ['boot', 'disconnect', 'flush', 'revoke'])

    def test_failed_flush(self):
        self.original(fail_flush=True)
        for action in ('finish-maria', 'fence-test', 'rearm'):
            with self.assertRaises(RuntimeError):
                self.recover(action)
        with controller.ledger(self.root) as db:
            self.assertEqual(db.execute('SELECT fenced FROM attachments').fetchall(), [(0,), (0,), (0,)])

    def test_series(self):
        self.original()
        self.assertEqual(self.events[-2:], ['status', 'final'])
        self.assertIn('Fenced and released ' + self.tickets[0].uid, self.logs.getvalue())
        (self.config / 'token').write_bytes(b'expired')
        for action in ('fence-test', 'release-test', 'fence-joyride', 'release-joyride', 'offline', 'rearm'):
            self.recover(action)
        self.assertEqual(self.exchange.call_count, 7)
        self.assertEqual(self.events.count('flush'), 1)
        self.assertEqual(self.events.count('final'), 3)
        self.assertNotIn('cold-start', os.listdir(self.runtime))
        self.assertEqual((self.runtime / self.pins[0].volume / 'peer.kite').read_bytes(), self.keys['peer.kite'])
        # Fresh TEST only. Keep the other two slots parked until separate gates.
        old = self.tickets[1]
        name = old.claim
        new_pod, new_va = uid(), uid()
        pod_path = attach.pod_path(self.entries[1], name)
        self.objects[pod_path] = dict(metadata=dict(uid=new_pod, namespace='test', name=name),
            status=dict(phase='Pending'), spec=dict(nodeName='kite', volumes=[dict(persistentVolumeClaim=dict(claimName=name))]))
        obj: dict = dict(metadata=dict(uid=new_va, name=old.name, resourceVersion='1'),
                   spec=dict(nodeName='kite', attacher=old.driver, source=dict(persistentVolumeName=old.volume)), status={})
        self.objects[old.path] = obj
        self.objects[old.collection]['items'].append(obj)
        def drain(_):
            grant, secret = attach.grouped_session(replace(self.pins[1], pod_uid=new_pod), self.keys['peer.kite'],
                new_va, [replace(p, pod_uid='receipt') for p in self.pins])
            self.assertEqual(grant.accept(secret, bytes.fromhex(obj['status']['attachmentMetadata']['receipt']))[0], new_va)
            with self.assertRaises(ValueError):
                grant.accept(secret, old.receipt)
            self.assertEqual(len(self.kernel.storage_objects), 1)
            obj['metadata']['deletionTimestamp'] = 'now'
            del self.objects[pod_path]
            (self.root / 'info').write_text('No active iSCSI Session for Initiator Endpoint: ' + self.iqn)
            (self.runtime / 'drain').write_bytes(b'1')
        with patch.object(attach.time, 'sleep', drain), patch.object(attach.os.path, 'ismount', return_value=True):
            attach.run(self.config, self.root, self.runtime)
            with self.assertRaises(FileExistsError):
                attach.run(self.config, self.root, self.runtime)
        self.assertTrue((self.runtime / 'started').is_file())
        self.assertNotIn(old.path, self.objects)

    def test_lost_status(self):
        self.original()
        self.recover('fence-test')
        self.lose = 'status'
        with self.assertRaises(TimeoutError):
            self.recover('release-test')
        self.recover('release-test')
        self.assertEqual(self.events.count('status'), 2)

    def test_lost_final_patch(self):
        self.original()
        self.recover('fence-test')
        self.lose = 'final'
        with self.assertRaises(TimeoutError):
            self.recover('release-test')
        self.recover('release-test')
        self.assertEqual(self.events.count('final'), 2)
        self.recover('fence-joyride')

    def test_maria_partial(self):
        self.lose = 'status'
        self.original()
        with self.assertRaises(RuntimeError):
            self.recover('fence-test')
        self.recover('finish-maria')
        self.recover('fence-test')

    def test_failed_probe_and_changed_boot(self):
        self.original()
        with patch.object(self.lio, 'backstore', side_effect=BlockingIOError), self.assertRaises(BlockingIOError):
            self.recover('fence-test')
        with controller.ledger(self.root) as db:
            self.assertEqual(db.execute('SELECT fenced FROM attachments').fetchall(), [(0,), (0,)])
        with patch.object(self, 'fresh', self.before), self.assertRaises(RuntimeError):
            self.recover('fence-test')
        with patch.object(self, 'fresh', uid()), self.assertRaises(RuntimeError):
            self.recover('fence-test')
        self.recover('fence-test')
        with self.assertRaises(RuntimeError):
            self.recover('fence-test')

    def test_maria_lost_final(self):
        self.lose = 'final'
        self.original()
        self.recover('finish-maria')
        self.assertEqual(self.events.count('final'), 1)
        self.recover('fence-test')

    def test_interrupted_rename(self):
        self.original()
        for action in ('fence-test', 'release-test', 'fence-joyride', 'release-joyride'):
            self.recover(action)
        rename = Path.rename
        def interrupt(path, dest):
            if dest == self.runtime:
                raise InterruptedError
            return rename(path, dest)
        with patch.object(Path, 'rename', interrupt), self.assertRaises(InterruptedError):
            self.recover('rearm')
        self.assertFalse(self.runtime.exists())
        self.recover('rearm')
        self.assertFalse((self.runtime / 'started').exists())

    def test_no_forgetting_replacement(self):
        self.original()
        self.recover('fence-test')
        test = self.tickets[1]
        replacement = deepcopy(self.objects[test.path])
        replacement['metadata']['uid'] = uid()
        self.lose = 'final'
        with self.assertRaises(TimeoutError):
            self.recover('release-test')
        self.objects[test.path] = replacement
        self.objects[test.collection]['items'].append(replacement)
        with self.assertRaises(RuntimeError):
            self.recover('release-test')
        with controller.ledger(self.root) as db:
            self.assertEqual(db.execute('SELECT fenced FROM attachments WHERE claim=?', (test.claim_uid,)).fetchone(), (1,))

    def test_token_failure(self):
        self.original()
        prior = (self.config / 'token').read_bytes()
        self.exchange.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.recover('fence-test')
        self.assertEqual((self.config / 'token').read_bytes(), prior)
        self.assertEqual(self.events.count('final'), 1)

    def test_list_identity(self):
        self.original()
        t = self.tickets[1]
        listing = self.objects[t.collection]
        for obj, field, value in [(listing, 'kind', 'List'), (listing, 'apiVersion', 'storage.k8s.io/v2'),
                                  (self.objects[t.path], 'kind', 'Other'), (self.objects[t.path], 'apiVersion', 'v1')]:
            with self.subTest(field=field), patch.dict(obj, {field: value}), self.assertRaises(RuntimeError):
                self.recover('fence-test')
        altered = deepcopy(listing['items'])
        for item in altered:
            item['metadata']['resourceVersion'] = '777'
        with patch.dict(listing, items=altered), self.assertRaises(RuntimeError):
            self.recover('fence-test')

    def test_refuse(self):
        self.original()
        test = self.tickets[1]
        va = self.objects[test.path]
        for action in ('rearm', 'offline', 'release-test', 'fence-joyride', 'fence-default'):
            with self.subTest(action=action), self.assertRaises(RuntimeError):
                self.recover(action)
        for obj, key, value in [(self.spec, 'previous', uid()), (self.spec, 'worker', 'd'*32),
                                (self.spec['claims'][test.claim_uid], 'namespace', 'joyride'),
                                (va['metadata'], 'uid', uid()), (va['metadata'], 'finalizers', []),
                                (va['metadata'], 'deletionTimestamp', None), (va['status'], 'attached', False),
                                (va['status'], 'attachmentMetadata', {}), (va['spec'], 'nodeName', 'eagle'),
                                (self.node_obj['status']['nodeInfo'], 'bootID', self.before)]:
            with self.subTest(key=key), patch.dict(obj, {key: value}), self.assertRaises(RuntimeError):
                self.recover('fence-test')
        with patch.object(m, 'pods', return_value=[dict(metadata=dict(namespace='test', uid=uid()),
                spec=dict(volumes=[dict(persistentVolumeClaim=dict(claimName=test.claim))]))]), self.assertRaises(RuntimeError):
            self.recover('fence-test')
        with patch.object(self.kernel, 'sessions', [1]), self.assertRaises(RuntimeError):
            self.recover('fence-test')
        with m.lock(self.root / 'attacher.lock'), self.assertRaises(BlockingIOError):
            self.recover('fence-test')
        self.objects[test.collection]['items'].append(deepcopy(va))
        with self.assertRaises(ValueError):
            self.recover('fence-test')
        self.assertEqual(self.events.count('final'), 1)


if __name__ == '__main__':
    unittest.main()
