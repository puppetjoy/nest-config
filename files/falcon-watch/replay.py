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

# Raw Get SEL Entry payloads from Falcon, plus synthetic fault transitions.
import bmc
from unittest.mock import patch

captured = [bytes.fromhex(x) for x in Path(__file__).with_name('fans.capture').read_text().splitlines()]
assert len(captured) == 104
records = captured.copy()
full = False


def simulated(*args):
    if args == ('sel','info'):
        return f'Entries: {len(records)}\nLast Del Time: initial\nOverflow: false\nFree Space: {0 if full else 4096} bytes'
    if args[0] == 'raw':
        n = int(args[5])+256*int(args[6])
        ids = [int.from_bytes(row[:2],'little') for row in records]
        if n and n not in ids:
            return ''
        i = ids.index(n) if n else 0
        return ((ids+[65535])[i+1].to_bytes(2,'little')+records[i]).hex()
    assert args[:2] == ('sel','get')
    n = int(args[2],16)
    kind,name,event,reading = {
        201: ('Temperature','CPU1','Upper Critical going high','95 C'),
        202: ('Voltage','+12V','Lower Critical going low','10 V'),
        203: ('Critical Interrupt','PCIe','Bus Fatal Error',''),
        204: ('Temperature','CPU1','Upper Critical going high','70 C'),
    }[n]
    return (f'SEL Record ID : {n:04x}\nSensor Type : {kind}\nSensor ID : {name}\n'
            f'Event Data (RAW) : 590102\nDescription : {event}\nTrigger Reading : {reading}')


with tempfile.TemporaryDirectory() as tmp, patch.object(bmc,'query',simulated):
    out = []
    state = Path(tmp)
    r = Recorder(out.append,0,state)
    speeds = bmc.fans('\n'.join(f'{name} | A{i}h | ok | 0.0 | {600 if i<8 else 0} RPM'
                                for i,name in enumerate(bmc.FANS)))
    def check():
        data = dict(power=1,fans=speeds.copy())
        bmc.collect(data,r.log['cursor'])
        r.management(1,data)
        while r.log['pending']:
            r.deliver()
        return data
    for _ in range(12):
        check()
    assert not out and r.log['quiet'] == 104
    assert len(r.log['recent']) == 104 and '700 RPM' in r.log['recent'][-1][-1]
    r = Recorder(out.append,0,state)
    assert not check()['batch'] and not out
    for n,sensor in enumerate([1,2,19,1],201):
        records.append(bytes([n,0,2,0,0,0,0,32,0,4,sensor,5,129 if n==204 else 1,89,1,2]))
    records.append(bytes.fromhex('ce00c0'+'00'*13))
    records.extend(bytes([i,0])+captured[0][2:] for i in range(210,245))
    full = True
    first = check()
    assert first['full'] and first['backlog']
    r.management(2,first)
    for _ in range(5):
        check()
    assert len(out)==5 and len(r.log['recent'])==128,out
    for line,expected in zip(out,['95 C','10 V','Bus Fatal Error','deasserted','unknown']):
        assert expected in line,line
    records.pop()
    assert check()['gap'] and 'continuity' in out[-1]
    for _ in range(12):
        check()
    assert len(out)==6
    speeds['CPU_FAN1'] = 0
    r.management(3,dict(power=0,fans=speeds))
    assert not any('stopped' in x for x in out)
    check()
    assert 'stopped' in out[-1]
    r = Recorder(out.append,0,state)
    check()
    r.management(4,dict(power=1,fans={},sel_error=True))
    assert 'SEL read' in out[-1]
    check()
    speeds['CPU_FAN1'] = 600
    check()
    assert 'spinning again' in out[-1] and sum('stopped' in x for x in out)==1
    r.alert(5,'pcie',3)
    r.last = r.sol = r.power = r.sensors = r.sel = 130
    r.bmc['full'] = 0
    r.tick(130,lambda _:True)
    assert not any('recovery: pcie' in x for x in out)
    print('104 captured transitions silent; mixed batch, restart, gap, full, tach and coverage checks passed')
    print(*out,sep='\n')
