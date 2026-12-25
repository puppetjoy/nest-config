#!/usr/bin/python3 -I
"""One inherited listener; no host network, bridge or published admin ports."""
import asyncio
import http.client
import json
import os
import signal
import socket
import ssl
import sys

SCRIPT = os.path.basename(__file__)
if SCRIPT == 'eyrie-s3-test.py':
    SCOPE, PORT, VOLUME_MB, COUNT = 'test', 18443, 1024, 720
    CLIENTS = {'172.22.4.2', '172.22.4.3', '172.22.4.4'}
elif SCRIPT == 'eyrie-s3-production.py':
    SCOPE, PORT, VOLUME_MB, COUNT = 'production', 19443, 4096, 660
    CLIENTS = {'172.22.4.2', '172.22.4.3', '172.22.4.4', '172.22.4.10', '172.22.4.11'}
else:
    raise SystemExit(2)
ADDRESS = ('172.22.4.3', PORT)
# Protected riscv64 manifest cd894a6073e9a34973138b1cf84e0055bf44ef3eec08a58bff2549833b566463
IMAGE = '37c2b6730eddc676a3ad1d7c035370563e227ac76a7eb8b05f4fa0c1d6fc831b'
ROOT = '/srv/eyrie/s3-' + SCOPE


def launch():
    listener = socket.create_server(ADDRESS, backlog=64)
    os.dup2(listener.fileno(), 3)
    os.set_inheritable(3, True)
    os.execv('/usr/bin/podman', [
        'podman', 'run', '--name=eyrie-s3-' + SCOPE, '--rm', '--pull=never', '--preserve-fds=1',
        '--network=none', '--read-only', '--read-only-tmpfs=false', '--user=65534:65534',
        '--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=128m,notmpcopyup', '--cap-drop=all',
        '--security-opt=no-new-privileges', '--memory=8g', '--memory-swap=8g', '--cpus=4',
        '--stop-timeout=60', '-e', 'HOME=/data', '-e', 'GOMEMLIMIT=5GiB', '-w', '/data',
        '-v', ROOT + '/private:/private:ro', '-v', ROOT + '/data:/data:rw',
        '-v', f'/usr/local/sbin/{SCRIPT}:/{SCRIPT}:ro',
        '--entrypoint=/usr/bin/python3', IMAGE, '-I', '/' + SCRIPT, 'serve'])


async def pipe(reader, writer):
    while chunk := await reader.read(65536):
        writer.write(chunk)
        await writer.drain()
    writer.write_eof()


async def relay(reader, writer):
    backend = None
    try:
        if writer.get_extra_info('peername')[0] not in CLIENTS:
            return
        async with asyncio.timeout(300):
            source, backend = await asyncio.open_connection('127.0.0.1', 8333)
            async with asyncio.TaskGroup() as group:
                group.create_task(pipe(reader, backend))
                group.create_task(pipe(source, writer))
    except* OSError:
        pass
    finally:
        writer.close()
        if backend:
            backend.close()


def denied_anonymous():
    context = ssl.create_default_context(cafile='/private/server.crt')
    conn = http.client.HTTPSConnection('127.0.0.1', 8333, context=context, timeout=3)
    try:
        conn.request('GET', '/')
        return conn.getresponse().status == 403
    except OSError:
        return False
    finally:
        conn.close()


async def serve():
    listener = socket.socket(fileno=3)
    if os.getuid() != 65534 or listener.getsockname() != ADDRESS or any(
            name not in {'lo', 'sit0'} for _, name in socket.if_nameindex()):
        raise RuntimeError('unexpected runtime')
    with open('/private/iam.json') as config:
        admin, = json.load(config)['identities']
        if admin['actions'] != ['Admin'] or not admin['credentials'][0]['secretKey']:
            raise RuntimeError('invalid bootstrap identity')
    os.umask(0o077)
    weed = await asyncio.create_subprocess_exec(
        '/opt/eyrie-s3/bin/weed', 'server', '-dir=/data', '-ip=127.0.0.1', '-ip.bind=127.0.0.1',
        f'-master.volumeSizeLimitMB={VOLUME_MB}', f'-volume.max={COUNT}', '-s3', '-s3.cert.file=/private/server.crt',
        '-s3.key.file=/private/server.key', '-s3.config=/private/iam.json')
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, weed.terminate)
    try:
        for _ in range(120):
            if weed.returncode is not None:
                break
            if await asyncio.to_thread(denied_anonymous):
                async with await asyncio.start_server(relay, sock=listener):
                    raise SystemExit(await weed.wait())
            await asyncio.sleep(1)
        raise RuntimeError('S3 TLS authorization gate failed')
    finally:
        if weed.returncode is None:
            weed.terminate()
            await weed.wait()


if __name__ == '__main__':
    if sys.argv[1:] == ['serve']:
        asyncio.run(serve())
    elif len(sys.argv) == 1 and os.getuid() == 0:
        launch()
    else:
        raise SystemExit(2)
