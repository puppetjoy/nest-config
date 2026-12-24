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
        pod = self.pods[0]
        cid = 'a' * 64
        pod['spec'].update(containers=[dict(name='mariadb')], terminationGracePeriodSeconds=30)
        pod['status'] = dict(containerStatuses=[dict(name='mariadb', ready=True, restartCount=2, imageID='image',
                                                     containerID='cri-o://' + cid,
                                                     state=dict(running=dict(startedAt='2026-01-01T00:00:00Z')))])
        key = pod['metadata']['uid']
        before: dict = dict(id=cid, labels={'io.kubernetes.pod.uid': key}, metadata=dict(name='mariadb', attempt=2),
                      state='CONTAINER_RUNNING', startedAt='2026-01-01T00:00:00.777777777Z', boot=self.pins['kite'],
                      observed=w.nanos('2026-01-02T00:00:00Z'), file=[11, 2], offset=100,
                      logPath='/var/log/pods/db0_db0_' + key + '/mariadb/2.log')
        rehearsal = dict(imageID='image', worst_ms=12000)
        metrics = '0\n0\nInnodb_buffer_pool_pages_dirty\t0\n1\n'
        w.prescale(self.pins, pod, before, rehearsal, metrics)
        for bad in (dict(worst_ms=15001), dict(imageID='other')):
            self.assertRaises(ValueError, w.prescale, self.pins, pod, before, dict(rehearsal, **bad), metrics)
        self.assertRaises(ValueError, w.prescale, self.pins, pod, before, rehearsal, metrics.replace('\t0', '\t1'))
        for bad in (dict(id='f' * 64), dict(boot=uid()), dict(startedAt='2025-12-31T23:59:59Z')):
            self.assertRaises(ValueError, w.prescale, self.pins, pod, dict(before, **bad), rehearsal, metrics)
        pod['spec']['terminationGracePeriodSeconds'] = 10
        self.assertRaises(ValueError, w.prescale, self.pins, pod, before, rehearsal, metrics)
        log = ''.join(f'2026-01-02T00:00:0{i}.000000001Z stderr F {marker}\n' for i, marker in enumerate(
            ['Normal shutdown', 'InnoDB: Shutdown completed', 'mariadbd: Shutdown complete'], 1))
        status = dict(before, state='CONTAINER_EXITED', exitCode=0, reason='Completed', log=log, offset=100 + len(log),
                      finishedAt='2026-01-02T00:00:04Z', observed=before['observed'] + 30 * w.NS)
        w.shutdown(self.pins, before, status)
        # MariaDB 12.3 emits the checkpoint without an InnoDB prefix.
        checkpoint = '2026-01-02  0:00:02 0 [Note] Shutdown completed; log sequence number 149572101; transaction id 27'
        current = log.replace('InnoDB: Shutdown completed', checkpoint)
        w.shutdown(self.pins, before, dict(status, log=current, offset=100 + len(current)))
        for bad in (current.replace('149572101', ''), current.replace('id 27', 'id ?'),
                    current.replace('[Note]', '[Warning]'), current.replace('id 27', 'id 27 incomplete'),
                    current.replace('2026-01-02T', '2001-01-02T'), current + current.splitlines(True)[1],
                    current.replace(checkpoint, 'Shutdown completed')):
            self.assertRaises(ValueError, w.shutdown, self.pins, before, dict(status, log=bad, offset=100 + len(bad)))
        for bad in (dict(exitCode=137), dict(reason='OOMKilled'), dict(id='b' * 64), dict(state='CONTAINER_RUNNING'),
                    dict(boot=uid()), dict(startedAt='2026-01-01T00:00:00Z'), dict(file=[11, 3]),
                    dict(metadata=dict(name='mariadb', attempt=3), logPath=before['logPath'].replace('2.log', '3.log')),
                    dict(finishedAt='2026-01-02T00:00:03Z'), dict(finishedAt='2026-01-02T00:00:26Z')):
            self.assertRaises(ValueError, w.shutdown, self.pins, before, dict(status, **bad))
        for bad in ('', 'Shutdown complete', log.replace('2026', '2001'), log.replace('01.', '03.'),
                    log.replace(' stderr F ', ' stderr P '), log.replace('Normal', '[ERROR] Normal'),
                    log.replace('Normal', 'ready for connections Normal')):
            self.assertRaises(ValueError, w.shutdown, self.pins, before, dict(status, log=bad, offset=100 + len(bad)))

    def test_exit_trace(self):
        processes = dict(publisher=10, unshare=11, broker=12, daemon=13)
        trace = ''.join(f'1.231: sched_process_exit: comm=worker pid={pid} prio=120\n' for pid in processes.values())
        stats = 'overrun: 0\ncommit overrun: 0\ndropped events: 0\n'
        w.exits(processes, trace, 'Registered kite', stats)
        for lost in ('', stats.replace('overrun: 0', 'overrun: 1')):
            self.assertRaises(ValueError, w.exits, processes, trace, 'Registered kite', lost)
        for pid in (11, 12, 13):
            kill = f'1.120: signal_generate: sig=9 errno=0 code=0 comm=worker pid={pid} grp=1 res=0\n'
            self.assertRaises(ValueError, w.exits, processes, kill + trace, 'Registered kite', stats)
        for bad in ('', trace + trace, trace + 'LOST EVENTS', trace.replace('pid=11', 'pid=23')):
            self.assertRaises(ValueError, w.exits, processes, bad, 'Registered kite', stats)
        for bad in ('', 'Registered kite\nTimeoutExpired', 'Registered kite\nKilling process', 'Registered kite\nwatchdog timeout'):
            self.assertRaises(ValueError, w.exits, processes, trace, bad, stats)

    def test_watchdog(self):
        manager = 'RuntimeWatchdogUSec=0\nRebootWatchdogUSec=0\nKExecWatchdogUSec=0'
        unit = 'JobTimeoutAction=none\nJobTimeoutUSec=infinity\nJobRunningTimeoutUSec=infinity\nFailureAction=none\nLoadState=loaded'
        with patch.object(Path, 'iterdir', return_value=[]), patch.object(w, 'run', side_effect=[manager] + [unit] * 4):
            w.watchdog()
        for responses in ([manager.replace('RebootWatchdogUSec=0', 'RebootWatchdogUSec=10min')],
                          [manager, unit.replace('none', 'reboot-force')], [manager, unit.replace('infinity', '10min')]):
            with patch.object(w, 'run', side_effect=responses):
                self.assertRaises(ValueError, w.watchdog)

    def test_task_namespace(self):
        with tempfile.TemporaryDirectory(dir='.') as tmp:
            task = Path(tmp) / 'task/23'
            (task / 'ns').mkdir(parents=True)
            (task / 'fd').mkdir()
            (task / 'ns/mnt').symlink_to('mnt:[33]')
            for name in ('cwd', 'root', 'exe'):
                (task / name).symlink_to('.')
            (task / 'status').write_text('State: S')
            (task / 'maps').write_text('')
            (task / 'mountinfo').write_text('1 2 0:55 / / rw')
            self.assertEqual(list(w.task_scan(task, {'8:16'})), ['mnt:[33]'])
            for name, content in [('status', 'State: D'), ('maps', '0-1 r-x 0 08:10 1'), ('mountinfo', '1 2 8:16 / / rw')]:
                (task / name).write_text(content)
                with self.assertRaises(ValueError):
                    list(w.task_scan(task, {'8:16'}))
                (task / name).write_text('State: S' if name == 'status' else '')

    def test_node(self):
        fresh = self.after['boot']
        node: dict = dict(metadata=dict(name='kite'), spec=dict(unschedulable=True),
                    status=dict(nodeInfo=dict(bootID=fresh), conditions=[dict(type='Ready', status='True')]))
        w.node_boot(node, fresh)
        self.assertRaises(ValueError, w.node_boot, node, uid())
        node['status']['volumesInUse'] = ['old']
        self.assertRaises(ValueError, w.node_boot, node, fresh)

    def test_hold_and_release(self):
        fresh = self.after['boot']
        w.verify(self.pins, 'held', self.before, self.after, fresh)
        for key, value in dict(boot=self.before['boot'], disabled=None, live=True, state='active', aliases=True,
                               used=self.before['used'][1:], hashes={'peer': 'B'}, rows=[], iscsi=['FREE'],
                               sessions={'stale': True}, disks=['sda'], mounts=['mount']).items():
            with self.subTest(key=key):
                self.assertRaises(ValueError, w.verify, self.pins, 'held', self.before, dict(self.after, **{key: value}), fresh)
        active = dict(self.after, disabled=None, live=True, state='active', saved=self.after['boot'], invocation='new')
        w.verify(self.pins, 'restored', self.before, active, fresh)
        self.assertRaises(ValueError, w.verify, self.pins, 'restored', self.before, active, uid())
        w.verify(self.pins, 'active', self.before, dict(active, pending=fresh), fresh)
        self.assertRaises(ValueError, w.verify, self.pins, 'active', self.before, active, fresh)
        self.assertRaises(ValueError, w.verify, self.pins, 'restored', self.before, dict(active, invocation=self.pins['worker']), fresh)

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

    def test_interrupted_stage(self):
        native = runpy.run_path(str(SRC / 'eyrie-block-boot'))
        retained = runpy.run_path(str(SRC / 'eyrie-publish'))['retained']
        original = Path.lstat
        fresh = self.after['boot']

        def owned(path):
            info = list(original(path))
            info[4] = 0
            return os.stat_result(info)

        for stop in ('boot.new', 'stale', 'rename', 'start', 'verified'):
            with self.subTest(stop=stop), tempfile.TemporaryDirectory(dir='.') as tmp:
                store, live = Path(tmp) / 'store', Path(tmp) / 'live'
                store.mkdir(mode=0o700)
                for key, value in {'boot': self.pins['kite'], 'disabled': self.pins['kite'], 'peer': 'p' * 32,
                                   'publication.json': json.dumps(self.rows), 'sessions': 'until-drain',
                                   'production-series': self.pins['series']}.items():
                    native['put'](store / key, value.encode())
                    (store / key).chmod(0o600)
                for spent in self.before['used']:
                    (store / ('used-' + spent)).touch(mode=0o600)

                def put(path, data):
                    native['put'](path, data)
                    path.chmod(0o600)
                    if path.name == stop:
                        raise OSError('interrupted write')

                def stale():
                    if stop == 'stale':
                        raise OSError('partial registrar cleanup')

                with patch.object(w, 'STORE', store), patch.object(w, 'LIVE', live), patch.object(Path, 'lstat', owned), \
                        patch.dict(retained.__globals__, INPUT=live, RETAINED=store):
                    ops = dict(native, put=put, stale=stale)
                    if stop in ('boot.new', 'stale', 'rename'):
                        with self.assertRaises(OSError):
                            if stop == 'rename':
                                with patch.object(Path, 'rename', side_effect=OSError('interrupted rename')):
                                    w.stage_inputs(ops, fresh)
                            else:
                                w.stage_inputs(ops, fresh)
                        self.assertFalse(live.exists())
                    else:
                        w.stage_inputs(ops, fresh)
                        self.assertTrue(live.exists())
                        self.assertRaises(ValueError, retained)
                        (store / 'disabled').unlink()
                        self.assertTrue(retained())
                    self.assertEqual((store / 'boot').read_text(), self.pins['kite'] if stop == 'boot.new' else fresh)
                    self.assertEqual((store / 'disabled.pending').read_text(), fresh)
                    self.assertRaises(ValueError, native['check'], store, 'kite', True)
                    if stop == 'verified':
                        (store / 'disabled.pending').unlink()
                        self.assertEqual(native['check'](store, 'kite', True), self.pins['series'].encode())
                    self.assertEqual(sorted(p.name[5:] for p in store.glob('used-*')), sorted(self.before['used']))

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