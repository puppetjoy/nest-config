"""One export per private netns. No ownership transfer within a block epoch."""
import asyncio
import hashlib
import os
import socket
import ssl
import sys
import time
from pathlib import Path
from publish_guard import Permit

IPS = {'eagle': '172.22.4.10', 'kite': '172.22.4.11', 'kestrel': '172.22.4.3'}
PORT = 42460


def loopback_only(host):
    links = socket.if_nameindex()
    if links == [(1, 'lo')]:
        return True
    # Kestrel creates a dormant fallback tunnel in every new namespace.
    if host != 'kestrel' or links != [(1, 'lo'), (2, 'sit0')]:
        return False
    import json
    import subprocess
    def ip(*args):
        return json.loads(subprocess.check_output(['ip', '-j', *args], timeout=5))
    tunnel, = ip('-d', 'addr', 'show', 'dev', 'sit0')
    return (tunnel['ifindex'] == 2 and tunnel['link_type'] == 'sit' and tunnel['netns-immutable']
            and tunnel['operstate'] == 'DOWN' and 'UP' not in tunnel['flags'] and not tunnel['addr_info']
            and all(route.get('dev') == 'lo' for family in ('-4', '-6')
                    for route in ip(family, 'route', 'show', 'table', 'all')))


def ticket(permit, nonce):
    if len(nonce) != 32:
        raise ValueError('epoch')
    return hashlib.sha256(nonce + permit.handle.encode() + permit.worker.encode() + permit.uid.encode()).digest()


class Epoch:
    def __init__(self, permits, nonce):
        if not permits or len({p.handle for p in permits}) != 1 or len({p.worker for p in permits}) != len(permits):
            raise ValueError('ambiguous epoch')
        self.block = permits[0].kind == 'block'
        if self.block and len(permits) != 1:
            raise ValueError('exclusive owner required')
        self.tickets = {p.worker: ticket(p, nonce) for p in permits}
        self.spent = False

    def admit(self, ip, san, challenge):
        if self.spent:
            raise PermissionError('spent')
        for name, expected in self.tickets.items():
            if ip == IPS[name] and tuple(san) == (('DNS', name + '.lab'),) and challenge == expected:
                self.spent = self.block
                return name
        raise PermissionError('peer')


def outside(host):
    inner = os.open('/proc/self/ns/net', os.O_RDONLY)
    try:
        if os.path.samestat(os.fstat(inner), os.fstat(8)):
            raise PermissionError('not isolated')
        os.setns(8, os.CLONE_NEWNET)
        with_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        with_socket.setblocking(False)
        with_socket.bind((IPS[host], PORT if host == 'kestrel' else 0))
        return with_socket
    finally:
        os.setns(inner, os.CLONE_NEWNET)
        os.close(inner)


def tls(host):
    server = host == 'kestrel'
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.hostname_checks_common_name = False
    ctx.load_verify_locations('ca.crt')
    ctx.load_cert_chain(host + '.crt', host + '.key')
    return ctx


async def pump(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


async def backend(name, block):
    if block:
        return await asyncio.open_unix_connection('/run/roost.sock')
    low = 700 if name == 'kite' else 800
    ip = '127.0.0.' + IPS[name].split('.')[-1]
    for port in range(low, low + 100):
        try:
            return await asyncio.open_connection('127.0.0.1', 2049, local_addr=(ip, port))
        except OSError as exc:
            if exc.errno != 98:
                raise
    raise RuntimeError('no reserved port')


async def connect(host, ctx, epoch):
    sock = outside(host)
    try:
        await asyncio.get_running_loop().sock_connect(sock, (IPS['kestrel'], PORT))
        reader, writer = await asyncio.open_connection(sock=sock, ssl=ctx, server_hostname='kestrel.lab')
    except BaseException:
        sock.close()
        raise
    try:
        writer.write(epoch.tickets[host])
        await writer.drain()
        if await reader.readexactly(1) != b'+':
            raise PermissionError('not granted')
        return reader, writer
    except BaseException:
        writer.close()
        raise


async def serve(host, ctx, epoch, reader, writer):
    tasks = []
    writers = [writer]
    try:
        async with asyncio.timeout(8):
            if host == 'kestrel':
                name = epoch.admit(writer.get_extra_info('peername')[0],
                                   writer.get_extra_info('peercert')['subjectAltName'],
                                   await reader.readexactly(32))
                remote, dest = await backend(name, epoch.block)
                writer.write(b'+')
            else:
                remote, dest = await connect(host, ctx, epoch)
            writers.append(dest)
        tasks = [asyncio.create_task(pump(reader, dest)), asyncio.create_task(pump(remote, writer))]
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (OSError, asyncio.IncompleteReadError) as exc:
        print('stream closed', type(exc).__name__, flush=True)
    finally:
        for task in tasks:
            task.cancel()
        for w in writers:
            w.close()
        await asyncio.gather(*tasks, return_exceptions=True)


async def main(deadline, *paths):
    nonce = Path('epoch').read_text().strip()
    import json
    host = socket.gethostname().split('.')[0]
    epoch = Epoch([Permit(**json.loads(Path(p).read_text())) for p in paths], bytes.fromhex(nonce))
    if os.geteuid() or not os.path.samefile('/proc/1/ns/net', '/proc/self/ns/net'):
        raise PermissionError('namespace')
    if not loopback_only(host) or os.path.samefile('/proc/self/ns/net', '/proc/self/fd/8'):
        raise PermissionError('not loopback-only')
    ctx = tls(host)
    # The launcher creates a fresh root-only directory and PKI per session.
    # Never resume an interrupted block session, even with the same credentials.
    with open('relay.started', 'x') as receipt:
        receipt.write(host + '\n')
    if not 0 < int(deadline) - time.clock_gettime(time.CLOCK_BOOTTIME) <= 1800:
        raise PermissionError('lease')

    async def relay(reader, writer):
        await serve(host, ctx, epoch, reader, writer)

    if host == 'kestrel':
        listener = await asyncio.start_server(relay, sock=outside(host), ssl=ctx, ssl_handshake_timeout=5, backlog=8)
    else:
        if host not in epoch.tickets or os.path.samefile('/proc/self/ns/net', '/proc/self/fd/8'):
            raise PermissionError('wrong worker or namespace')
        listener = await asyncio.start_server(relay, '127.0.0.1', 10809 if epoch.block else 2049, backlog=4)
    async with listener:
        print('relay-ready', flush=True)
        while (left := int(deadline) - time.clock_gettime(time.CLOCK_BOOTTIME)) > 0:
            await asyncio.sleep(min(1, left))


if __name__ == '__main__':
    asyncio.run(main(*sys.argv[1:]))
