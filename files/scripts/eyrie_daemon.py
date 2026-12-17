"""Private open-iscsi daemon lifetime, under the caller's exclusive worker lock."""
import os
import subprocess
import threading
import time
from contextlib import contextmanager

from eyrie_device import require
from eyrie_session import CONNECTIONS, SESSIONS, configure, session


@contextmanager
def private_daemon(grant, passwords, network):
    """Serialize login and logout on the owner thread; disk I/O may overlap.

    Supply only authenticated grants. Close every login before leaving this
    context. On failure unwind all mappings and fence before reuse.
    """
    require(type(network) is int and network >= 3)
    ns = os.fstat(network)
    require(os.readlink(f'/proc/self/fd/{network}').startswith('net:['))
    require(ns.st_ino != os.stat('/proc/self/ns/net').st_ino)
    require(not any(SESSIONS.iterdir()) and not any(CONNECTIONS.iterdir()))
    stage = configure(grant, passwords)
    peers = {}
    owner = threading.current_thread()
    failed = False
    with subprocess.Popen(['nsenter', f'--net=/proc/self/fd/{network}',
                           'iscsid', '-n', '-f'], pass_fds=(network,),
                          start_new_session=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as daemon:
        try:
            time.sleep(1)
            require(daemon.poll() is None)

            @contextmanager
            def login(candidate, pair):
                nonlocal failed
                require(threading.current_thread() is owner and not failed and daemon.poll() is None)
                require((candidate.initiator, candidate.node) == (grant.initiator, grant.node))
                require(candidate.target not in peers)
                try:
                    stage(pair)
                    with session(candidate.target, network, peers=peers):
                        require(daemon.poll() is None)
                        yield
                    require(daemon.poll() is None)
                except BaseException:
                    failed = True
                    raise

            yield login
            require(not failed and not peers and daemon.poll() is None)
        finally:
            failed = True
            daemon.terminate()
            try:
                daemon.wait(timeout=10)
            except subprocess.TimeoutExpired:
                daemon.kill()
                raise
    require(not any(SESSIONS.iterdir()) and not any(CONNECTIONS.iterdir()))


@contextmanager
def private_session(grant, passwords, network):
    """Single-volume convenience wrapper with the same isolation checks."""
    with private_daemon(grant, passwords, network) as login:
        with login(grant, passwords):
            yield
