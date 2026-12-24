#!/usr/bin/env python3
"""Offline: no Kubernetes, device, systemd or host operations."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch
import uuid

import worker_maintenance as w

SRC = Path(__file__).resolve().parents[2] / 'files/scripts'
sys.path.insert(0, str(SRC))


def uid():
    return str(uuid.uuid4())


class Worker(unittest.TestCase):
    before: dict
    after: dict
    pins: dict

    def setUp(self):
        self.claims = {}
        self.pods = []
        self.va = []
        self.rows = []
        sessions = {}
        for i, key in enumerate(sorted(uid() for _ in range(3))):
            name = 'db' + str(i)
            ticket = uid()
            c = self.claims[key] = dict(attachment=ticket, guid=str(i + 1), mib=8192, pod=uid(), pv=uid(),
                                        sid=i, namespace=name, name=name, claim=name, state='FREE' if i else 'LOGGED_IN')
            sessions['session' + str(i)] = ['iqn.2026-12.me.joyfullee:dc179:pvc-' + key, c['state']]
            self.rows.append(dict(node='kite', claim_uid=key, pod_uid='receipt', pv_uid=c['pv'], guid=c['guid'], mib=8192))
            self.pods.append(dict(metadata=dict(uid=c['pod'], name=name, namespace=name),
                                  spec=dict(nodeName='kite', volumes=[dict(persistentVolumeClaim=dict(claimName=name))])))
            volume = 'pvc-' + key
            va = 'csi-' + hashlib.sha256((volume + w.DRIVER + 'kite').encode()).hexdigest()
            self.va.append(dict(metadata=dict(uid=ticket, name=va, finalizers=[w.DRIVER + '/fence']),
                                spec=dict(nodeName='kite', attacher=w.DRIVER, source=dict(persistentVolumeName=volume)),
                                status=dict(attached=True, attachmentMetadata=dict(receipt=(ticket.encode() + bytes(32)).hex()))))
        self.pins = dict(kite=uid(), worker=uuid.uuid4().hex, series=uuid.uuid4().hex, claims=self.claims)
        self.before = dict(host='kite', boot=self.pins['kite'], saved=self.pins['kite'], invocation=self.pins['worker'],
                           series=self.pins['series'], live=True, state='active', disabled=None, rows=self.rows,
                           sessions=sessions, used=[uid()] + [c['attachment'] for c in self.claims.values()], hashes={'peer': 'A'})
        self.after = deepcopy(dict(self.before, boot=uid(), disabled=self.before['boot'], live=False, state='inactive',
                                   invocation='', iscsi=[], disks=[], sessions={}, mounts=[], aliases=False))

    def test_no_csi_ack_needed_but_only_original_deleting_uids(self):
        other = dict(metadata=dict(namespace='other', uid=uid(), name='job', resourceVersion='5'),
                     spec=dict(nodeName='kite'), status=dict(phase='Running'))
        self.assertEqual(len(w.pods(self.pins, self.pods + [other], 'plan')), 1)
        self.assertRaises(ValueError, w.pods, self.pins, self.pods, 'drained')
        for pod in self.pods:
            pod['metadata']['deletionTimestamp'] = '2026-01-01T00:00:00Z'
        self.assertEqual(w.pods(self.pins, self.pods, 'drained'), [])
        self.assertRaises(ValueError, w.pods, self.pins, self.pods + [other], 'drained')
        self.assertRaises(ValueError, w.pods, self.pins, self.pods, 'clean')
        self.assertEqual(w.pods(self.pins, [], 'clean'), [])
        self.pods[0]['metadata']['uid'] = uid()
        self.pods[0]['spec']['nodeName'] = 'eagle'
        self.assertRaises(ValueError, w.pods, self.pins, self.pods, 'drained')

    def test_attachment_binding(self):
        w.attachments(self.pins, self.va)
        self.assertRaises(ValueError, w.attachments, self.pins, self.va[:-1])
        a, b, _ = self.claims.values()
        a['attachment'], b['attachment'] = b['attachment'], a['attachment']
        self.assertRaises(ValueError, w.attachments, self.pins, self.va)

    def test_shutdown(self):
        status = dict(id='id', labels={'io.kubernetes.pod.uid': self.pods[0]['metadata']['uid']},
                      metadata=dict(name='mariadb'), state='CONTAINER_EXITED', exitCode=0, reason='Completed',
                      startedAt='1', finishedAt='2')
        log = 'Normal shutdown\nInnoDB: Shutdown completed\nmariadbd: Shutdown complete'
        w.shutdown(self.pins, 'id', status, log)
        for bad in (dict(exitCode=137), dict(reason='OOMKilled'), dict(id='other'), dict(state='CONTAINER_RUNNING')):
            self.assertRaises(ValueError, w.shutdown, self.pins, 'id', dict(status, **bad), log)
        for bad in ('', 'Shutdown complete', log + '\n[ERROR] write', log + ' ready for connections'):
            self.assertRaises(ValueError, w.shutdown, self.pins, 'id', status, bad)

    def test_hold_and_release(self):
        w.verify(self.pins, 'held', self.before, self.after)
        for key, value in dict(boot=self.before['boot'], disabled=None, live=True, state='active', aliases=True,
                               used=self.before['used'][1:], hashes={'peer': 'B'}, rows=[], iscsi=['FREE'],
                               sessions={'stale': True}, disks=['sda'], mounts=['mount']).items():
            with self.subTest(key=key):
                self.assertRaises(ValueError, w.verify, self.pins, 'held', self.before, dict(self.after, **{key: value}))
        active = dict(self.after, disabled=None, live=True, state='active', saved=self.after['boot'], invocation='new')
        w.verify(self.pins, 'restored', self.before, active)
        self.assertRaises(ValueError, w.verify, self.pins, 'restored', self.before, dict(active, invocation=self.pins['worker']))

    def test_eagle_unchanged(self):
        eagle = dict(self.after, host='eagle', live=True, state='active', invocation='eagle', disabled=None,
                     saved=self.after['boot'], rows=[dict(row, node='eagle') for row in self.rows])
        w.verify(self.pins, 'held', eagle, eagle)
        self.assertRaises(ValueError, w.verify, self.pins, 'held', eagle, dict(eagle, used=[]))

    def test_cleanup_only(self):
        boot = self.after['boot']
        routes = w.routes(self.pins, self.before, self.after, boot)
        self.assertEqual(len(routes), 3)
        for volume, guid, env in routes:
            c = self.claims[volume[4:]]
            self.assertEqual((guid, env['admittedPod'], env['access']), (c['guid'], c['pod'], 'ro'))
            self.assertNotIn('resumePod', env)
        for bad in (dict(live=True), dict(disabled=None), dict(host='eagle'), dict(boot=uid()),
                    dict(disks=['sda']), dict(mounts=['old']), dict(used=[])):
            self.assertRaises(ValueError, w.routes, self.pins, self.before, dict(self.after, **bad), boot)

    def test_endpoint_can_only_deny(self):
        # Exercise real pipe and socket lifecycle against a protocol fixture, not a CSI server.
        program = """import socket, sys, os, time
