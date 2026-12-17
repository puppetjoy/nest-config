"""Supervise stock nfsdcld before enabling the dedicated NFS listener."""
import os
import select
import sqlite3
import stat
import subprocess
import time
from contextlib import closing, contextmanager
from pathlib import Path

from eyrie_provision import require


STATE = Path('/run/recovery')
PIPE = Path('/var/lib/nfs/rpc_pipefs')
DATABASE = STATE / 'main.sqlite'


def _identity():
    st = DATABASE.lstat()
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == 0)
    require(stat.S_IMODE(st.st_mode) == 0o600 and st.st_size > 0)
    return st.st_dev, st.st_ino


def _check():
    # Let SQLite recover a hot journal; never open with create or immutable.
    with closing(sqlite3.connect(DATABASE.as_uri() + '?mode=rw', uri=True, timeout=2)) as db:
        require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)])
        require(db.execute("SELECT value FROM parameters WHERE key='version'").fetchall() == [('4',)])
        (current, recovery), = db.execute('SELECT current,recovery FROM grace')
        require(type(current) is int and current > 0 and type(recovery) is int and recovery >= 0)
        for generation in {current, recovery} - {0}:
            db.execute(f'SELECT id,princhash FROM "rec-{generation:016x}" LIMIT 0')


def _ready(pid):
    process = Path('/proc') / str(pid)
    watch = (PIPE / 'nfsd').stat()
    prefix = f'ino:{watch.st_ino:x} sdev:{watch.st_dev:x} '
    opened = watching = False
    for fd in (process / 'fd').iterdir():
        try:
            if fd.samefile(DATABASE):
                opened = True
            if os.readlink(fd) == 'anon_inode:inotify':
                for line in (process / 'fdinfo' / fd.name).read_text().splitlines():
                    if line.startswith('inotify ') and prefix in line and ' mask:100 ' in line:
                        watching = True
        except FileNotFoundError:
            continue
    return opened and watching


def fence_listener(address, port):
    """Outer cleanup under the same exclusive server lock, after startup has stopped."""
    threads = Path('/proc/fs/nfsd/threads')
    ports = threads.with_name('portlist')
    if threads.read_text().strip() == '0' and not ports.read_text():
        return
    require(type(port) is int and 0 < port < 65536)
    require(ports.read_text().split() == ['tcp', str(port)])
    sockets = subprocess.check_output(['ss', '-Hnlt', 'sport', '=', f':{port}'], text=True, timeout=5)
    require([line.split()[3] for line in sockets.splitlines()] == [f'{address}:{port}'])
    threads.write_text('0\n')
    require(threads.read_text().strip() == '0' and not ports.read_text())


def supervise(tracker, mountd, gss, start, stop):
    """Own one exclusive nfsd generation. Return the failed helper or None.

    The caller owns all foreground helpers and must not reap or replace them
    until return. start must synchronously enable only the verified listener.
    """
    threads = Path('/proc/fs/nfsd/threads')
    ports = threads.with_name('portlist')
    require(threads.read_text().strip() == '0' and not ports.read_text())
    poller = select.poll()
    names = {}
    try:
        for pid, name, command in ((tracker.pid, 'tracker', 'nfsdcld'), (mountd, 'mountd', 'rpc.mountd'), (gss, 'gss', 'rpc.svcgssd')):
            fd = os.pidfd_open(pid)
            names[fd] = name
            poller.register(fd, select.POLLIN)
            process = Path('/proc') / str(pid)
            require((process / 'comm').read_text().strip() == command)
            require((process / 'ns/net').samefile('/proc/self/ns/net'))
            require((process / 'ns/mnt').samefile('/proc/self/ns/mnt'))
        require(not poller.poll(0) and not stop.is_set())
        try:
            start()
            expected = threads.read_text().strip()
            require(int(expected) > 0 and ports.read_text())
            while not stop.is_set():
                events = poller.poll(250)
                if events:
                    return names[events[0][0]]
                require(threads.read_text().strip() == expected and ports.read_text())
        finally:
            if threads.read_text().strip() != '0' or ports.read_text():
                threads.write_text('0\n')
            require(threads.read_text().strip() == '0' and not ports.read_text())
    finally:
        for fd in names:
            os.close(fd)


@contextmanager
def tracking(*, initialize=False):
    """Caller pins a persistent private directory and owns nfsd exclusively.

    Initialize only an explicitly new service. Stop nfsd before leaving the
    context and monitor the yielded foreground daemon throughout service.
    """
    root = STATE.lstat()
    require(stat.S_ISDIR(root.st_mode) and root.st_uid == 0 and stat.S_IMODE(root.st_mode) == 0o700)
    require(STATE.is_mount() and STATE.resolve(strict=True) == STATE)
    require(Path('/proc/fs/nfsd/threads').read_text().strip() == '0')
    require(not Path('/proc/fs/nfsd/portlist').read_text())
    rows = [line.split() for line in Path('/proc/self/mountinfo').read_text(errors='surrogateescape').splitlines()]
    pipe, = [row for row in rows if row[4] == str(PIPE)]
    require(pipe[3] == '/' and pipe[pipe.index('-') + 1] == 'rpc_pipefs')
    if initialize:
        require(not any(STATE.iterdir()))
        expected = None
    else:
        expected = _identity()
        _check()
    daemon = subprocess.Popen(['nfsdcld', '-F', '-p', str(PIPE), '-s', str(STATE)],
                              env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C'}, umask=0o077)
    try:
        deadline = time.monotonic() + 10
        while not _ready(daemon.pid):
            require(daemon.poll() is None and time.monotonic() < deadline)
            time.sleep(0.05)
        identity = _identity()
        require(expected is None or identity == expected)
        _check()
        require(daemon.poll() is None and _identity() == identity)
        yield daemon
    finally:
        daemon.terminate()
        try:
            daemon.wait(timeout=5)
        except subprocess.TimeoutExpired:
            daemon.kill()
            daemon.wait()
            raise
