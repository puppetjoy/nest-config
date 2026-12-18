#!/usr/bin/env python3
"""Kubernetes HTTPConnect over a private API socket and pinned worker TLS."""
import asyncio
import ipaddress
import itertools
import json
import os
from pathlib import Path
import ssl
import sys

PORT = 19444
OK = b'HTTP/1.1 200 Connection Established\r\n\r\n'
DENIED = b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n'
UNAVAILABLE = b'HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n'
END = b'\r\n\r\n'


def request(target):
    # Kubernetes sends a literal loopback Host even for remote endpoints.
    return b'CONNECT ' + target + b' HTTP/1.1\r\nHost: 127.0.0.1' + END


def policy(destinations):
    routes = {}
    for address, port in destinations:
        ip = ipaddress.IPv4Address(address)
        if not isinstance(address, str) or not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified:
            raise ValueError('invalid cluster address')
        if type(port) is not int or not 1 <= port <= 65535 or port == PORT:
            raise ValueError('invalid cluster port')
        routes[request(f'{ip}:{port}'.encode())] = (address, port)
    if not routes:
        raise ValueError('empty destination policy')
    return routes


def identity(peer, server):
    pin = Path('identity_' + peer + '.crt').read_text()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.verify_flags = ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_verify_locations(cadata=pin)
    ctx.load_cert_chain('identity_local.crt', 'identity_local.key')
    return ctx, ssl.PEM_cert_to_DER_cert(pin)


async def copy(reader, writer):
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()


async def bridge(reader, writer, remote, upstream):
    tasks = [asyncio.create_task(copy(reader, upstream)), asyncio.create_task(copy(remote, writer))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def dial(peers, header):
    # Retry only the CONNECT handshake. Never replay an established stream.
    for address, (ctx, pin) in peers:
        writer = None
        try:
            async with asyncio.timeout(2):
                reader, writer = await asyncio.open_connection(address, PORT, ssl=ctx, limit=4096)
                if writer.get_extra_info('ssl_object').getpeercert(True) != pin:
                    return None
                writer.write(header)
                await writer.drain()
                reply = await reader.readuntil(END)
                if reply == OK:
                    stream, writer = (reader, writer), None
                    return stream
                if reply != UNAVAILABLE:
                    return None
        except (OSError, EOFError, asyncio.LimitOverrunError):
            pass
        finally:
            if writer:
                writer.close()
    raise ConnectionError('no available worker')


async def listen(config):
    routes = policy(config['destinations'])
    control = config['control']
    workers = config['workers']
    local = config['local']
    if len(workers) != 2 or len(set([control, *workers])) != 3 or local not in [control, *workers]:
        raise ValueError('invalid peer set')
    for address in [control, *workers]:
        ipaddress.IPv4Address(address)
    peers = [(ip, identity(ip, False)) for ip in workers] if local == control else []
    turns = itertools.cycle((peers, peers[::-1]))
    ctx, pin = identity(control, True) if local != control else (None, None)

    async def handle(reader, writer):
        upstream = None
        try:
            if local != control and (writer.get_extra_info('peername')[0] != control or
                                     writer.get_extra_info('ssl_object').getpeercert(True) != pin):
                return
            header = await asyncio.wait_for(reader.readuntil(END), 3)
            if header not in routes:
                writer.write(DENIED)
                await writer.drain()
                return
            try:
                if local == control:
                    result = await dial(next(turns), header)
                    if not result:
                        writer.write(DENIED)
                        await writer.drain()
                        return
                    remote, upstream = result
                else:
                    remote, upstream = await asyncio.wait_for(asyncio.open_connection(*routes[header]), 1.5)
            except OSError:
                writer.write(UNAVAILABLE)
                await writer.drain()
                return
            writer.write(OK)
            await writer.drain()
            await bridge(reader, writer, remote, upstream)
        except (OSError, EOFError, asyncio.LimitOverrunError):
            pass
        finally:
            writer.close()
            if upstream:
                upstream.close()

    if local == control:
        return await asyncio.start_unix_server(handle, path=config['socket'], limit=4096)
    return await asyncio.start_server(handle, local, PORT, ssl=ctx, limit=4096, ssl_handshake_timeout=3)


def managed(inventory, host):
    control = inventory['control']
    nodes = inventory['nodes']
    services = inventory['services']
    workers = [nodes['eagle'], nodes['kite']]
    if host not in ('kestrel', 'eagle', 'kite') or not services:
        raise ValueError('unexpected relay host or empty service map')
    for addresses, subnet in [([control, *nodes.values()], '172.22.4.0/24'),
                              (list(services.values()), '10.96.0.0/12')]:
        network = ipaddress.IPv4Network(subnet)
        if len(set(addresses)) != len(addresses) or any(
                ipaddress.IPv4Address(ip) not in network or
                ip in (str(network.network_address), str(network.broadcast_address)) for ip in addresses):
            raise ValueError('duplicate or out-of-range address')
    return {'control': control, 'workers': workers, 'local': control if host == 'kestrel' else nodes[host],
            'socket': '/run/eyrie-egress/api.sock',
            'destinations': [(ip, 443) for ip in services.values()] + [(ip, 10250) for ip in nodes.values()]}


async def main():
    os.umask(0o077)
    config = managed(json.loads(Path(sys.argv[1]).read_text()), os.uname().nodename.split('.')[0])
    os.chdir(os.environ['CREDENTIALS_DIRECTORY'])
    async with await listen(config) as server:
        if config['local'] == config['control']:
            os.chmod(config['socket'], 0o660)
        await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())