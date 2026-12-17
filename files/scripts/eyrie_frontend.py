"""One private CSI frontend per host. No kubelet registration."""
import fcntl
import os
import select
import stat
import subprocess
from contextlib import ExitStack, chdir, contextmanager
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
def _frontend(binary, grant, root, resume=None):
    """Caller supplies a verified executable and fresh root-only working directory.

    Serve the grant over stdout/stdin inside this context. Bound the whole
    process externally and fence the target even if the frontend dies.
    """
    st = root.stat()
    require(st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o700)
    require(grant.node in ('lab-eagle', 'lab-kite'))
    endpoint = root / 'node.sock'
    require(not os.path.lexists(endpoint))
    env = {'h': grant.node[4:], 'target': grant.target}
    if resume:
        env['resumePod'] = resume[0]
    with subprocess.Popen([binary, 'serve', grant.volume, grant.guid], env=env, cwd=root,
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        identity = None
        try:
            if child.stdout is None or child.stdin is None:
                raise RuntimeError("missing frontend pipes")
            if resume:
                require(child.stdin.write(resume[1]) == 137)
                child.stdin.flush()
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


@contextmanager
def frontend(binary, grant):
    with exclusive(), _frontend(binary, grant, Path.cwd()) as child:
        yield child


def run_publication(binary, grant, endpoint, *, readonly, ready=None, published=None, restarted=None):
    """Supervise a private kubelet frontend without access to login secrets.

    The host broker owns the host lock, login and device window. The caller
    supplies a private root, a verified binary and an external lifetime bound.
    Only a signal death during publication permits a single replacement.
    """
    from eyrie_broker import serve_publication

    require(type(readonly) is bool and os.path.isabs(endpoint))
    with _supervise(binary, grant, ready, restarted) as (child, restart, _):
        import time
        directory = Path.cwd() / 'private/plugins/kubernetes.io/csi/volumeDevices/publish' / grant.volume
        serve_publication(child.stdout, child.stdin, endpoint, grant.volume, grant.size,
                          readonly=readonly, published=published, restart=restart)
        # Keep gRPC available for unpublish retries until kubelet removes its directory.
        deadline = time.monotonic() + 10
        while True:
            try:
                directory.lstat()
            except FileNotFoundError:
                break
            if time.monotonic() >= deadline:
                raise TimeoutError('private kubelet has not removed the publish directory')
            time.sleep(0.1)


@contextmanager
def _supervise(binary, grant, ready, restarted):
    root = Path.cwd()
    with ExitStack() as processes:
        child = processes.enter_context(_frontend(binary, grant, root))
        if ready is not None:
            ready(child.pid)

        def restart(pod, receipt):
            nonlocal child
            if restarted is None:
                raise RuntimeError("restart disabled")
            require(child.wait(timeout=5) < 0)
            processes.close()
            child = processes.enter_context(_frontend(binary, grant, root, (pod, receipt)))
            restarted(child.pid)
            return child.stdout, child.stdin

        yield child, restart if restarted is not None else None, lambda: child.wait(timeout=5)


def run_worker(binary, grant, secret, network, ready, connected, restarted=None):
    """Supervise one grant in a dedicated, externally bounded process.

    Callbacks signal socket readiness and authenticated login respectively.
    Neither a clean EOF nor the child's exit status authorizes reassignment.
    """
    with exclusive():
        return _run_locked(binary, grant, secret, network, ready, connected, restarted)


@contextmanager
def guarded_worker(binary, grant, secret, network, ready, connected, restarted=None):
    """Run in a dedicated single-threaded Linux subreaper, externally bounded.

    Retain the same lock across supervisor death. The caller must reconcile
    adopted processes and consumer paths inside the context, before release.
    The raw wait status never proves that the target has been fenced.
    """
    import ctypes
    import sys

    with exclusive():
        require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0)  # PR_SET_CHILD_SUBREAPER
        sys.stdout.flush()
        sys.stderr.flush()
        pid = os.fork()
        if pid == 0:
            status = 1
            try:
                status = 0 if _run_locked(binary, grant, secret, network, ready, connected, restarted) == 0 else 1
            finally:
                os._exit(status)
        _, result = os.waitpid(pid, 0)
        yield result


def _run_locked(binary, grant, secret, network, ready, connected, restarted):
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

    with _supervise(binary, grant, ready, restarted) as (child, restart, wait):
        serve_grant(grant, secret, login, child.stdout, child.stdin, restart)
        return wait()
