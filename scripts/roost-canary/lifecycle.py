"""Single-use worker session. The transport stays alive until detach is acknowledged."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import selectors
import socket
import stat
import subprocess
import time

import registration as reg
import transfer
from bind_canary import observed


def now():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def wait_socket(process, path, deadline):
    end = min(deadline, now() + 15)
    while now() < end and process.poll() is None:
        if Path(path).is_socket():
            return
        time.sleep(0.02)
    raise RuntimeError('socket unavailable')


@contextmanager
def child(argv, **kw):
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, umask=0o077, **kw)
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise


@contextmanager
def plugin(worker, deadline, node, registrar):
    parent = reg.directory(os.path.dirname(reg.PLUGIN))
    try:
        os.mkdir(reg.DRIVER, 0o700, dir_fd=parent)
        with ExitStack() as stack:
            slot = reg.directory(reg.PLUGIN)
            def remove_slot():
                if not os.path.samestat(os.fstat(slot), os.stat(reg.DRIVER, dir_fd=parent, follow_symlinks=False)):
                    raise PermissionError("replaced directory")
                os.rmdir(reg.DRIVER, dir_fd=parent)
            stack.callback(os.close, slot)
            stack.callback(remove_slot)
            stream, peer = socket.socketpair()
            stack.callback(stream.close)
            processes = ExitStack()
            def cleanup():
                if inode is None or not os.path.samestat(inode,reg.owned(slot,'csi.sock')):
                    raise PermissionError('unverified endpoint')
                os.unlink('csi.sock',dir_fd=slot)
            inode = None
            stack.callback(cleanup)
            stack.callback(processes.close)
            with peer:
                server = processes.enter_context(child([node,worker,reg.ENDPOINT,str(peer.fileno())],pass_fds=(peer.fileno(),)))
            wait_socket(server,reg.ENDPOINT,deadline)
            inode = reg.owned(slot,'csi.sock')
            agent = stack.enter_context(child([registrar,'--csi-address='+reg.ENDPOINT,
                    '--kubelet-registration-path='+reg.ENDPOINT,'--plugin-registration-path='+reg.PLUGIN]))
            wait_socket(agent,os.path.join(reg.PLUGIN,reg.NAME),deadline)
            with reg.registration():
                yield stream,server,agent
    finally:
        os.close(parent)


def session(control, permit, nonce, namespace, state, deadline, node, registrar):
    if not 0 < deadline-now() <= 1800:
        raise PermissionError('lease')
    control.settimeout(min(deadline-now(),30))
    broker = transfer.receive(control,permit,nonce,namespace,state,deadline)
    try:
        with plugin(permit.worker,deadline,node,registrar) as (sock,server,agent):
            with selectors.DefaultSelector() as events, sock.makefile('rb',buffering=0) as stream:
                events.register(sock,selectors.EVENT_READ)
                events.register(control,selectors.EVENT_READ)
                control.sendall(b'registered')
                while now() < deadline:
                    if server.poll() is not None or agent.poll() is not None:
                        raise RuntimeError('plugin exited')
                    for key,_ in events.select(min(1,max(0,deadline-now()))):
                        if key.fileobj is control:
                            if control.recv(64) != b'stop':
                                raise RuntimeError('transport lost')
                            if observed(permit.target):
                                control.sendall(b'busy')
                                continue
                            return
                        sock.settimeout(5)
                        if not broker.serve_one(stream,sock):
                            raise RuntimeError('node disconnected')
                raise TimeoutError('lease expired')
    finally:
        os.close(broker.volume.source)
        transfer.detach(permit,broker.transport.mount_id)
        try:
            control.sendall(b'detached')
        except BrokenPipeError:
            pass


def check_scratch():
    # findmnt -M reports both the host mount and the private overmount.
    directory = os.lstat('/run')
    fs = os.statvfs('/run')
    if not (directory.st_mode == stat.S_IFDIR | 0o700 and directory.st_uid == 0
            and os.path.ismount('/run') and fs.f_blocks * fs.f_frsize == 8 << 20
            and subprocess.check_output(['stat', '-fc', '%T', '/run'], timeout=5) == b'tmpfs\n'
            and not os.listdir('/run')):
        raise PermissionError('expected empty private scratch mount')
