"""Local BGE-M3 admission and recovery. Never emit request or worker bodies."""
import base64
import collections
import concurrent.futures as futures
import fcntl
import hashlib
import http.client
import http.server
import json
import math
import os
import random
import socket
import sqlite3
import struct
import threading
import time
from typing import cast

SHORT, LONG = 'short', 'long'
CAPACITY = 128
GATE = '/var/lib/bge-speech.lock'
STATS = collections.Counter()
READY = threading.Event()


class Invalid(Exception):
    pass


class Busy(Exception):
    pass


class Local(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(f'/run/bge-{self.host}/worker.sock')


def call(lane, path, body=None):
    conn = Local(lane, timeout=15 if body else 2)
    try:
        conn.request('POST' if body else 'GET', path, json.dumps(body) if body else None,
                     {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise Busy
        return json.loads(response.read(2**20))
    finally:
        conn.close()


def count(text):
    tokens = call(SHORT, '/tokenize', dict(content=text, add_special=True, parse_special=True))['tokens']
    if not 2 <= len(tokens) <= 8192:
        raise Invalid
    return len(tokens)


def embed(lane, text, n):
    result = call(lane, '/v1/embeddings', dict(input=[text], model='bge-m3', encoding_format='base64'))
    row, = result['data']
    raw = base64.b64decode(row['embedding'], validate=True)
    v = struct.unpack('<1024f', raw)
    if len(v) != 1024 or not abs(math.hypot(*v) - 1) <= .001 or result['usage']['prompt_tokens'] != n:
        raise Busy
    return raw


def speech_active():
    # Speech holds a shared lock from arrival through response. Crashes release it.
    with open(GATE, 'rb') as gate:
        try:
            fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def admit(arrival, deadline):
    time.sleep(max(0, arrival + .25 - time.time()))
    while speech_active():
        STATS['speech_wait_ticks'] += 1
        if time.time() >= deadline:
            raise Busy
        time.sleep(.01)


def warm():
    for lane, sizes in [(SHORT, [11, 32, 128, 512]), (LONG, [134, 512, 2048, 8192])]:
        for i, n in enumerate(sizes):
            text = ' '.join(random.Random(f'2667:{i}').choices(('a', 'in', 'the', 'of'), k=n-2))
            if count(text) != n:
                raise Busy
            if lane == LONG:
                admit(time.time(), time.time()+30)
            embed(lane, text, n)


class Scheduler:
    def __init__(self, path):
        self.lock = threading.Lock()
        self.pending = {}
        self.pools = {lane: futures.ThreadPoolExecutor(1) for lane in (SHORT, LONG)}
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript('''
            PRAGMA secure_delete=ON;
            PRAGMA synchronous=FULL;
            PRAGMA journal_mode=WAL;
            PRAGMA wal_autocheckpoint=128;
            PRAGMA journal_size_limit=0;
            CREATE TABLE IF NOT EXISTS jobs (
                id BLOB PRIMARY KEY, text TEXT, n INTEGER, arrival REAL, attempts INTEGER DEFAULT 0,
                result BLOB, expires REAL);
        ''')
        with self.lock, self.db:
            self.prune()
            for key, text, n, arrival in self.db.execute(
                    'SELECT id,text,n,arrival FROM jobs WHERE result IS NULL ORDER BY arrival'):
                self.enqueue(key, text, n, arrival)
                STATS['recovered'] += 1

    def prune(self):
        # Do not replace a key while an old executor can still commit or delete it.
        self.db.execute('DELETE FROM jobs WHERE result IS NOT NULL AND expires <= ?', (time.time(),))
        if not self.pending:
            self.db.execute('DELETE FROM jobs WHERE result IS NULL AND expires <= ?', (time.time(),))
        self.db.execute('DELETE FROM jobs WHERE rowid IN (SELECT rowid FROM jobs WHERE result IS NOT NULL '
                        'ORDER BY expires DESC LIMIT -1 OFFSET 512)')

    def enqueue(self, key, text, n, arrival, reserved=False):
        lane = SHORT if n <= 128 else LONG
        job = self.pools[lane].submit(self.run, key, lane, text, n, arrival, reserved)
        self.pending[key] = job
        return job

    def run(self, key, lane, text, n, arrival, reserved):
        deadline = arrival + 59
        try:
            while time.time() < deadline:
                if lane == LONG:
                    admit(arrival, deadline)
                if not reserved:
                    with self.lock, self.db:
                        if not self.db.execute(
                                'UPDATE jobs SET attempts=attempts+1 WHERE id=? AND attempts<3', (key,)).rowcount:
                            raise Busy
                reserved = False
                if time.time() >= deadline:
                    raise Busy
                # Recheck after the synchronous ledger commit, immediately before dispatch.
                if lane == LONG:
                    admit(arrival, deadline)
                try:
                    value = embed(lane, text, n)
                except (OSError, http.client.HTTPException, Busy):
                    STATS['retries'] += 1
                    time.sleep(.5)
                    continue
                if time.time() >= deadline:
                    raise Busy
                with self.lock, self.db:
                    self.db.execute('UPDATE jobs SET result=?,text=NULL,expires=? WHERE id=?',
                                    (value, time.time()+60, key))
                STATS[lane] += 1
                return value
            raise Busy
        except Exception:
            STATS['failed'] += 1
            with self.lock, self.db:
                self.db.execute('DELETE FROM jobs WHERE id=?', (key,))
            raise
        finally:
            with self.lock:
                self.pending.pop(key, None)

    def submit(self, texts, arrival, deadline=None):
        rows = []
        for text in texts:
            rows.append((hashlib.sha256(text.encode()).digest(), text, count(text)))
            if time.time() >= (deadline or arrival + 59):
                raise Busy
        with self.lock:
            if len(self.pending) + len(rows) > CAPACITY:
                raise Busy
            with self.db:
                self.prune()
                # Reserve the first attempt in the durable admission transaction.
                self.db.executemany('INSERT OR IGNORE INTO jobs(id,text,n,arrival,expires,attempts) VALUES(?,?,?,?,?,1)',
                                    [(k, s, n, arrival, arrival+59) for k, s, n in rows])
            jobs = []
            for key, text, n in rows:
                job = self.pending.get(key)
                if job is None:
                    cached, = self.db.execute('SELECT result FROM jobs WHERE id=?', (key,)).fetchone()
                    if cached is None:
                        job = self.enqueue(key, text, n, arrival, reserved=True)
                    else:
                        STATS['reconciled'] += 1
                        job = futures.Future()
                        job.set_result(cached)
                jobs.append(job)
        return jobs, sum(n for _, _, n in rows)


class Server(http.server.ThreadingHTTPServer):
    scheduler: Scheduler
    request_queue_size = 64
    slots = threading.BoundedSemaphore(49)

    def verify_request(self, request, client_address):
        return client_address[0] in {'172.22.4.4', '172.22.4.2', '172.22.4.10', '172.22.4.11', '172.22.4.3'}

    def process_request(self, request, client_address):
        if self.slots.acquire(False):
            return super().process_request(request, client_address)
        STATS['refused'] += 1
        self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        STATS['disconnects'] += 1


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, format, *args):
        pass

    def reply(self, status, data):
        body = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == '/health':
            return self.reply(200 if READY.is_set() else 503, dict(ready=READY.is_set()))
        if self.path == '/metrics':
            return self.reply(200, dict(STATS, pending=len(cast(Server, self.server).scheduler.pending)))
        if self.path == '/v1/models':
            return self.reply(200, dict(object='list', data=[dict(id='bge-m3', object='model')]))
        self.reply(404, {})

    def do_POST(self):
        if self.path != '/v1/embeddings':
            return self.reply(404, {})
        arrival = time.time()
        try:
            if not READY.is_set():
                raise Busy
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 2**20 or 'Transfer-Encoding' in self.headers:
                raise Invalid
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise Invalid
            items = body.get('input')
            texts = [items] if isinstance(items, str) else items
            encoding = body.get('encoding_format', 'float')
            if (not isinstance(texts, list) or not 1 <= len(texts) <= 64 or
                    not all(isinstance(s, str) and len(s) <= 131072 for s in texts) or
                    encoding not in ('float', 'base64') or body.get('dimensions', 1024) != 1024):
                raise Invalid
            deadline = arrival + (2.95 if self.headers.get('X-Nest-Interactive') == '1' else 60)
            jobs, tokens = cast(Server, self.server).scheduler.submit(texts, arrival, deadline)
            data = []
            for i, job in enumerate(jobs):
                value = job.result(timeout=max(0, deadline-time.time()))
                vector = base64.b64encode(value).decode() if encoding == 'base64' else struct.unpack('<1024f', value)
                data.append(dict(index=i, object='embedding', embedding=vector))
            if time.time() >= deadline:
                raise TimeoutError
        except (Invalid, ValueError, RecursionError):
            return self.reply(400, {'error': {'message': 'Invalid embedding request'}})
        except Exception:
            STATS['unavailable'] += 1
            return self.reply(503, {'error': {'message': 'Embedding unavailable'}})
        STATS['requests'] += 1
        self.reply(200, dict(data=data, object='list', model='bge-m3',
                             usage=dict(prompt_tokens=tokens, total_tokens=tokens)))


def main():
    os.umask(0o077)
    sockets = [f"/run/bge-{lane}/worker.sock" for lane in (SHORT, LONG)]
    identities = [(os.stat(path).st_ino, os.stat(path).st_ctime_ns) for path in sockets]
    warm()
    with Server(('172.22.4.3', 18083), Handler) as server:
        scheduler = server.scheduler = Scheduler('/var/lib/bge/jobs.sqlite')
        READY.set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        while True:
            time.sleep(2)
            with scheduler.lock, scheduler.db:
                scheduler.prune()
            with scheduler.lock:
                if not scheduler.pending:
                    scheduler.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            if [(os.stat(path).st_ino, os.stat(path).st_ctime_ns) for path in sockets] != identities:
                os._exit(1)
            for lane in (SHORT, LONG):
                if call(lane, '/health')['status'] != 'ok':
                    raise Busy


if __name__ == '__main__':
    main()