os.umask(0o077)
s = socket.socket(socket.AF_UNIX)
s.bind(sys.argv[1])
if sys.stdin.buffer.read() != b'deny\\n':
    sys.exit(2)
print('ready', flush=True)
time.sleep(20)
"""
        original = Path.lstat

        def owned(path):
            info = list(original(path))
            info[4] = 0
            return os.stat_result(info)

        with tempfile.TemporaryDirectory(dir='.') as tmp:
            path = Path(tmp) / 'test.sock'
            with patch.object(Path, 'lstat', owned):
                with w.endpoint(sys.executable, ['-IBc', program, str(path)], {}, path, b'ready\n') as child:
                    self.assertIsNone(child.poll())
                    self.assertTrue(child.stdin is not None and child.stdin.closed)
                self.assertFalse(path.exists())
                self.assertEqual(child.returncode, -15)

    def test_original_cycles_join_on_failed_ack_not_before_last_request(self):
        # Exercise the real thread pool join. Production of all unpublish
        # requests and ordinary kernel unmount are external preconditions.
        from contextlib import chdir, nullcontext
        from threading import Barrier, Event, Thread
        from types import SimpleNamespace
        from unittest.mock import Mock
        cycles = runpy.run_path(str(SRC / 'eyrie-publish'))['cycles']
        pins = [SimpleNamespace(volume=key, route=Mock()) for key in self.claims]
        process = SimpleNamespace(stdout=None, poll=lambda: None)
        entered = Barrier(4, timeout=5)
        last = Event()
        first = Event()
        failures = []

        def finish(child, pin, *args, **kwargs):
            entered.wait()
            if pin is pins[0]:
                last.wait(5)
            else:
                first.set()
            raise ValueError('no ACK')

        def supervise():
            try:
                cycles(pins, process, process, process)
            except ValueError as error:
                failures.append(str(error))

        with tempfile.TemporaryDirectory(dir='.') as tmp, chdir(tmp), \
                patch.dict(cycles.__globals__, worker_pins=lambda _: pins, draining=lambda _: False,
                           _frontend=lambda *a, **kw: nullcontext(process), finish_publication=finish), \
                patch('select.select', return_value=([None], [], [])):
            thread = Thread(target=supervise)
            thread.start()
            try:
                entered.wait()
                self.assertTrue(first.wait(5))
                self.assertTrue(thread.is_alive())
            finally:
                last.set()
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(failures, ['no ACK'])
            self.assertTrue(Path('failed').exists())

    def test_original_restore_and_spent_marker(self):
        # Real boot, check, retained and consume functions; substitute only host boundaries and ownership.
        boot = runpy.run_path(str(SRC / 'eyrie-block-boot'))['main']
        consume = runpy.run_path(str(SRC / 'eyrie-publish'))['consume']
        old_stat = Path.lstat

        def owned(path):
            info = list(old_stat(path))
            info[4] = 0
            return os.stat_result(info)

        with tempfile.TemporaryDirectory(dir='.') as tmp:
            root = Path(tmp)
            store, live, current = root / 'store', root / 'live', root / 'boot'
            store.mkdir(mode=0o700)
            current.write_text(self.after['boot'])
            for name, value in {'boot': self.pins['kite'], 'peer': 'p' * 32, 'publication.json': json.dumps(self.rows),
                                'sessions': 'until-drain', 'production-series': self.pins['series']}.items():
                (store / name).write_text(value)
                (store / name).chmod(0o600)
            for spent in self.before['used']:
                (store / ('used-' + spent)).touch(mode=0o600)
            outputs = ['tmpfs', 'dataset', 'kite/crypt\navailable', 'inactive']
            original = Path.iterdir

            def entries(path):
                return iter(()) if str(path) == '/sys/class/iscsi_session' else original(path)

            mask = os.umask(0o077)
            self.addCleanup(os.umask, mask)
            with patch.dict(boot.__globals__, STORE=store, LIVE=live, BOOT=current, LIB=root,
                            run=lambda *args: outputs.pop(0), stale=lambda: None), \
                    patch.dict(consume.__globals__, INPUT=live, RETAINED=store), \
                    patch.object(Path, 'lstat', owned), patch.object(Path, 'iterdir', entries), \
                    patch('socket.gethostname', return_value='kite'), patch('os.geteuid', return_value=0), \
                    patch('subprocess.run'), patch('fcntl.flock'):
                boot('restore')
                self.assertEqual((store / 'boot').read_text(), self.after['boot'])
                for spent in self.before['used']:
                    self.assertRaises(FileExistsError, consume, spent)
                fresh = uid()
                consume(fresh)
                self.assertTrue((store / ('used-' + fresh)).is_file())
                self.assertRaises(FileExistsError, consume, fresh)


if __name__ == '__main__':
    unittest.main()
