#!/usr/bin/python3 -I
"""Bolt entry point for the sole test allocation lane. No mounts or formats."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys

ALLOCATOR = Path('/usr/local/sbin/eyrie-allocate')
DIGEST = 'c839e5b0d283ad89a9f4b5410314d437dab00dd5bc92c7f1554ad83313f41cdb'
SIZE = 64 << 20
LIMIT = 8 << 30


def require(value):
    if not value:
        raise SystemExit('canary allocation guard')


def main(op, kind, uid, *guid):
    require(os.geteuid() == 0 and socket.gethostname().split('.')[0] == 'kestrel')
    require(kind in ('files', 'block') and re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', uid))
    require((op == 'create' and not guid) or
            (op == 'verify' and len(guid) == 1 and re.fullmatch('[1-9][0-9]{0,19}', guid[0])))
    require(ALLOCATOR.lstat().st_uid == 0 and ALLOCATOR.lstat().st_mode == 0o100700)
    require(hashlib.sha256(ALLOCATOR.read_bytes()).hexdigest() == DIGEST)
    with open('/run/roost-canary-allocate.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        rows = subprocess.check_output(['zfs', 'list', '-Hpr', '-o', 'name,quota,mounted', 'roost/eyrie/test'], text=True)
        quotas = {}
        for line in rows.splitlines():
            name, quota, mounted = line.split('\t')
            require(mounted == 'no')
            quotas[name] = int(quota)
        dataset = f'roost/eyrie/test/{kind}/pvc-{uid}'
        require(sum(quotas.values()) + (0 if dataset in quotas else SIZE) <= LIMIT)
        result = json.loads(subprocess.check_output([ALLOCATOR, op, 'test', kind, uid, str(SIZE), *guid]))
        require(result['quota'] == SIZE and result['dataset'] == dataset)
        print(json.dumps(result))


if __name__ == '__main__':
    main(*sys.argv[1:])
