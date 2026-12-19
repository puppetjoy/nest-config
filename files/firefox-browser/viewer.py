"""Terminate viewer control frames without running or restarting the desktop."""
import asyncio
import os
from pathlib import Path
import ssl
import subprocess
import tempfile

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from websockets.typing import Origin, Subprotocol

ORIGIN = Origin(os.environ['VIEWER_ORIGIN'])
UPSTREAM = 'wss://' + os.environ['KASM_HOST'] + ':6901/websockify'
ASSET, = Path('/opt/kasmweb/share/kasmvnc/www/assets').glob('ui-*.js')

# Extend the pinned Kasm client at its disconnect callback. Its reconnect
# preference only handles clean closes, and can retry forever. Only recover
# established sessions lost to transport failure, never intentional exits,
# server notices or initial refusals. Keep the budget across rapid flaps.
HOOK = 'disconnectFinished(n){'
RECOVERY = '''
    if (!o.inhibitReconnect && !n.detail.serverNotice &&
        (o.connected || o.nestRetries) && [1006, 1011, 1012, 1013].includes(n.detail.code)) {
        clearTimeout(o.nestStable);
        const delay = [1000, 2000, 4000, 8000][o.nestRetries || 0];
        if (delay) {
            o.nestRetries = (o.nestRetries || 0) + 1;
            o.connected = false;
            o.rfb = undefined;
            o.monitors = [];
            o.sortedMonitors = [];
            o.updateVisualState('reconnecting');
            o.reconnectCallback = setTimeout(o.reconnect, delay);
            return;
        }
    }
    o.nestRetries = 0;
'''


def viewer():
    source = ASSET.read_text()
    changes = {
        HOOK: HOOK + RECOVERY,
        # Kasm clears the close code in _fail while a retry is handshaking.
        'this._fail("Connection closed "+t)': 'this._fail("Connection closed "+t,e.code)',
        '_fail(e){switch(this._rfbConnectionState)': '_fail(e,nestCode=null){switch(this._rfbConnectionState)',
        'this._disconnectReason=e,this._disconnectCode=null': 'this._disconnectReason=e,this._disconnectCode=nestCode',
        'connectFinished(n){o.connected=!0': 'connectFinished(n){clearTimeout(o.nestStable);'
        'o.nestStable=setTimeout(()=>{o.nestRetries=0},30000);o.connected=!0',
        'cancelReconnect(){': 'cancelReconnect(){o.nestRetries=0;o.inhibitReconnect=true;',
        'o.getSetting("reconnect",!1)===!0&&!o.inhibitReconnect': 'false',
    }
    for before, after in changes.items():
        if source.count(before) != 1:
            raise RuntimeError('Review Kasm viewer integration before upgrading')
        source = source.replace(before, after)
    return source


SCRIPT = viewer()


def request_handler(client, request):
    path = request.path.partition('?')[0]
    if path == '/assets/' + ASSET.name:
        response = client.respond(200, SCRIPT)
        del response.headers['Content-Type']
        response.headers['Content-Type'] = 'text/javascript; charset=utf-8'
        response.headers['Cache-Control'] = 'no-store'
        return response
    if path != '/websockify':
        return client.respond(404, 'Not found')
    return None


async def copy(source, destination):
    async for message in source:
        await destination.send(message)


async def relay(client):
    # Same pod-generated certificate as Contour's existing TLS backend.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        # Xvnc ignores PING; keep that hop free of WebSocket probes. The
        # downstream websockets endpoint answers Firefox's network probes.
        async with connect(UPSTREAM, ssl=context, origin=ORIGIN, subprotocols=[Subprotocol('binary')],
                           compression=None, proxy=None, ping_interval=None, open_timeout=5,
                           close_timeout=1, max_size=32 << 20) as desktop:
            tasks = [asyncio.create_task(copy(client, desktop)), asyncio.create_task(copy(desktop, client))]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            if desktop.close_code in (1000, 1001):
                await client.close(desktop.close_code)
                return
    except (ConnectionClosed, InvalidHandshake, OSError, TimeoutError):
        pass
    await client.close(1011, 'Desktop transport closed')


async def main():
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory() as directory:
        key, cert = Path(directory, 'key'), Path(directory, 'cert')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
                        '-nodes', '-days', '365', '-subj', '/CN=viewer', '-keyout', key, '-out', cert], check=True)
        tls.load_cert_chain(cert, key)
    async with serve(relay, '0.0.0.0', 7443, ssl=tls, origins=[ORIGIN], subprotocols=[Subprotocol('binary')],
                     process_request=request_handler, compression=None, close_timeout=1,
                     max_size=32 << 20, server_header=None) as server:
        await server.serve_forever()


if __name__ == '__main__':
    asyncio.run(main())
