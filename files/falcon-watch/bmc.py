import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import socket
import subprocess as sp
import sys
import time
from events import classify


def command(*args):
    user,password = (Path(os.environ['CREDENTIALS_DIRECTORY'])/'falcon-ipmi').read_bytes().rstrip(b'\r\n').split(b':',1)
    return (['ipmitool','-I','lanplus','-L','USER','-H','falcon-console.home','-U',user,'-E',*args],
            os.environb.copy() | {b'IPMI_PASSWORD':password})


def query(*args):
    cmd,env = command(*args)
    try:
        r = sp.run(cmd,env=env,timeout=7,stdout=sp.PIPE,stderr=sp.DEVNULL)
        return r.stdout.decode(errors='ignore') if not r.returncode else ''
    except (OSError,sp.TimeoutExpired):
        return ''


FANS = ['CPU_FAN1','CPU_FAN2','FRNT_FAN1','FRNT_FAN2','FRNT_FAN3',
        'FRNT_FAN4','REAR_FAN1','REAR_FAN2','FRNT_FAN5']
CURSOR = Path('/run/falcon-watch/cursor')


def fans(text):
    rpm = {}
    for line in text.splitlines():
        fields = [s.strip() for s in line.split('|')]
        if len(fields) == 5 and fields[0] in FANS and fields[1].lower() == 'a%dh'%FANS.index(fields[0]):
            if m := re.fullmatch(r'(\d+) RPM',fields[-1]):
                rpm[fields[0]] = int(m[1])
    return rpm


def record(number):
    # Get SEL Entry, entire record. IDs are opaque; follow the returned link.
    raw = bytes.fromhex(query('raw','0x0a','0x43','0','0',str(number & 255),str(number >> 8),'0','255'))
    if len(raw) != 18 or (number and int.from_bytes(raw[2:4],'little') != number):
        raise ValueError('missing SEL record')
    return int.from_bytes(raw[:2],'little'), raw[2:]


def decode(raw):
    number = int.from_bytes(raw[:2],'little')
    sensor,kind,event,value,limit = raw[11:]
    direction = 'deasserted' if kind & 128 else 'asserted'
    # Falcon's SDR uses 100 RPM/count. Only silence known threshold records,
    # never zero, non-recoverable, upper, discrete, OEM or unknown sensors.
    if (raw[2] == 2 and raw[7:11] == bytes.fromhex('20000404') and 0xa0 <= sensor <= 0xa7
            and kind & 127 == 1 and event in (0x50,0x52) and 6 <= value < 255 and limit == 7):
        name = FANS[sensor-0xa0]
        threshold = 'critical' if event == 0x52 else 'non-critical'
        return True,f'{name} lower {threshold} going low, {direction}, {value*100} RPM (limit 700 RPM)'
    fallback = f'unknown record {raw.hex()}'
    if raw[2] != 2:
        return False,fallback
    # Use the controller SDR for units and sensor names, not current readings.
    text = query('sel','get',hex(number))
    fields = {}
    for line in text.splitlines():
        key,sep,val = line.partition(':')
        if sep:
            fields.setdefault(key.strip(),val.strip()[:64])
    if (fields.get('SEL Record ID','').lower() != f'{number:04x}' or
            fields.get('Event Data (RAW)','').lower() != raw[13:].hex()):
        return False,f'sensor {sensor:02x} {direction}, decode unavailable: {fallback}'
    name = fields.get('Sensor ID',f'#{sensor:02x}')
    event = fields.get('Description') or fallback
    detail = [fields.get('Sensor Type','sensor')+' '+name,event,direction]
    for key in ('Trigger Reading','Trigger Threshold'):
        if fields.get(key):
            detail.append(key[8:].lower()+' '+fields[key])
    return False,', '.join(detail)


