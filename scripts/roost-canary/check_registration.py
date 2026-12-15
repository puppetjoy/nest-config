import os, tempfile, uuid, subprocess
from pathlib import Path
import supervisor as sup
import publish_guard as g
from bind_canary import observed, call, libc, ref
import ctypes, serial_bind as sb
from bind_canary import identity
if not __debug__:
    raise RuntimeError('checks require assertions')
assert os.getuid()==0 and Path('/proc/self/uid_map').read_text().split()[2:] == ['1'] and int(Path('/proc/self/uid_map').read_text().split()[1])>0
base = Path(tempfile.mkdtemp(dir='build')).resolve()
subprocess.run(['mount','-t','tmpfs','-o','size=160M','tmpfs',str(base)],check=True)
(base/'proc').mkdir()
subprocess.run(['mount','--rbind','/proc',str(base/'proc')],check=True)
import shutil, json, socket, time
shutil.copy('build/roost-bin/node-amd64',base/'node')
shutil.copy('build/roost-bin/client',base/'client')
import registration as r
for name in ('getinfo','registrar-amd64'):
    shutil.copy('build/roost-bin/'+name,base/name)
os.chroot(base);os.chdir('/');os.umask(0o077)
Path(r.PLUGIN).mkdir(parents=True);Path(r.REGISTRY).mkdir()
private=Path(r.PLUGIN,r.NAME);shared=Path(r.REGISTRY,r.NAME)
for worker in ('eagle','kite'):
    sock,peer=socket.socketpair()
    pid=os.fork()
    if not pid:
        sock.close();os.dup2(peer.fileno(),3,inheritable=True)
        os.execv('/node',['node',worker,r.ENDPOINT,'3'])
    peer.close()
    registrar=subprocess.Popen(['/registrar-amd64','--csi-address='+r.ENDPOINT,'--kubelet-registration-path='+r.ENDPOINT,'--plugin-registration-path='+r.PLUGIN])
    try:
        for i in range(300):
            if private.is_socket() or registrar.poll()!=None:break
            time.sleep(.02)
        assert private.is_socket()
        shared.write_text('foreign')
        try:
            with r.registration():raise AssertionError()
        except FileExistsError:pass
        assert shared.read_text()=='foreign';shared.unlink()
        with r.registration():
            subprocess.run(['/getinfo',str(shared)],check=True,timeout=8)
        assert not shared.exists() and private.is_socket()
        try:
            with r.registration():
                shared.unlink();shared.write_text('replaced')
        except PermissionError:pass
        else:raise AssertionError()
        assert shared.read_text()=='replaced';shared.unlink()
        registrar.terminate();assert registrar.wait(timeout=5)==0 and not private.exists()
        print(worker,'registration, collision refusal, replacement protection and cleanup passed')
    finally:
        if registrar.poll() is None:registrar.kill();registrar.wait()
        os.kill(pid,15);os.waitpid(pid,0);sock.close()
        if Path(r.ENDPOINT).exists():os.unlink(r.ENDPOINT)