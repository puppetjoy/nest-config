#!/usr/bin/python3
import collections
import hashlib
import hmac
import http.server
import json
import os
from pathlib import Path
import queue
import re
import selectors
import socket
import subprocess
import threading
import time
import urllib.request
from events import classify
from bmc import FANS

HOST = '172.22.4.2'
BOARD = '172.22.4.5'
STATE = Path('/var/lib/falcon-watch')
RUN = Path('/run/falcon-watch')
LEVEL = ('recovery','advisory','warning','critical')


def credential(name):
    return (Path(os.environ['CREDENTIALS_DIRECTORY'])/name).read_bytes()


def telegram(text):
    token,chat = credential('falcon-telegram').decode().strip().splitlines()
    body = json.dumps({'chat_id':chat,'text':text}).encode()
    request = urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',body,
                                     {'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=8) as response:
        answer = json.load(response)
    msg = answer['result']
    assert answer['ok'] and str(msg['chat']['id']) == chat and msg['text'] == text
    return msg['message_id']


def notify(q,health):
    while True:
        item = q.get()
        message,done = item if isinstance(item,tuple) else (item,None)
        while True:
            try:
                health['telegram_id'] = telegram(message)
                health['telegram_failed'] = 0
                if done:
                    done.set()
                break
            except Exception:
                health['telegram_failed'] = 1
                time.sleep(15)


def diagnosis(power, serial, network, host):
    if power == 0:
        return 'BMC reports chassis off; cause unknown'
    if not network:
        return 'observer network suspect; host state uncertain'
    if host:
        return 'host responds; sampler or telemetry path suspect'
    if serial:
        return 'serial activity continues; host network loss likely'
    if power == 1:
        return 'powered; possible host stall or network loss'
    return 'host and BMC unavailable; power or connectivity uncertain'


class Recorder:
    def __init__(self,send,now,state=STATE,run=None):
        self.send = send
        self.state = state
        self.ring = collections.deque(maxlen=150)
        self.pending = []
        self.incident: Path | None = None
        self.end = self.flush_at = 0
        self.active = {}
        self.start = self.last = now
        self.previous = {}
        self.health = {'started':int(time.time())}
        self.power = self.sol = self.serial = self.sensors = self.sel = float('-inf')
        self.bmc = {}
        self.events = {}
        self.sequence = 0
        self.bursts = {}
        self.run = run
        self.inflight = self.saved = None
        path = self.state/'hardware.json'
        try:
            self.log: dict = json.loads(path.read_text())
        except (FileNotFoundError,json.JSONDecodeError) as exc:
            self.log = dict(cursor=['',0,None],seen=[],recent=[],pending=[],quiet=0,
                            moving={name:True for name in FANS[:8]})
            if isinstance(exc,json.JSONDecodeError):
                self.log['pending'].append('Falcon: invalid SEL checkpoint; replaying available records')
        self.publish_cursor()

    def checkpoint(self):
        # Commit evidence and pending delivery together before advertising a cursor.
        body = json.dumps(self.log,separators=(',',':'))
        if body == self.saved:
            return
        tmp = self.state/'hardware.tmp'
        with tmp.open('w') as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self.state/'hardware.json')
        directory = os.open(self.state,os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        self.saved = body
        self.publish_cursor()

    def publish_cursor(self):
        if self.run:
            tmp = self.run/'cursor.tmp'
            tmp.write_text(json.dumps(self.log['cursor']))
            tmp.chmod(0o640)
            tmp.replace(self.run/'cursor')

    def deliver(self):
        if self.inflight and self.inflight.is_set():
            self.log['pending'].pop(0)
            self.checkpoint()
            self.inflight = None
        if not self.inflight and self.log['pending']:
            message = self.log['pending'][0]
            if self.run:
                done = threading.Event()
                if self.send((message,done)):
                    self.inflight = done
            else:
                self.send(message)
                self.log['pending'].pop(0)
                self.checkpoint()
        self.health['hardware_pending'] = len(self.log['pending'])

    def hardware(self,now,d):
        log = self.log
        messages = []
        if 'fans' in d and d.get('power') == 1:
            speeds = d['fans']
            self.alert(now,'fan tach coverage',2 if set(speeds) != set(FANS) else 0,sticky=True)
            for name,rpm in speeds.items():
                self.health[name+'_rpm'] = rpm
                was = log['moving'].get(name)
                if rpm and was is False:
                    messages.append(f'{name} spinning again ({rpm} RPM)')
                if not rpm and was is True:
                    messages.append(f'{name} stopped (0 RPM, chassis on)')
                if rpm or was is not None:
                    log['moving'][name] = bool(rpm)
        self.health['stopped_fans'] = list(log['moving'].values()).count(False)
        if d.get('sel_error') or d.get('partial'):
            self.alert(now,'SEL read',2,'incomplete; retrying',True)
        # Backpressure on a long Telegram outage: keep SEL entries on the
        # controller rather than advancing past messages that cannot be queued.
        if d.get('base') == log['cursor'] and len(log['pending']) <= 220:
            self.sel = now
            if not d.get('partial'):
                self.alert(now,'SEL read',0,'succeeded')
            if d['gap'] and not log.get('gap'):
                messages.append('SEL continuity lost; rescanning available events')
            log['gap'] = d['gap']
            for raw,quiet,detail in d['batch']:
                if raw in log['seen']:
                    continue
                log['seen'].append(raw)
                log['recent'].append([int(time.time()),raw,quiet,detail])
                if quiet:
                    log['quiet'] += 1
                else:
                    number = int.from_bytes(bytes.fromhex(raw[:4]),'little')
                    messages.append(f'SEL {number:04x}: {detail}')
            log['seen'] = log['seen'][-4096:]
            log['recent'] = log['recent'][-128:]
            log['cursor'] = d['cursor']
        self.health['quiet_fan_events'] = log['quiet']
        for message in messages:
            self.record(now,'hardware',message)
            if len(log['pending']) < 256:
                log['pending'].append('Falcon: '+message)
            elif not log['pending'][-1].startswith('Falcon: delivery overflow'):
                log['pending'].append('Falcon: delivery overflow; inspect local hardware evidence')
        self.checkpoint()
        self.deliver()

    def record(self,now,kind,value):
        line = json.dumps([time.time(),kind,value],separators=(',',':'))+'\n'
        self.ring.append(line)
        if self.incident:
            self.pending.append(line)
            if len(self.pending) >= 64:
                self.flush(now)

    def flush(self,now):
        if self.pending and self.incident:
            with self.incident.open('a') as out:
                out.writelines(self.pending)
                out.flush()
                os.fsync(out.fileno())
            self.pending.clear()
        self.flush_at = now+15
        if self.incident and (now >= self.end or self.incident.stat().st_size > 4194304):
            self.incident = None

    def alert(self,now,key,level,detail='',sticky=False):
        previous = self.active.get(key)
        if not level:
            if not previous:
                return
            del self.active[key]
        else:
            self.active[key] = (max(level,previous[0] if previous else 0),None if sticky else now+120)
            if previous and level <= previous[0]:
                return
        message = f'Falcon {LEVEL[level]}: {key} {detail}'.strip()
        self.record(now,'alert',message)
        if not self.incident:
            self.incident = self.state/f'incident-{time.time_ns()}.jsonl'
            self.pending = list(self.ring)
            for old in sorted(self.state.glob('incident-*.jsonl'))[:-19]:
                old.unlink()
        self.end = now+120
        self.flush(now)
        self.send(message)

    def event(self,now,source,event):
        if not event:
            return
        category,level,port = event
        self.health[source+'_events'] = self.health.get(source+'_events',0)+1
        if source == 'sol':
            self.serial = now
        if category == 'probe':
            self.health[source+'_probe'] = int(time.time())
            return
        if level == 1 and source == 'counter':
            bucket = self.bursts.setdefault(port,collections.deque(maxlen=4))
            bucket.append(now)
            if len(bucket) >= 4 and now-bucket[0] < 60:
                level = 2
        if port and port not in self.previous.get('ports',{}):
            port = next((p for p,(_,devs) in self.previous.get('ports',{}).items()
                         if any(d.startswith(port+'=') for d in devs)), 'unmapped')
        key = (category+' '+port).strip()
        if now-self.events.get((source,key,level),-1) >= 1:
            self.record(now,source,event)
            self.events[source,key,level] = now
        if level:
            self.alert(now,key,level,source)

    def sample(self,now,d):
        old = self.previous
        if d['ts'] <= self.sequence:
            return
        self.sequence = d['ts']
        self.last = now
        self.previous = d
        self.record(now,'heartbeat',d)
        self.health['received'] = self.health.get('received',0)+1
        if old and old['boot'] != d['boot']:
            self.alert(now,'reboot',2,'boot identity changed')
            old = {}
        self.alert(now,'heartbeat',0,'received again')
        self.alert(now,'port coverage',2 if len(d['totals']) < 6 else 0,sticky=True)
        for port,counts in d['totals'].items():
            baseline = old.get('totals',{}).get(port,[0,0,0])
            for i in (2,1,0):
                amount = max(counts[i]-baseline[i],d['delta'][port][i])
                if amount > 0:
                    self.event(now,'counter',('pcie',2 if i == 0 and amount >= 4 else i+1,port))
                    break
        for latency,_,_ in d['nvme'].values():
            if latency and latency > 100:
                self.alert(now,'NVMe mean latency',2,f'{latency} ms')
        for _,status,*counts in d['aux'].get('pools',[0,[]])[1]:
            if status != 'ONLINE' or any(map(int,counts)):
                self.alert(now,'ZFS',2,'pool status or error counters')
                break
        for i,values in enumerate(d['ecc']):
            if sum(values) > sum(old.get('ecc',[[],[]])[i]):
                self.alert(now,'ECC',i+2)

    def management(self,now,d):
        self.record(now,'bmc',d)
        if 'power' in d:
            self.power = now
            self.alert(now,'chassis off',0 if d['power'] else 3,sticky=True)
        if '+3.3V' in d and '+3.3VSB' in d:
            self.sensors = now
            for rail in ('+3.3V','+3.3VSB'):
                self.alert(now,rail,2 if d[rail] <= 2.98 else 0,'BMC estimate, not calibrated',True)
        self.hardware(now,d)
        self.bmc.update({k:v for k,v in d.items() if isinstance(v,(int,float)) and type(v) != bool})

    def tick(self,now,probe):
        self.deliver()
        age = now-self.last
        if age > 17 and ('heartbeat' not in self.active or self.active['heartbeat'][0] < 3 and age > 40):
            detail = diagnosis(self.bmc.get('power') if now-self.power < 55 else None,
                               self.serial > self.last,probe('172.22.4.1'),probe(HOST))
            self.alert(now,'heartbeat',3 if age > 40 else 2,detail,True)
        if now-self.start > 100:
            for name,failed in [('BMC',now-self.power>75 or now-self.sensors>75),
                                ('SEL coverage',now-self.sel>130),
                                ('SEL full or overflow',self.bmc.get('full')),
                                ('SOL',now-self.sol>90)]:
                self.alert(now,name,1 if failed else 0,'degraded' if failed else '',True)
        for key,(_,expires) in list(self.active.items()):
            if expires and expires <= now:
                del self.active[key]  # End duplicate suppression, not a recovery.
        if self.incident and now >= self.flush_at:
            self.flush(now)

    def metrics(self,now):
        data = dict(self.health,heartbeat_age_seconds=int(now-self.last),sol=int(now-self.sol<15),
                    bmc=int(now-self.power<75),sel_fresh=int(now-self.sel<130),
                    severity=max((v[0] for v in self.active.values()),default=0))
        if self.health.get('stopped_fans'):
            data['severity'] = 3
        for k,v in self.bmc.items():
            if isinstance(v,(int,float)):
                data['bmc_'+re.sub(r'\W','_',k)] = v
        data['observer_timestamp_seconds'] = int(time.time())
        if self.previous:
            d = self.previous
            data['load'] = d['load']
            for port,values in d['totals'].items():
                for kind,value in zip(('corrected','nonfatal','fatal'),values):
                    data['aer_total{port="%s",socket="%s",kind="%s"}'%(port,d['ports'][port][0],kind)] = value
            for k,(_,values) in d['aux'].items():
                if k == 'context':
                    data.update(values)
                if k == 'gpu' and values:
                    data['gpu_percent'] = values[0]
            for name,(ms,depth,_) in d['nvme'].items():
                data[name+'_ms'] = ms
                data[name+'_inflight'] = depth
        return ''.join(f'falcon_{k} {v}\n' for k,v in data.items() if v is not None).encode()


def ping(host):
    try:
        return subprocess.run(['ping','-c1','-W1',host],capture_output=True,timeout=2).returncode == 0
    except (OSError,subprocess.TimeoutExpired):
        return False


def receive(rec,key,port,packet,now):
    if port == 9514:
        sig,payload = packet[:32],packet[32:]
        if hmac.compare_digest(sig,hmac.digest(key,payload,hashlib.sha256)):
            d = json.loads(payload)
            if abs(d['ts']-time.time_ns()) < 15000000000:
                rec.sample(now,d)
    elif port == 6666:
        rec.event(now,'netconsole',classify(packet.decode(errors='ignore')[:1024]))
    elif port == 9515:
        m = re.fullmatch(rb'(probe|pcie|nvme|kernel|zfs|gpu|ecc) ([0-3]) ((?:[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7])?)',packet)
        if m:
            rec.event(now,'journal',(m[1].decode(),int(m[2]),m[3].decode()))
    else:
        d = json.loads(packet)
        if 'bmc' in d:
            rec.management(now,d['bmc'])
        if 'sol' in d:
            rec.sol = now if d['sol'] else float('-inf')
        if 'serial' in d:
            rec.serial = now
        if 'sol_event' in d:
            rec.event(now,'sol',d['sol_event'])


def main():
    key = credential('key')
    q = queue.Queue(64)
    def push(message):
        if not q.full():
            q.put_nowait(message)
            return True
        return False
    rec = Recorder(push,time.monotonic(),run=RUN)
    threading.Thread(target=notify,args=(q,rec.health),daemon=True).start()
    sel = selectors.DefaultSelector()
    for port in (9514,9515,6666,0):
        sock = socket.socket(socket.AF_INET if port else socket.AF_UNIX,socket.SOCK_DGRAM)
        if port:
            sock.bind((BOARD,port))
        else:
            path = RUN/'in'
            path.unlink(missing_ok=True)
            sock.bind(str(path))
            path.chmod(0o660)
        sel.register(sock,selectors.EVENT_READ,port)
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,format,*args):
            pass
        def do_GET(self):
            self.send_response(200 if self.path == '/metrics' else 404)
            self.send_header('Content-Type','text/plain; version=0.0.4')
            self.end_headers()
            if self.path == '/metrics':
                self.wfile.write(snapshot)
    class Server(http.server.HTTPServer):
        def get_request(self):
            client,address = super().get_request()
            client.settimeout(2)
            return client,address
    snapshot = b''
    server = Server((BOARD,9516),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    tick = 0
    while True:
        for k,_ in sel.select(1):
            assert isinstance(k.fileobj,socket.socket)
            packet,address = k.fileobj.recvfrom(16384)
            if not k.data or address[0] == HOST:
                receive(rec,key,k.data,packet,time.monotonic())
        now = time.monotonic()
        if now >= tick:
            rec.tick(now,ping)
            snapshot = rec.metrics(now)
            tick = now+1


if __name__ == '__main__':
    main()
