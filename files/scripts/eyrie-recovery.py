#!/usr/bin/python3 -I
"""Publish a sealed standalone control snapshot, never a live database copy."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import time


DEST = Path('/nest/backup/eyrie-control')
CERT = Path('/etc/eyrie-recovery.pem')
BIN = '/opt/eyrie-control/bin/'
LEDGER = Path('/var/lib/eyrie-controller/claims.db')


def require(ok):
    if not ok:
        raise RuntimeError('recovery invariant failed')


def run(*args):
    return subprocess.check_output(args, timeout=150).strip()


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory():
    return run('zfs', 'list', '-Hpr', '-o', 'name,guid,volsize,quota,refquota', 'roost/eyrie')


def inputs():
    files = {}
    for root in [Path('/srv/eyrie/keys')] + [Path('/etc/eyrie-' + name) for name in
            ('issuers', 'apiserver', 'controller-manager', 'scheduler', 'etcd', 'controller', 'egress')]:
        require(root.resolve() == root and root.is_dir())
        for base, _, names in os.walk(root, onerror=fail):
            for name in names:
                path = Path(base) / name
                info = path.lstat()
                require(info.st_uid == 0 and info.st_mode == 0o100600 and info.st_size < 1048576)
                files[path] = digest(path)
    require(Path('/srv/eyrie/keys/controller/bundle') in files)
    return files


def fail(error):
    raise error


def capture():
    run('/usr/local/sbin/eyrie-control-check')
    require(run('findmnt', '-nro', 'SOURCE', '-M', '/var/lib/eyrie-etcd') == b'kestrel/crypt/eyrie-etcd')
    require(LEDGER.parent.is_mount() and LEDGER.is_file())
    before = inventory()
    files = inputs()
    Path('datasets').write_bytes(before + b'\n')
    with sqlite3.connect(LEDGER.as_uri() + '?mode=ro', uri=True) as source:
        version = source.execute('PRAGMA data_version').fetchone()
        with sqlite3.connect('claims.db') as copy:
            source.backup(copy)
            require(copy.execute('PRAGMA integrity_check').fetchall() == [('ok',)])
            require(copy.execute('SELECT count(*) FROM claims').fetchone()[0] > 0)
        copy.close()
        run(BIN + 'etcdctl', '--endpoints=https://127.0.0.1:2379', '--cacert=/etc/eyrie-apiserver/etcd.crt',
            '--cert=/etc/eyrie-apiserver/client.crt', '--key=/etc/eyrie-apiserver/client.key',
            '--command-timeout=120s', 'snapshot', 'save', 'snapshot')
        require(version == source.execute('PRAGMA data_version').fetchone())
    source.close()
    require(before == inventory())
    status = json.loads(run(BIN + 'etcdutl', 'snapshot', 'status', 'snapshot', '-w', 'json'))
    require(status['revision'] > 0 and status['totalKey'] > 1000)
    raw = Path('snapshot').read_bytes()
    require(hashlib.sha256(memoryview(raw)[:-32]).digest() == raw[-32:])
    del raw
    require(inputs() == files)
    for name in ('snapshot', 'claims.db', 'datasets'):
        files[Path(name)] = digest(Path(name))
    manifest = {str(path).lstrip('/'): value for path, value in files.items()}
    Path('manifest.json').write_text(json.dumps(manifest, sort_keys=True))
    with tarfile.open('set.tar', 'w') as archive:
        for path in [*files, Path('manifest.json')]:
            archive.add(path, arcname=str(path).lstrip('/'), recursive=False)
    with tarfile.open('set.tar') as archive:
        require(archive.getnames() == [*manifest, 'manifest.json'])
        for name, value in {**manifest, 'manifest.json': digest(Path('manifest.json'))}.items():
            require(archive.getmember(name).isfile())
            stream = archive.extractfile(name)
            if stream is None:
                raise RuntimeError('missing archive member')
            with stream:
                check = hashlib.sha256()
                while chunk := stream.read(1048576):
                    check.update(chunk)
                require(check.hexdigest() == value)
    run('openssl', 'cms', '-encrypt', '-binary', '-outform', 'DER', '-aes-256-gcm', '-recip', CERT,
        '-keyopt', 'rsa_padding_mode:oaep', '-keyopt', 'rsa_oaep_md:sha256', '-in', 'set.tar', '-out', 'set.cms')
    return status['revision']


def publish(revision):
    sealed = Path('set.cms')
    value = digest(sealed)
    require(DEST.resolve() == DEST and DEST.stat().st_mode == 0o40700 and DEST.stat().st_uid == 0)
    require(run('findmnt', '-nro', 'SOURCE', '-T', DEST) == b'falcon.nest:/nest/backup')
    require(shutil.disk_usage(DEST).free > 10 * 1024**3)
    now = int(time.time())
    final = DEST / f'control-{now}-{revision}-{value}.cms'
    with tempfile.NamedTemporaryFile(dir=DEST, prefix='.sealed-', delete=False) as stream:
        pending = Path(stream.name)
        with sealed.open('rb') as src:
            shutil.copyfileobj(src, stream, 1048576)
        stream.flush()
        os.fsync(stream.fileno())
    require(pending.stat().st_mode == 0o100600 and pending.stat().st_uid == 0 and digest(pending) == value)
    os.link(pending, final)
    pending.unlink()
    require(digest(final) == value)
    print(final.name, final.stat().st_size, flush=True)
    # Only this producer's completed generations, never held cutover archives.
    generations = []
    for path in DEST.iterdir():
        match = re.fullmatch(r'control-([0-9]{10})-[0-9]+-([a-f0-9]{64})\.cms', path.name)
        if match and path.lstat().st_mode == 0o100600 and path.stat().st_nlink == 1 and path.stat().st_uid == 0:
            generations.append((int(match[1]), path, match[2]))
    for stamp, path, checksum in sorted(generations)[:-2]:
        if stamp < now - 7 * 86400 and path.stat().st_mtime < now - 7 * 86400 and digest(path) == checksum:
            path.unlink()


if __name__ == '__main__':
    os.umask(0o077)
    os.environ.update(ETCD_UNSUPPORTED_ARCH='riscv64', GOMAXPROCS='2')
    require(digest(CERT) == '2145f3da3bd989cba91d3c5569242892272e248fc89c350459ef782701ef74b8')
    run('openssl', 'x509', '-in', CERT, '-noout', '-checkend', '86400')
    require(run('findmnt', '-nro', 'FSTYPE', '-T', '/run') == b'tmpfs' and shutil.disk_usage('/run').free > 6 * 1024**3)
    with open('/run/eyrie-recovery.lock', 'a') as lock, tempfile.TemporaryDirectory(dir='/run') as work:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.chdir(work)
        publish(capture())
        os.chdir('/')
