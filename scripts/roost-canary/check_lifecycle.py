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
import worker as transport
from reconcile import Absent
from unittest.mock import patch
import errno
transport.check_mounts('/proc/self')
pid = os.fork()
if not pid:
    os._exit(0)
try:
    os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT)
    transport.check_mounts(f'/proc/{pid}')
finally:
    os.waitpid(pid, 0)
for content, error in [(b'1 2 43:480 / /mnt', PermissionError),
                       (OSError(errno.EINVAL, 'bad mountinfo'), OSError)]:
    with patch.object(Path, 'read_bytes', side_effect=[content, b'1 (test) S 0']):
        try:
            transport.check_mounts('/proc/self')
        except error:
            pass
        else:
            raise AssertionError('unsafe mount scan accepted')
import array, lifecycle,transfer as t
os.chroot(base);os.chdir('/');os.umask(0o077)
Path(r.PLUGIN).parent.mkdir(parents=True);Path(r.REGISTRY).mkdir()
Path('/dev').mkdir();Path('/dev/null').touch()
Path('/run/lab').mkdir(parents=True);Path(t.BASE).mkdir();Path('/state').mkdir()
ns=os.open('/proc/self/ns/mnt',os.O_RDONLY);d=os.open('/state',t.FLAGS)
def validate(p,row):
    if ' - tmpfs tmpfs ' not in row: raise PermissionError()
sb.validate_mount=validate
for worker in ('eagle','kite'):
    for kind in ('files','block'):
        p=g.Permit(worker,kind+'-'+worker,str(uuid.uuid4()),str(uuid.uuid4()),kind,'123','id')
        ctx = dict(zip(['csi.storage.k8s.io/'+x for x in ('pod.name','pod.namespace','pod.uid','serviceAccount.name','ephemeral')],[p.pod,'roost-canary',p.uid,'default','false']))
        ctx['storage.kubernetes.io/csiProvisionerIdentity']='id'
        slot=Path(t.BASE,kind);slot.mkdir(exist_ok=True)
        nonce=os.urandom(32);Path(p.target).parent.mkdir(parents=True)
        a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET);b.settimeout(20)
        rdy,w=os.pipe();done,finish=os.pipe()
        consumer=os.fork()
        if not consumer:
            a.close();b.close();os.close(w);assert os.read(rdy,1)==b'1'
            subprocess.run(['/getinfo',str(Path(r.REGISTRY,r.NAME))],check=True,timeout=8)
            args=dict(Handle=p.handle,Target=p.target,Attributes=ctx)
            subprocess.run(['/client','test',r.ENDPOINT,worker],input=json.dumps(args).encode(),check=True,timeout=10)
            os.write(finish,b'1');os._exit(0)
        pid=os.fork()
        if not pid:
            a.close();os.unshare(os.CLONE_NEWNS)
            call(libc.mount,None,b'/',None,ctypes.c_ulong(16384|262144),None)
            call(libc.mount,b'tmpfs',b'/run/lab',b'tmpfs',ctypes.c_ulong(14),b'size=64k')
            Path('/run/lab/.roost-export-' + nonce.hex()).write_bytes(p.handle.encode()+b':'+nonce.hex().encode())
            class Ready:
                def poll(self):
                    os.write(w,b'1');assert os.read(done,1)==b'1'
                    assert Path('/run/lab/proof').read_text()==worker
                    Path('stop').touch()
            transport.handoff(p,nonce,lifecycle.now()+30,b,Ready())
            Path('stop').unlink();os._exit(0)
        os.close(w);os.close(finish);b.close();lifecycle.session(a,p,nonce,ns,d,lifecycle.now()+60,'/node','/registrar-amd64')
        assert os.waitpid(pid,0)[1]==0 and not observed(p.target) and not observed(str(slot))
        assert not Path(r.PLUGIN).exists() and not list(Path(r.REGISTRY).iterdir()) and not list(Path('/state').iterdir())
        assert os.waitpid(consumer,0)[1]==0
        a.close();print(worker,kind,'full session passed')
        broker = Absent(p, ns)
        request = dict(Handle=p.handle, Target=p.target, Attributes=None, Action='unpublish')
        def refuse(item):
            try:
                broker.dispatch(item)
            except PermissionError:
                return
            raise AssertionError('unsafe acknowledgement')
        refuse(dict(request, Action='publish', Attributes=ctx))
        refuse(dict(request, Target=p.target+'x'))
        refuse(dict(request, Handle=p.handle+'0'))
        Path(p.target).mkdir(exist_ok=True)
        call(libc.mount,b'tmpfs',os.fsencode(p.target),b'tmpfs',ctypes.c_ulong(14),b'size=64k')
        refuse(request)
        call(libc.umount2,os.fsencode(p.target),0)
        Path(p.target,'foreign').touch()
        refuse(request)
        assert not broker.confirmed
        Path(p.target,'foreign').unlink()
        broker.dispatch(request)
        Path(p.target).rmdir()
        broker.dispatch(request)
        assert broker.confirmed