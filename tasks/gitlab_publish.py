#!/usr/bin/python3 -I
"""Publish only the specific Toolbox generation verified against the producer."""
import base64
import configparser
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path('/nest/backup/gitlab')
ROOST = 'bucket-b8f76091-ae70-406e-b989-64cc85d97ad0'
LEGACY = 'gitlab-backups-061777e8-e3fc-4f55-9dc7-e7554f434773'
NAME = re.compile(r'[0-9]{10}_[0-9]{4}_[0-9]{2}_[0-9]{2}_[0-9]+\.[0-9]+\.[0-9]+_gitlab_backup\.tar')


def require(ok):
    if not ok:
        raise ValueError('GitLab publication invariant failed')


def verify(path, digest):
    with path.open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == digest)
    with tarfile.open(path, 'r:') as tar:
        members = {}
        for entry in tar:
            name = entry.name.removeprefix('./')
            require(not name.startswith('/') and '..' not in Path(name).parts and name not in members)
            require(entry.isfile() or entry.isdir())
            members[name] = entry
        require(members['backup_information.yml'].size > 0)
        require(any(k.startswith('repositories/') and m.size for k, m in members.items()))
        for key in ('db/database.sql.gz', 'lfs.tar.gz', 'packages.tar.gz', 'uploads.tar.gz'):
            with gzip.GzipFile(fileobj=tar.extractfile(members[key])) as stream:
                require(sum(len(buf) for buf in iter(lambda: stream.read(4194304), b'')) > 0)


def publish(root, path, digest, rails):
    require(NAME.fullmatch(path.name) and path.is_file() and not path.is_symlink())
    verify(path, digest)
    directory = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        secret = root / 'gitlab-secrets.yaml'
        require(not secret.is_symlink() and secret.is_file() and secret.read_bytes() == rails and rails)
        latest = root / 'latest_gitlab_backup.tar'
        if latest.is_symlink():
            current = os.readlink(latest)
            require(NAME.fullmatch(current) and current[:10] < path.name[:10])
        else:
            require(not latest.exists())
        target = root / path.name
        os.chmod(path, 0o600)
        with path.open('rb') as stream:
            os.fsync(stream.fileno())
        os.link(path, target)
        os.fsync(directory)
        link = path.parent / 'latest'
        link.symlink_to(path.name)
        os.replace(link, latest)
        os.fsync(directory)
        require(latest.samefile(target))
    finally:
        os.close(directory)


def main(request):
    os.umask(0o077)
    require(socket.gethostname() == 'falcon' and os.geteuid() == 0)
    require(ROOT.resolve() == ROOT and subprocess.check_output(['findmnt', '-no', 'SOURCE', '-T', ROOT]).strip() == b'nest/crypt/backup')
    name, digest, bucket = request['name'], request['digest'], request['bucket']
    if not request['preflight']:
        require(NAME.fullmatch(name) and re.fullmatch('[a-f0-9]{64}', digest))
    rails = base64.b64decode(request['rails'], validate=True)
    require(rails and (ROOT / 'gitlab-secrets.yaml').read_bytes() == rails)
    require(bucket in (LEGACY, ROOST))
    tls = bucket == ROOST
    host = '172.22.4.3:19443' if tls else 'objectstore.eyrie'
    config = configparser.RawConfigParser()
    config['default'] = {'access_key': request['access'], 'secret_key': request['secret'],
                         'host_base': host, 'host_bucket': '' if tls else '%(bucket)s.' + host,
                         'bucket_location': 'us-east-1', 'use_https': str(tls)}
    with tempfile.TemporaryDirectory(dir='/run') as runtime, tempfile.TemporaryDirectory(dir=ROOT) as stage:
        cfg = Path(runtime) / 'config'
        if tls:
            ca = Path(runtime) / 'ca.crt'
            ca.write_bytes(base64.b64decode(request['ca'], validate=True))
            config['default']['ca_certs_file'] = str(ca)
        with cfg.open('x') as out:
            config.write(out)
        if request['preflight']:
            subprocess.run(['/usr/sbin/s3cmd', '-c', cfg, 'ls', f's3://{bucket}/'],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print(json.dumps({'readable': True}))
            return
        path = Path(stage) / name
        subprocess.run(['/usr/sbin/s3cmd', '-c', cfg, '--no-preserve', 'get', f's3://{bucket}/{name}', path],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        publish(ROOT, path, digest, rails)
        print(json.dumps({'archive': name, 'bytes': path.stat().st_size, 'verified': True}))


if __name__ == '__main__':
    main(json.load(sys.stdin))
