"""Run only via check_cleanup.sh, in a fresh user, network, PID, UTS and mount namespace."""
from contextlib import ExitStack, contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
import runpy
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from unittest.mock import patch
import uuid

LIB = Path('/usr/local/lib/eyrie-worker')
if (not __debug__ or os.getpid() != 1 or not sys.flags.isolated or os.uname().nodename != 'kite'
        or Path(__file__).parent != LIB or not Path('/run/disposable-roost-root').is_file()
        or Path('/proc/self/uid_map').read_text().split()[1] == '0'):
    raise SystemExit('requires disposable root')
os.umask(0o077)
sys.path.insert(0, str(LIB))
import check_worker_maintenance as fixture
import worker_maintenance as worker
from importlib import import_module

block = import_module('eyrie_block')
broker = import_module('eyrie_broker')
daemon = import_module('eyrie_daemon')
session = import_module('eyrie_session')

pub = runpy.run_path(str(LIB / 'eyrie-publish'))
mode, = sys.argv[1:]
case = fixture.Worker()
case.setUp()
pins = [block.Publication(**row) for row in case.rows]
kube = Path('/var/lib/kubelet')
for sub in ('plugins', 'plugins_registry'):
    (kube / sub).mkdir(parents=True)
reg = pub['REGISTRY'] / pub['NAME']
rows = []
paths = []
for pin in pins:
    claim = case.claims[pin.claim_uid]
    rows.append(dict(Pod=claim['pod'], Volume=pin.volume, Guid=pin.guid))
    path = kube / 'pods' / claim['pod'] / 'volumes/kubernetes.io~csi' / pin.volume
    path.mkdir(parents=True)
    paths.append(path)
    (path / 'vol_data.json').write_text(json.dumps(dict(specVolID=pin.volume, volumeHandle=pin.volume,
                                                        driverName=worker.DRIVER, volumeLifecycleMode='Persistent')))


def wait(predicate):
    end = time.monotonic() + 10
    while not predicate():
        if time.monotonic() > end:
            raise TimeoutError(predicate)
        time.sleep(.01)


def probe():
    wait(reg.is_socket)
    return subprocess.Popen([LIB / 'probe', '-test.v', '-test.timeout=25s', '-test.run=^TestRoostCleanup$'],
                            env=dict(CASE=mode, ROWS=json.dumps(rows), TMPDIR='/tmp'))


def cleanup():
    # No secret, receipt, resume state, grant service or device in this root.
    if mode == 'retry':
        (paths[1] / 'mount').mkdir()  # also cover a remaining empty stub
    errors = []

    def serve():
        try:
            with patch.object(worker, 'snapshot', return_value=case.after):
                worker.cleanup(case.pins, case.before, case.after['boot'])
        except Exception as error:
            errors.append(error)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    wait(lambda: reg.is_socket() or errors)
    if errors:
        raise errors[0]
    result = probe().wait(timeout=30)
    thread.join(12)
    assert not thread.is_alive() and not reg.exists() and result == 0, errors
    if mode == 'deny':
        error, = errors
        assert isinstance(error, ValueError) and 'unexpected publication' in str(error), errors
        assert all(p.exists() for p in paths)
    else:
        assert not errors and not any(p.exists() for p in paths), errors
        assert not pub['ROOT'].exists()
    print('PASS', mode)


if mode in ('retry', 'deny'):
    cleanup()
    sys.exit(0)
# Exercise the installed selector, thread pool, grant protocol and finalizers.
# Only kernel, network, daemon process and broker process boundaries are simulated.
from types import SimpleNamespace
import traceback

root = pub['ROOT']
inputs = pub['INPUT']
aliases = pub['DEVICE']
for directory in (root, inputs, aliases, session.SESSIONS, session.CONNECTIONS):
    directory.mkdir(parents=True)
os.chdir(root)
peer = os.urandom(32)
(inputs / 'peer').write_bytes(peer)
(inputs / 'sessions').write_text('until-drain')
(inputs / 'publication.json').write_text(json.dumps(case.rows))
for pin, row in zip(pins, rows):
    uid = case.claims[pin.claim_uid]['attachment']
    grant, secret = block.grouped_session(replace(pin, pod_uid=row['Pod']), peer, uid, pins)
    row['Receipt'] = grant._derive(secret, uid)[0].hex()

mounted = {}
log = []
escalation = []
blocked = threading.Event()
resume = threading.Event()
ended = threading.Event()
errors = []
real_stat = Path.lstat
real_fstat = os.fstat


def fstat(fd):
    st = real_fstat(fd)
    if stat.S_ISREG(st.st_mode) and Path(os.readlink(f'/proc/self/fd/{fd}')).parent == aliases:
        return SimpleNamespace(st_rdev=st.st_dev, st_ino=st.st_ino, st_mode=st.st_mode)
    return st

real_read = Path.read_text
real_popen = subprocess.Popen
real_ioctl = broker.fcntl.ioctl


