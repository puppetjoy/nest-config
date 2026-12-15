import os, tempfile, uuid, subprocess
from pathlib import Path
import publish_guard as g
from bind_canary import observed, call, libc, ref
import ctypes, serial_bind as sb
from bind_canary import identity
if not __debug__:
    raise RuntimeError('checks require assertions')
assert os.getuid()==0 and Path('/proc/self/uid_map').read_text().split()[2:] == ['1'] and int(Path('/proc/self/uid_map').read_text().split()[1])>0
base = Path(tempfile.mkdtemp(dir='build')).resolve()
subprocess.run(['mount','-t','tmpfs','-o','size=4M','tmpfs',str(base)],check=True)
(base/'proc').mkdir()
subprocess.run(['mount','--rbind','/proc',str(base/'proc')],check=True)
os.chroot(base);os.chdir('/')
def denied(fn):
    try: fn()
    except PermissionError: return
    raise AssertionError('unexpected acceptance')
for worker in ('eagle','kite'):
    for kind in ('files','block'):
        p=g.Permit(worker,kind+'-'+worker,str(uuid.uuid4()),str(uuid.uuid4()),kind,'123','id')
        ctx = dict(zip(['csi.storage.k8s.io/'+x for x in ('pod.name','pod.namespace','pod.uid','serviceAccount.name','ephemeral')],[p.pod,'roost-canary',p.uid,'default','false']))
        ctx['storage.kubernetes.io/csiProvisionerIdentity']='id'
        testrow = '77 21 43:480 / /run/roost-canary/block rw,nosuid,nodev,noexec - ext4 /dev/nbd15 rw' if kind=='block' else '78 21 0:88 / /run/roost-canary/files rw,nosuid,nodev,noexec - nfs4 127.0.0.1:/ rw,vers=4.2,proto=tcp,addr=127.0.0.1'
        sb.validate_mount(p,testrow)
        denied(lambda:sb.validate_mount(p,testrow.replace('nodev','dev')))
        denied(lambda:sb.validate_mount(p,testrow.replace('nbd15','nbd14').replace('127.0.0.1','127.0.0.2')))
        path=Path('/run/roost-canary/'+kind);path.mkdir(parents=True,exist_ok=True)
        source=Path('/'+p.pod);source.mkdir()
        flags=os.O_RDONLY|os.O_DIRECTORY
        state=Path('/state');state.mkdir(mode=0o700,exist_ok=True);d=os.open(state,flags)
        target=Path(p.target);target.mkdir(parents=True)
        fd=os.open(source,flags)
        call(libc.mount,ref(fd),os.fsencode(path),None,ctypes.c_ulong(4096),None);os.close(fd)
        fd=os.open(path,flags); expected=identity(fd)
        denied(lambda:sb.check_source(p,fd,expected))
        original=sb.validate_mount
        def tmpfs(permit,row):
            if ' - tmpfs tmpfs ' not in row: raise PermissionError()
        sb.validate_mount=tmpfs
        def new(): return sb.Serialized(p,fd,expected,d)
        args=(worker,p.handle,p.target)
        call(libc.mount,ref(fd),os.fsencode(target),None,ctypes.c_ulong(4096),None)
        denied(lambda:new().run(*args));denied(lambda:new().run(*args,ctx))
        call(libc.umount2,os.fsencode(target),0)
        pid=os.fork()
        if not pid:
            a=new();verify=sb.Publication.verify
            def crash(self,fd): os._exit(71)
            sb.Publication.verify=crash;a.run(*args,ctx);os._exit(1)
        assert os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])==71
        assert len(observed(p.target))==1
        new().run(*args,ctx)
        (target/'value').write_text(p.uid);assert (source/'value').read_text()==p.uid
        call(libc.umount2,os.fsencode(target),0)
        call(libc.mount,ref(fd),os.fsencode(target),None,ctypes.c_ulong(4096),None)
        denied(lambda:new().run(*args));denied(lambda:new().run(*args,ctx))
        call(libc.umount2,os.fsencode(target),0)
        new().run(*args)
        for op in [(ctx,),()]:
            children=[]
            for i in range(8):
                pid=os.fork()
                if not pid:
                    new().run(*args,*op);os._exit(0)
                children.append(pid)
            assert [os.waitpid(pid,0)[1] for pid in children]==[0]*8
            assert len(observed(p.target))==len(op)
        assert not os.listdir(d)
        os.close(d);os.close(fd);call(libc.umount2,os.fsencode(path),0)
        sb.validate_mount=original
        print(p.pod,'crash, replay, concurrent publication and cleanup passed',flush=True)