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


def poll(sel):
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
    if sel:
        info = query('sel','info')
        count = re.search(r'Entries\s*:\s*(\d+)',info)
        if count:
            data['entries'] = int(count[1])
            data['full'] = int(bool(re.search(r'Overflow\s*:\s*true|Free Space\s*:\s*0\b',info)))
            if not data['full'] and data['entries']:
                recent = query('sel','list','last','5')
                data['records'] = re.findall(r'^\s*([a-fA-F0-9]+)\s*\|',recent,re.M)
                data['hardware'] = int(bool(re.search('memory|processor|voltage|critical|pci',recent,re.I)))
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
        sel = True
        while True:
            start = time.monotonic()
            send({'bmc':poll(sel)})
            sel = not sel
            time.sleep(max(1,30+start-time.monotonic()))