def sysfs(i):
    return session.SESSIONS / f'session{i}'


def command(args, **kwargs):
    if args[0] == 'nsenter':
        assert args[2] == 'iscsiadm'
        i = [p.target for p in pins].index(args[args.index('-T') + 1])
        if args[-1] == '--login':
            d = sysfs(i)
            d.mkdir()
            (d / 'targetname').write_text(pins[i].target)
            (d / 'state').write_text('LOGGED_IN')
            conn = session.CONNECTIONS / f'connection{i}:0'
            conn.mkdir()
            for name, value in dict(address='172.22.4.3', port='42460', header_digest='CRC32C', data_digest='CRC32C').items():
                (conn / name).write_text(value)
            (d / 'diskseq').write_text(str(i))
        else:
            assert args[-2:] == ['-o', 'new'], 'unexpected logout or delete'
    elif args[0] == 'mount':
        path = args[-1]
        assert args[:-2] == ['mount', '-n', '-i', '--no-canonicalize', '-t', 'ext4', '-o', 'rw,nodev,nosuid']
        assert args[-2] == aliases / path.parent.name and path not in mounted
        dev = path.stat().st_dev
        mounted[path] = f'7 1 {os.major(dev)}:{os.minor(dev)} / {path} rw,nodev,nosuid - ext4 private rw'
    elif args[0] == 'umount':
        path = args[-1]
        assert kwargs['check'] and args == ['umount', '-n', '--no-canonicalize', path]
        del mounted[path]
        log.append(('ordinary-unmount', path.parent.name))
    else:
        assert args[0] == 'udevadm', args


def metadata(path):
    st = real_stat(path)
    if path.parent == aliases:
        return SimpleNamespace(st_mode=stat.S_IFBLK | 0o600, st_uid=0, st_rdev=st.st_dev,
                               st_dev=st.st_dev, st_ino=st.st_ino)
    return st


def read(path, *args, **kwargs):
    if path == Path('/proc/self/mountinfo'):
        return chr(10).join(mounted.values())
    return real_read(path, *args, **kwargs)


@contextmanager
def anchor(grant, window, targets, *, readonly):
    # A private regular file stands in for the pinned block device. No mount or device syscalls.
    path = aliases / grant.volume
    with path.open('xb+') as data:
        data.seek(1128)
        data.write(uuid.UUID(grant.volume[4:]).bytes)
        data.flush()
        try:
            yield data.fileno()
        finally:
            path.unlink()
        session.inventory(targets())


def ioctl(fd, op, arg=0, *args):
    if op == 0x80081272:
        return struct.pack('=Q', pins[0].size)
    if op == 0x125e:
        vol = Path(os.readlink(f'/proc/self/fd/{fd}')).name
        if ('ordinary-unmount', vol) in log:
            i = [p.volume for p in pins].index(vol)
            assert not (paths[i] / 'mount').exists()
            state = (sysfs(i) / 'state').read_text()
            log.append(('disk-' + state, vol))
            if mode == 'stuck' and i == 2:
                blocked.set()
                assert resume.wait(10)
            if state == 'FREE':
                raise OSError('injected failed final disk check')
        return bytes(4)
    return real_ioctl(fd, op, arg, *args)


class Daemon:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def poll(self):
        return None

    def terminate(self):
        log.append('daemon-term')

    def wait(self, timeout):
        assert timeout == 10 and 'daemon-term' in log
        if mode == 'daemon-timeout':
            raise subprocess.TimeoutExpired('daemon', timeout)
        log.append('daemon-exit')
        return 0

    def kill(self):
        escalation.append('daemon')


class BrokerThread(threading.Thread):
    def __init__(self, network):
        super().__init__(daemon=True)
        self.net = os.dup(network)
        self.failure = None
        self.start()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.join(2)
        assert not self.is_alive()

    def run(self):
        try:
            with ExitStack() as stack:
                listeners = {}
                for pin in pins:
                    sock = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET))
                    sock.bind(str(pub['endpoint_for'](pin)))
                    sock.listen(1)
                    listeners[sock] = pin
                broker.serve_ext4_series(listeners, peer, self.net, lambda grant: None, pub['consume'],
                                         lambda: Path('failed').exists() or block.draining(inputs))
        except Exception as exc:
            self.failure = exc
            log.append('broker-exit')
        finally:
            os.close(self.net)

    def poll(self):
        return None if self.is_alive() else 1

    def wait(self, timeout):
        assert timeout == 30
        if mode == 'broker-timeout':
            raise subprocess.TimeoutExpired('broker', timeout)
        self.join(timeout)
        if self.is_alive():
            raise subprocess.TimeoutExpired('unexpected hang', timeout)
        return self.poll()

    def kill(self):
        # Popen.kill after wait is normally a no-op. Inject a still-running
        # process on the timeout branch; never send a real signal here.
        if self.is_alive() or mode == 'broker-timeout':
            escalation.append('broker')


children = []


