"""One generation of the dedicated NFS service inside a private PID namespace."""
import ipaddress
import os
import re
import select
import signal
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path

from eyrie_provision import require
from eyrie_tracking import fence_listener, supervise, tracking


@contextmanager
def generation(address, port, principal, *, initialize=False, lease=90, grace=90):
    """Hold the caller's exclusive server lock and private mounts across this context."""
    require(type(initialize) is bool and all(type(v) is int for v in (port, lease, grace)))
    root = Path('/proc/fs/nfsd')
    require(root.joinpath('threads').read_text().strip() == '0' and not root.joinpath('portlist').read_text())
    command = ['unshare', '--mount', '--pid', '--fork', '--kill-child', '--forward-signals',
               '--mount-proc', '--propagation', 'private', sys.executable, '-IB', '-c',
               'import sys; sys.path.insert(0, sys.argv[1]); import eyrie_nfs; eyrie_nfs._child(*sys.argv[2:])',
               str(Path(__file__).resolve().parent), address, str(port), principal,
               str(int(initialize)), str(lease), str(grace)]
    reader, writer = os.pipe()
    try:
        try:
            process = subprocess.Popen(command + [str(writer)], pass_fds=(writer,))
        finally:
            os.close(writer)
        try:
            require(select.select([reader], [], [], 45)[0] and os.read(reader, 1) == b'1')
            require(process.poll() is None)
            yield process
            require(process.poll() is None)
        finally:
            process.terminate()
            process.wait()
            fence_listener(address, port)
        require(process.returncode == 0)
    finally:
        os.close(reader)


def _child(address, port, principal, initialize, lease, grace, writer):
    require(os.getpid() == 1)
    subprocess.run(['mount', '-t', 'nfsd', 'nfsd', '/proc/fs/nfsd'], check=True, timeout=5)
    serve(address, int(port), principal, lambda: os.write(int(writer), b'1'),
          initialize=initialize == '1', lease=int(lease), grace=int(grace))


def serve(address, port, principal, ready, *, initialize=False, lease=90, grace=90):
    """Call only after installing verified exports under exclusive ownership.

    Process 1 must exit on return or error. The outer owner waits for namespace
    teardown and fences the kernel listener before releasing export mounts.
    """
    require(os.getpid() == 1 and os.geteuid() == 0)
    require(Path('/proc/1').samefile('/proc/self') and os.readlink('/proc/self/ns/pid') != 'pid:[4026531836]')
    require(str(ipaddress.IPv4Address(address)) == address and address != '0.0.0.0')
    require(type(port) is int and 0 < port < 65536)
    require(type(lease) is int and type(grace) is int and 10 <= lease <= grace <= 3600)
    require(re.fullmatch(r'nfs/[a-z0-9.-]+@[A-Z0-9.-]+', principal))
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    root = Path('/proc/fs/nfsd')
    require(root.joinpath('threads').read_text().strip() == '0' and not root.joinpath('portlist').read_text())
    versions = root.joinpath('versions').read_text().split()
    require('+4.2' in versions and '+2' not in versions)

    def start():
        subprocess.run(['rpc.nfsd', '-H', address, '-p', str(port), '-N', '3', '-U',
                        '-G', str(grace), '-L', str(lease), '4'], check=True, timeout=15)
        require(root.joinpath('threads').read_text().strip() == '4')
        require(root.joinpath('portlist').read_text().split() == ['tcp', str(port)])
        require('+3' not in root.joinpath('versions').read_text().split())
        sockets = subprocess.check_output(['ss', '-Hnlt', 'sport', '=', f':{port}'], text=True, timeout=5)
        require([row.split()[3] for row in sockets.splitlines()] == [f'{address}:{port}'])
        require(not stop.is_set() and all(child.poll() is None for child in (daemon, mountd, gss)))
        ready()

    with tracking(initialize=initialize) as daemon:
        mountd = subprocess.Popen(['rpc.mountd', '-F', '-N', '2', '-N', '3'])
        gss = subprocess.Popen(['rpc.svcgssd', '-f', '-p', principal])
        lost = supervise(daemon, mountd.pid, gss.pid, start, stop)
        if lost is not None:
            raise RuntimeError(f'NFS helper exited: {lost}')
