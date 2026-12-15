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
import transfer as t, socket, time, array
os.chroot(base);os.chdir('/')
def denied(fn):
    try: fn()
    except PermissionError: return
    raise AssertionError('unexpected acceptance')
Path('/run/lab').mkdir(parents=True)
Path(t.BASE).mkdir(mode=0o700)
Path('/state').mkdir(mode=0o700)
ns=os.open('/proc/self/ns/mnt',os.O_RDONLY)
d=os.open('/state',t.FLAGS)
def validate(p,row):
    if ' - tmpfs tmpfs ' not in row: raise PermissionError()
sb.validate_mount=validate
for worker in ('eagle','kite'):
    for kind in ('files','block'):
        p=g.Permit(worker,kind+'-'+worker,str(uuid.uuid4()),str(uuid.uuid4()),kind,'123','id')
        slot=Path(t.BASE,kind);slot.mkdir(mode=0o700,exist_ok=True)
        nonce=os.urandom(32)
        for case in ('expired','wrong','valid'):
            a,b=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
            pid=os.fork()
            if not pid:
                a.close();os.unshare(os.CLONE_NEWNS)
                call(libc.mount,None,b'/',None,ctypes.c_ulong(16384|262144),None)
                call(libc.mount,b'tmpfs',b'/run/lab',b'tmpfs',ctypes.c_ulong(14),b'size=64k')
                Path('/run/lab/.roost-export-' + nonce.hex()).write_bytes(p.handle.encode()+b':'+nonce.hex().encode())
                denied(lambda:t.send_mount(b,p,os.urandom(32)))
                t.send_mount(b,p,nonce);os._exit(0)
            b.close();assert os.waitpid(pid,0)[1]==0
            assert not observed('/run/lab')
            def receive():return t.receive(a,p,nonce if case!='wrong' else os.urandom(32),ns,d,time.clock_gettime(time.CLOCK_BOOTTIME)+(-1 if case=='expired' else 90))
            if case=='valid':
                broker=receive();broker.check(True)
                token=broker.transport.mount_id
                denied(lambda:t.detach(p,token+1))
                os.close(broker.volume.source);t.detach(p,token)
            else:denied(receive)
            a.close();assert not observed(str(slot))
            print(worker,kind,case,'clean')