def spawn(args, **kwargs):
    if args[0] == 'unshare':
        child = BrokerThread(kwargs['pass_fds'][0])
        children.append(child)
        return child
    if args[0] == 'nsenter':
        assert args[2] == 'iscsid'
        return Daemon()
    assert args[0] in (LIB / 'node', LIB / 'registrar', LIB / 'probe')
    return real_popen(args, **kwargs)


def run():
    try:
        with ExitStack() as stack:
            route = stack.enter_context(pub['router'](LIB / 'node', pins, host=True, grouped=True))
            registrar = stack.enter_context(pub['register']())
            pub['grouped'](stack, pins, route, registrar)
    except Exception as error:
        errors.append(error)
    finally:
        ended.set()


# The daemon normally lives in a second network namespace. Supply only that
# identity difference; use real SCM_RIGHTS, frames, sysfs parsing and session unwind.
net_os = SimpleNamespace(fstat=os.fstat, readlink=os.readlink, stat=lambda _: SimpleNamespace(st_ino=-1))
with ExitStack() as stack:
    for obj, name, value in [
        (daemon, 'os', net_os), (daemon, 'configure', lambda *_: lambda pair: None),
        (block.Publication, 'route', lambda *a, **kw: None),
        (session, 'locate', lambda target: sysfs([p.target for p in pins].index(target))),
        (Path, 'is_block_device', lambda path: path.parent == Path('/dev')),
        (os, 'fstat', fstat), (Path, 'read_text', read), (Path, 'lstat', metadata),
        (broker, 'ext4_anchor', anchor), (broker, 'describe', lambda fd, ticket: ticket.bytes + struct.pack('=QQ', os.fstat(fd).st_ino, 1)),
        (broker.fcntl, 'ioctl', ioctl), (subprocess, 'run', command), (subprocess, 'Popen', spawn),
    ]:
        stack.enter_context(patch.object(obj, name, value))
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    wait(lambda: ended.is_set() or all((root / (p.volume + '.' + p.guid + '.sock')).is_socket() for p in pins))
    if errors:
        raise errors[0]
    client = probe()
    wait(lambda: Path('/run/mapped').exists() or client.poll() is not None)
    if client.poll() is not None:
        for failure in [*errors, children[0].failure]:
            if failure:
                traceback.print_exception(failure)
    assert len(mounted) == 3 and len(session.inventory([p.target for p in pins])) == 3, errors
    for i in (1, 2):
        (sysfs(i) / 'state').write_text('FREE')
    (inputs / 'drain').write_text('1')
    Path('/run/drained').touch()
    if mode in ('stuck', 'missing'):
        wait(blocked.is_set if mode == 'stuck' else Path('/run/withheld').exists)
        assert not ended.wait(.3) and children[0].is_alive() and not escalation
        assert len(mounted) == int(mode == 'missing')
        print('STOP', mode, 'join blocked; releasing fixture only')
        resume.set()
        Path('/run/resume').touch()
    assert client.wait(timeout=25) == 0
    assert ended.wait(12)
    thread.join()
    child, = children
    error, = errors
    print('exit:', type(error).__name__, 'broker:', type(child.failure).__name__, 'escalation:', escalation)
    assert not mounted and not reg.exists() and not child.is_alive() and Path('failed').exists()
    assert not any(aliases.iterdir()) and all((p / 'vol_data.json').exists() for p in paths)
    for i, pin in enumerate(pins):
        events = [e[0] for e in log if isinstance(e, tuple) and e[1] == pin.volume]
        assert events == ['ordinary-unmount', 'disk-' + ('FREE' if i else 'LOGGED_IN')], log
    assert 'daemon-term' in log and 'broker-exit' in log
    if mode == 'daemon-timeout':
        assert escalation == ['daemon'] and isinstance(child.failure, subprocess.TimeoutExpired)
    else:
        assert 'daemon-exit' in log and isinstance(child.failure, ValueError), child.failure
        assert 'inventory' in [f.name for f in traceback.extract_tb(child.failure.__traceback__)], child.failure
        if mode == 'broker-timeout':
            assert escalation == ['broker'] and isinstance(error, subprocess.TimeoutExpired)
        else:
            assert not escalation and isinstance(error, ValueError), error
    # Feed synthetic process events derived from the observed timeout branches
    # into the integrated guard when present. This is NOT kernel tracing.
    if exits := getattr(worker, 'exits', None):
        pids = dict(publisher=11, unshare=12, broker=13, daemon=14)
        trace = [f'sched_process_exit: comm=fixture pid={pid}' for pid in pids.values()]
        trace.extend(f'signal_generate: sig=9 pid={pids[name]}' for name in escalation)
        try:
            exits(pids, chr(10).join(trace), 'Registered kite fixture',
                         'overrun: 0\ncommit overrun: 0\ndropped events: 0')
        except ValueError as exc:
            assert escalation and 'kill escalation' in str(exc), exc
        else:
            assert not escalation
        print('exit guard checked')
    print('PASS', mode, log)