def collect(data,cursor):
    info = dict((k.strip(),v.strip()) for k,v in (line.split(':',1) for line in
                query('sel','info').splitlines() if ':' in line))
    count = int(info['Entries'])
    erased = info['Last Del Time']
    full = info['Overflow'].lower() != 'false' or int(info['Free Space'].split()[0]) < 16 or info.get('# Free Units') == '0'
    data.update(entries=count,full=int(full))
    old,processed,epoch = cursor
    gap = processed > count or epoch is not None and epoch != erased
    next_id = 0
    if old and count and not gap:
        try:
            next_id,anchor = record(int.from_bytes(bytes.fromhex(old)[:2],'little'))
            gap = anchor.hex() != old or (next_id == 65535 and count > processed)
        except ValueError:
            # A failed session is not evidence of deletion. Confirm via first record.
            record(0)
            gap = True
    if gap:
        old,processed,next_id = '',0,0
    batch = []
    deadline = time.monotonic()+12
    while count and next_id != 65535 and len(batch) < 16 and time.monotonic() < deadline:
        try:
            next_id,raw = record(next_id)
        except ValueError:
            if not batch:
                raise
            data['partial'] = True
            break
        if raw.hex() == old or any(row[0] == raw.hex() for row in batch):
            raise ValueError('SEL link cycle')
        old = raw.hex()
        batch.append([old,*decode(raw)])
        processed += 1
    if next_id == 65535 and processed < count:
        gap = True
        processed = count
    data.update(base=cursor,cursor=[old,processed,erased],batch=batch,gap=gap,
                backlog=max(0,count-processed))


def poll():
    data = {}
    state = query('chassis','power','status').strip().split()[-1:]
    if state in (['on'],['off']):
        data['power'] = int(state == ['on'])
    for kind in ('Voltage','Temperature','Current'):
        for line in query('sdr','type',kind).splitlines():
            name,*fields = [s.strip() for s in line.split('|')]
            if not fields or not re.fullmatch(r'\+[\w.]+|CPU[12] Temperature|VBAT|PMBPower',name):
                continue
            if m := re.match(r'[\d.]+',fields[-1]):
                data[name] = float(m[0])
    data['fans'] = fans(query('sdr','type','Fan'))
    try:
        collect(data,json.loads(CURSOR.read_text()))
    except (OSError,KeyError,ValueError,IndexError):
        data['sel_error'] = True
    return data


def send(obj):
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as sock:
        try:
            sock.sendto(json.dumps(obj).encode(),'/run/falcon-watch/in')
        except OSError:
            pass


def passive():
    # Activation only. Never issue a separate deactivate or force reconnect.
    master,slave = pty.openpty()
    cmd,env = command('sol','activate')
    child = sp.Popen(cmd,env=env,stdin=slave,stdout=slave,stderr=slave)
    os.close(slave)
    stop = False
    def finish(*_):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGTERM,finish)
    buf = b''
    active = False
    tick = activity = 0
    try:
        while not stop and child.poll() is None:
            if select.select([master],[],[],1)[0]:
                buf += os.read(master,2048)
                if b'sol session operational' in buf.lower():
                    active = True
                rows = buf.replace(b'\r',b'\n').split(b'\n')
                buf = rows.pop()[-1024:]
                if active and time.monotonic() > activity:
                    send({'serial':1})
                    activity = time.monotonic()+2
                for row in rows:
                    if active and (event := classify(row.decode(errors='ignore'))):
                        send({'sol_event':event})
            if active and time.monotonic() >= tick:
                send({'sol':1})
                tick = time.monotonic()+5
    finally:
        if active and child.poll() is None:
            os.write(master,b'~.')
        try:
            child.wait(timeout=4)
        except sp.TimeoutExpired:
            child.terminate()
        os.close(master)
        send({'sol':0})


if __name__ == '__main__':
    if 'sol' in sys.argv:
        passive()
    elif 'operator' in sys.argv:
        cmd,env = command('sol','activate')
        os.execvpe(cmd[0],cmd,env)
    else:
        while not CURSOR.exists():
            time.sleep(1)
        while True:
            start = time.monotonic()
            send({'bmc':poll()})
            time.sleep(max(1,30+start-time.monotonic()))
