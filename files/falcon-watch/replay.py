"""Offline, isolated evidence and alert verification. No network or production writes."""
import json
import os
from pathlib import Path
import tempfile
from watch import Recorder, classify, diagnosis, receive

os.umask(0o077)
with tempfile.TemporaryDirectory() as tmp:
    out = []
    r = Recorder(out.append,0,Path(tmp))
    port = '0000:00:01.0'
    ports = [port,'0000:00:02.0','0000:00:03.0','0000:00:01.1','0000:80:02.0','0000:80:03.0']
    d = dict(ts=1,boot='test',ports={p:['0',[]] for p in ports},
             totals={p:[0,0,0] for p in ports},delta={p:[0,0,0] for p in ports},
             nvme={},ecc=[[],[]],aux={},load=1)
    r.sample(1,d)
    receive(r,b'test',9514,b'invalid',2)
    assert r.last == 1
    r.event(3,'sol',classify('pcieport 0000:00:01.0: AER: Corrected error received: private-canary'))
    r.event(4,'netconsole',classify('pcieport 0000:00:01.0: AER: Uncorrected (Non-Fatal) error received'))
    r.event(5,'sol',classify('pcieport 0000:00:01.0: AER: Uncorrected (Fatal) error received'))
    r.event(6,'journal',classify('pcieport 0000:00:01.0: AER: Uncorrected (Fatal) error received'))
    assert [line.split()[1] for line in out] == ['advisory:', 'warning:', 'critical:'],out
    r.management(7,{'power':1})
    r.sample(7,dict(d,ts=2))
    r.tick(26,lambda h:h.endswith('.1'))
    r.tick(48,lambda h:h.endswith('.1'))
    r.sample(49,dict(d,ts=3))
    assert 'stall' in out[-2] and 'recovery' in out[-1]
    assert 'off' in diagnosis(0,False,True,False)
    assert 'network loss likely' in diagnosis(1,True,True,False)
    assert 'observer' in diagnosis(None,False,False,False)
    d2 = json.loads(json.dumps(d))
    d2['totals'][ports[-1]][2] = 1
    r.sample(50,dict(d2,ts=4))
    assert 'critical' in out[-1]
    r.sample(51,dict(d2,ts=5,boot='new'))
    assert 'reboot' in out[-1]
    r.flush(52)
    path, = Path(tmp).glob('incident-*')
    assert not path.stat().st_mode & 0o077
    lines = path.read_text()
    assert 'private-canary' not in lines and 'heartbeat' in lines and 'critical' in lines
    print(*out,sep='\n')
    print('Private incident readback:',len(lines.splitlines()),'records')
