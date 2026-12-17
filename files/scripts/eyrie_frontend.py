"""One private CSI frontend per host. No kubelet registration."""
import fcntl
import os
import select
import stat
import subprocess
from contextlib import chdir, contextmanager
from pathlib import Path

from eyrie_daemon import private_session
from eyrie_device import require
from eyrie_mapping import serve_grant


@contextmanager
def exclusive():
    """The host's /run must remain visible in the private mount namespace."""
    fd = os.open('/run/eyrie-worker.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
        require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == 0)
        require(stat.S_IMODE(st.st_mode) == 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def frontend(binary, grant):
    """Caller supplies a verified executable and fresh root-only working directory.

    Serve the grant over stdout/stdin inside this context. Bound the whole
    process externally and fence the target even if the frontend dies.
    """
    root = Path.cwd()
    st = root.stat()
    require(st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o700)
    require(grant.node in ('lab-eagle', 'lab-kite'))
    endpoint = root / 'node.sock'
    require(not os.path.lexists(endpoint))
    env = {'h': grant.node[4:], 'target': grant.target}
    with exclusive(), subprocess.Popen([binary, 'serve', grant.volume, grant.guid], env=env,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        identity = None
        try:
            if child.stdout is None or child.stdin is None:
                raise RuntimeError("missing frontend pipes")
            require(select.select([child.stdout], [], [], 10)[0])
            require(child.stdout.readline(7) == b'ready\n')
            identity = endpoint.lstat()
            require(stat.S_ISSOCK(identity.st_mode) and identity.st_uid == 0)
            yield child
        finally:
            child.kill()
            child.wait(timeout=10)
            if identity is not None:
                require(os.path.samestat(identity, endpoint.lstat()))
                endpoint.unlink()

def run_worker(binary, grant, secret, network, ready, connected):
    """Supervise one grant in a dedicated, externally bounded process.

    Callbacks signal socket readiness and authenticated login respectively.
    Neither a clean EOF nor the child's exit status authorizes reassignment.
    """
    directory = Path.cwd() / 'private'

    @contextmanager
    def login(uid, passwords):
        directory.mkdir(mode=0o700)
        publish = directory / 'plugins/kubernetes.io/csi/volumeDevices/publish' / grant.volume
        publish.mkdir(parents=True, mode=0o700)
        with private_session(grant, passwords, network):
            connected(uid)
            with chdir(publish):
                yield
        while publish != directory:
            publish.rmdir()
            publish = publish.parent
        directory.rmdir()

    with frontend(binary, grant) as child:
        ready(child.pid)
        serve_grant(grant, secret, login, child.stdout, child.stdin)
        return child.wait(timeout=5)
