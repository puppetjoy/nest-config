#!/usr/bin/env python3
"""Stage an immutable kubelet serving identity. Never select or restart it."""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys


BASE = Path('/etc/kubernetes/serving')
POLICY = Path('/usr/local/lib/eyrie-egress/eyrie-egress.json')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def openssl(*args, data=None):
    return subprocess.check_output(['openssl', *args], input=data, text=True)


def protected(path, mode):
    info = path.lstat()
    require(info.st_uid == 0 and info.st_mode == mode, 'unsafe identity path')


def verify(ip, host, pin, ca, leaf):
    for pem in (ca, leaf):
        require(openssl('x509', data=pem) == pem, 'expected one canonical certificate')
    require(hashlib.sha256(ca.encode()).hexdigest() == pin, 'unexpected serving CA')
    require(openssl('x509', '-pubkey', '-noout', data=leaf) ==
            openssl('pkey', '-in', 'tls.key', '-pubout'), 'wrong key')
    expected = {'subjectAltName': f'DNS:{host}, IP Address:{ip}',
                'extendedKeyUsage': 'TLS Web Server Authentication',
                'keyUsage': 'Digital Signature', 'basicConstraints': 'CA:FALSE'}
    for name, value in expected.items():
        lines = openssl('x509', '-noout', '-ext', name, data=leaf).splitlines()
        require(len(lines) == 2 and lines[1].strip() == value, 'unexpected ' + name)
    for pem in (ca, leaf):
        openssl('x509', '-noout', '-checkend', '2592000', data=pem)
    openssl('verify', '-trusted', '/dev/stdin', '-x509_strict', '-purpose', 'sslserver',
            '-verify_ip', ip, '-verify_hostname', host, 'candidate.crt', data=ca)


def main(action, generation, *args):
    os.umask(0o077)
    require(os.getuid() == 0 and re.fullmatch('[0-9a-f]{32}', generation), 'invalid generation')
    host = socket.gethostname().split('.')[0]
    ip = json.loads(POLICY.read_text())['nodes'][host]
    interfaces = json.loads(subprocess.check_output(['ip', '-j', '-4', 'addr']))
    require(ip in [a['local'] for i in interfaces for a in i['addr_info']], 'wrong host address')
    directory = BASE / generation
    if action == 'prepare':
        BASE.mkdir(mode=0o700, exist_ok=True)
    protected(BASE, stat.S_IFDIR | 0o700)
    if action == 'prepare':
        directory.mkdir(mode=0o700)
    protected(directory, stat.S_IFDIR | 0o700)
    os.chdir(directory)
    if action == 'prepare':
        openssl('genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-256', '-out', 'tls.key')
    protected(Path('tls.key'), stat.S_IFREG | 0o600)
    if action in ('prepare', 'public'):
        print(openssl('pkey', '-in', 'tls.key', '-pubout'), end='')
        return
    require(action == 'stage', 'unknown action')
    pin, ca, leaf = args
    with open('candidate.crt', 'x') as stream:
        stream.write(leaf)
    try:
        verify(ip, host, pin, ca, leaf)
        os.link('candidate.crt', 'tls.crt')
        print(hashlib.sha256(leaf.encode()).hexdigest())
    finally:
        Path('candidate.crt').unlink()


if __name__ == '__main__':
    main(*sys.argv[1:])
