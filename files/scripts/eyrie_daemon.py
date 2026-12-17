"""Private open-iscsi daemon lifetime, under the caller's exclusive worker lock."""
import os
import subprocess
import time
from contextlib import contextmanager

from eyrie_device import require
from eyrie_session import CONNECTIONS, SESSIONS, configure, session


@contextmanager
def private_session(grant, passwords, network):
    """Require isolated mounts and a pinned outer network namespace."""
    require(type(network) is int and network >= 3)
    ns = os.fstat(network)
    require(os.readlink(f'/proc/self/fd/{network}').startswith('net:['))
    require(ns.st_ino != os.stat('/proc/self/ns/net').st_ino)
    require(not any(SESSIONS.iterdir()) and not any(CONNECTIONS.iterdir()))
    configure(grant, passwords)
    with subprocess.Popen(['nsenter', f'--net=/proc/self/fd/{network}',
                           'iscsid', '-n', '-f'], pass_fds=(network,),
                          start_new_session=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as daemon:
        try:
            time.sleep(1)
            require(daemon.poll() is None)
            with session(grant.target, network):
                require(daemon.poll() is None)
                yield
            require(daemon.poll() is None)
        finally:
            daemon.terminate()
            try:
                daemon.wait(timeout=10)
            except subprocess.TimeoutExpired:
                daemon.kill()
                raise
    require(not any(SESSIONS.iterdir()) and not any(CONNECTIONS.iterdir()))
