"""Loopback mTLS and stream test. No kubelet, NBD device or external connection."""
import asyncio
from dataclasses import replace
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
from uuid import uuid4
import relay
from publish_guard import Permit


def credentials():
    def run(args):
        subprocess.run(['openssl', *args.split()], check=True, capture_output=True)
    key = '-newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 1'
    run(f'req -x509 {key} -subj /CN=test -keyout ca.key -out ca.crt -addext basicConstraints=critical,CA:TRUE')
    for host in relay.IPS:
        role = 'serverAuth' if host == 'kestrel' else 'clientAuth'
        run(f'req -new {key} -keyout {host}.key -out req -subj /CN={host}.lab')
        Path('ext').write_text(f'basicConstraints=critical,CA:FALSE\nextendedKeyUsage={role}\nsubjectAltName=DNS:{host}.lab\n')
        run(f'x509 -req -in req -CA ca.crt -CAkey ca.key -days 1 -extfile ext -out {host}.crt')


async def trial(kind):
    nonce = secrets.token_bytes(32)
    p = Permit('eagle', kind + '-eagle', str(uuid4()), str(uuid4()), kind, '1234', str(uuid4()))
    other = replace(p, worker='kite', pod=kind + '-kite', uid=str(uuid4()))
    if kind == 'block':
        try:
            relay.Epoch([p, other], nonce)
        except ValueError:
            pass
        else:
            raise AssertionError('dual owner')
    epoch = relay.Epoch([p] if kind == 'block' else [p, other], nonce)
    calls = []

    async def echo(reader, writer):
        try:
            writer.write(await reader.readexactly(65536))
            await writer.drain()
        finally:
            writer.close()

    async def backend(name, block):
        calls.append((name, block))
        return await asyncio.open_unix_connection(kind)

    relay.backend = backend
    ctx = relay.tls('kestrel')

    async def accept(r, w):
        await relay.serve('kestrel', ctx, epoch, r, w)

    async with await asyncio.start_unix_server(echo, kind), await asyncio.start_server(accept, '127.0.0.1', 0, ssl=ctx) as listener:
        async def attempt(peer, source, token, ok):
            r, w = await asyncio.open_connection(*listener.sockets[0].getsockname(), ssl=relay.tls(peer),
                         server_hostname='kestrel.lab', local_addr=(relay.IPS[source], 0))
            try:
                w.write(token)
                await w.drain()
                assert await r.read(1) == (b'+' if ok else b'')
                if ok:
                    data = secrets.token_bytes(65536)
                    w.write(data)
                    await w.drain()
                    assert await r.readexactly(len(data)) == data
            finally:
                w.close()
                await w.wait_closed()

        token = relay.ticket(p, nonce)
        await attempt('kite', 'eagle', token, False)
        await attempt('eagle', 'kite', token, False)
        await attempt('eagle', 'eagle', relay.ticket(p, secrets.token_bytes(32)), False)
        await attempt('eagle', 'eagle', relay.ticket(replace(p, guid='456'), nonce), False)
        assert not calls
        # Exercise the real worker connector, substituting only the loopback
        # socket and ephemeral destination for the original netns descriptor.
        import socket
        def outside(host):
            sock = socket.socket()
            sock.setblocking(False)
            sock.bind((relay.IPS[host], 0))
            return sock
        relay.outside = outside
        relay.IPS['kestrel'] = '127.0.0.1'
        relay.PORT = listener.sockets[0].getsockname()[1]
        reader, writer = await relay.connect('eagle', relay.tls('eagle'), relay.Epoch([p], nonce))
        data = secrets.token_bytes(65536)
        writer.write(data)
        await writer.drain()
        assert await reader.readexactly(len(data)) == data
        writer.close()
        await writer.wait_closed()
        await attempt('kite', 'kite', relay.ticket(other, nonce), kind == 'files')
        await attempt('eagle', 'eagle', token, kind == 'files')
        assert calls == ([('eagle', True)] if kind == 'block' else [('eagle', False), ('kite', False), ('eagle', False)])
        print(kind, 'mTLS identity, epoch, stream and replay checks passed')


if __name__ == '__main__':
    import contextlib
    import json
    from unittest.mock import patch
    tunnel = dict(ifindex=2, link_type='sit', operstate='DOWN', flags=['NOARP'], addr_info=[])
    tunnel['netns-immutable'] = True
    with patch('socket.if_nameindex', return_value=[(1, 'lo'), (2, 'sit0')]):
        assert not relay.loopback_only('kite')
        for changes, routes, ok in [({}, [], True), ({'flags': ['UP']}, [], False),
                                    ({'addr_info': [{}]}, [], False), ({'link_type': 'ether'}, [], False),
                                    ({}, [{'dev': 'sit0'}], False)]:
            outputs = [json.dumps([tunnel | changes]), '[]', json.dumps(routes)]
            with patch('subprocess.check_output', side_effect=outputs):
                assert relay.loopback_only('kestrel') is ok
    relay.IPS.update(eagle='127.0.0.10', kite='127.0.0.11')
    with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
        credentials()
        for mode in ('block', 'files'):
            asyncio.run(asyncio.wait_for(trial(mode), 10))
