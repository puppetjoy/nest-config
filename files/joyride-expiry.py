"""Expire completed Joyride generations. Run only on Falcon under the publisher lock."""
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import time
import zlib

WEEK = 7 * 86400
LIMIT = 64 << 20


def require(condition):
    if not condition:
        raise ValueError('unsafe retention inventory')


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    return info.st_size


def read(path):
    require(regular(path) <= LIMIT)
    return path.read_bytes()


def metadata(path):
    return json.loads(read(path), object_pairs_hook=unique)


def references(record, paths):
    # Read only reference indexes, never reconstruct tar payloads. Both a
    # prepared sidecar and the original can exist for the same receipt.
    for path in paths:
        if path.name.endswith('.tar'):
            require(regular(path) == record['bytes'])
        elif path.name.endswith('.tar.cold'):
            parts = metadata(path)
            require(isinstance(parts, list) and len(parts) == 3)
            require(parts[1]['sha256'] == record['files_sha256'] and
                    sum(part['size'] for part in parts) == record['bytes'])
            yield from parts
        else:
            data = read(path)
            if path.name.endswith('.cold'):
                decoder = zlib.decompressobj()
                data = decoder.decompress(data, LIMIT + 1)
                require(decoder.eof and not decoder.unused_data and len(data) <= LIMIT)
            require(len(data) == record['bytes'] and hashlib.sha256(data).hexdigest() == record['sha256'])
            index = json.loads(data, object_pairs_hook=unique)
            require(index['schema'] == 2 and index['environment'] == record['environment'])
            yield index['database']
            for entry in index['entries'].values():
                if entry['type'] == 'file':
                    yield entry
                else:
                    require(entry['type'] in ('directory', 'symlink') and 'sha256' not in entry)


def inventory(root, environment, now):
    holds = metadata(root / 'holds.json')
    require(isinstance(holds, list) and len(set(holds)) == len(holds))
    files = {p.name: p for p in root.iterdir()}
    require(not any(n.endswith('.expiring') for n in files))
    receipts = sorted((n for n in files if n.endswith('.complete.json')), reverse=True)
    require(len(receipts) >= 2)
    indexes = {n for n in files if n.endswith(('.manifest.json', '.cold'))}
    keep, retire, sizes, expired, known = set(), set(), {}, [], set()
    for position, name in enumerate(receipts):
        stem = name.removesuffix('.complete.json')
        require(re.fullmatch(r'[0-9]{8}T[0-9]{6}Z-[a-f0-9]{32}', stem))
        captured = dt.datetime.strptime(stem[:16], '%Y%m%dT%H%M%SZ').replace(tzinfo=dt.timezone.utc).timestamp()
        require(captured <= now + 300)
        record = metadata(files[name])
        require(record['environment'] == environment and record['complete'] is True and
                type(record['schema']) is int and type(record['bytes']) is int and record['bytes'] > 0 and
                re.fullmatch('[a-f0-9]{64}', record['sha256']))
        archive = stem + {1: '.tar', 2: '.manifest.json'}[record['schema']]
        require(record['archive'] == archive)
        known.add(archive)
        paths = [files[n] for n in (archive, archive + '.cold') if n in files]
        require(paths)
        indexes.difference_update(p.name for p in paths)
        drop = position >= 2 and captured < now - WEEK and archive not in holds
        if drop:
            expired.append((files[name], paths))
        for ref in references(record, paths):
            digest, size = ref['sha256'], ref['size']
            require(re.fullmatch('[a-f0-9]{64}', digest) and type(size) is int and size >= 0)
            require(sizes.setdefault(digest, size) == size)
            (retire if drop else keep).add(digest)
    # Unmatched indexes could pin objects. Unmatched standalone tars,
    # diagnostics, quarantine and unrelated objects are never candidates.
    require(not indexes and set(holds) <= known)
    objects = root / 'objects-v2'
    require(stat.S_ISDIR(objects.lstat().st_mode))
    for digest, size in sizes.items():
        require(regular(objects / digest) == size)
    return expired, sorted(objects / digest for digest in retire - keep)


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def expire(root, environment, apply=False):
    info = root.lstat()
    require(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700 and info.st_uid == os.geteuid())
    lock = root / '.backup.lock'
    regular(lock)
    with lock.open('r+b') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        now = time.time()
        expired, objects = inventory(root, environment, now)
        print(environment, 'apply' if apply else 'plan', 'generations', len(expired), 'objects', len(objects), flush=True)
        if apply and expired:
            # Withdraw completion first. A crash leaves an explicit stop
            # marker for reconciliation, never a dangling complete receipt.
            pending = []
            for receipt, paths in expired:
                pending.append(receipt.rename(receipt.with_suffix('.expiring')))
            sync(root)
            for _, paths in expired:
                for path in paths:
                    path.unlink()
            for path in objects:
                path.unlink()
            sync(root / 'objects-v2')
            sync(root)
            for path in pending:
                path.unlink()
            sync(root)
            require(inventory(root, environment, now) == ([], []))
        return len(expired), len(objects)


if __name__ == '__main__':
    require(sys.argv[1:] in ([], ['--apply']))
    failed = False
    for folder, env in [('joyride', 'production'), ('joyride-test', 'test')]:
        try:
            expire(Path('/nest/backup') / folder, env, bool(sys.argv[1:]))
        except Exception as error:
            failed = True
            print(env, type(error).__name__, flush=True)
    sys.exit(int(failed))
