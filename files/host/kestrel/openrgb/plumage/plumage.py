#!/usr/bin/python3 -I
"""Select installed Kestrel lighting or render a trusted draft as the caller."""
import argparse
import fcntl
import math
import os
from pathlib import Path
import runpy
import socket
import stat
import tempfile
import time

HOME = Path(__file__).resolve().parent
geometry = runpy.run_path(str(HOME / 'geometry.py'))
LEDS, FPS = geometry['LEDS'], geometry['FPS']
THEMES = {p.stem: p for p in (HOME / 'themes').glob('*.py')}
STATE = Path('/var/lib/plumage/current')
DEFAULT = 'christmas-eve'
BOOT = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
SIZE = 3 * len(LEDS)
LIMIT = 300


def pixels(frame, t):
    result = bytearray()
    for _, (r, g, b) in zip(LEDS, frame(t, LEDS), strict=True):
        result.extend(map(round, (r, g, b)))
    return bytes(result)


def expand(colors):
    data = bytearray(8 * 255 * 3)
    for i, (offset, _, _) in enumerate(LEDS):
        data[offset:offset + 3] = colors[3*i:3*i + 3]
    return bytes(data)


def revision():
    try:
        info = STATE.lstat()
        return info.st_ino, info.st_ctime_ns
    except FileNotFoundError:
        return None


def selection():
    # Only the name can select code, and only from the root-owned directory.
    name = DEFAULT
    try:
        with open(STATE, 'rb', opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW | os.O_NONBLOCK)) as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError('not a regular file')
            saved, boot, start = stream.readline(200).decode().split()
            if saved in THEMES:
                name = saved
            start = float(start)
            if boot == BOOT and 0 <= time.monotonic() - start < LIMIT:
                clip = stream.read(LIMIT * FPS * SIZE + 1)
                if len(clip) % (FPS * SIZE) == 0 and time.monotonic() - start < len(clip) / (FPS * SIZE):
                    return name, start, clip
    except (OSError, ValueError):
        pass
    return name, 0, b''


def publish(name=None, clip=b''):
    # Commit one snapshot. Expiry never writes, so it cannot undo a later use.
    with (STATE.parent / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        name = name or selection()[0]
        with tempfile.NamedTemporaryFile(dir=STATE.parent, delete=False) as tmp:
            try:
                tmp.write(f'{name} {BOOT} {time.monotonic()}\n'.encode())
                tmp.write(clip)
                tmp.flush()
                os.fchmod(tmp.fileno(), 0o644)
                os.fsync(tmp.fileno())
                os.replace(tmp.name, STATE)
            finally:
                Path(tmp.name).unlink(missing_ok=True)


def render():
    sdk = runpy.run_path('/usr/local/bin/airgoo')
    with socket.create_connection(('127.0.0.1', 6742), timeout=3) as sock:
        sdk['check'](sock)
        raw = sdk['request'](sock, 1)[-4 * sdk['COUNT']:]
        current = b''.join(raw[k//3*4:k//3*4+3] for k, _, _ in LEDS)
        seen = revision()
        name, start, clip = selection()
        frame = runpy.run_path(str(THEMES[name]))['frame']
        initial = current
        active = name
        epoch = changed = time.monotonic()
        print('Selected', name)
        while True:
            version = revision()
            if version != seen:
                name, start, clip = selection()
                seen = version
            now = time.monotonic()
            index = int((now - start) * FPS) * SIZE
            preview = 0 <= index < len(clip)
            target = ('preview', seen) if preview else name
            if target != active:
                if not preview:
                    frame = runpy.run_path(str(THEMES[name]))['frame']
                initial, changed, active = current, now, target
                print('Rendering', 'preview' if preview else name)
            elapsed = now - changed
            current = clip[index:index + SIZE] if preview else pixels(frame, elapsed)
            if elapsed < 2:
                weight = (1 - math.cos(math.pi * elapsed / 2)) / 2
                current = bytes(round(a * (1 - weight) + b * weight) for a, b in zip(initial, current))
            sdk['send'](sock, expand(current))
            deadline = epoch + (int((now - epoch) * FPS) + 1) / FPS
            time.sleep(max(0, deadline - time.monotonic()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list')
    commands.add_parser('use').add_argument('name', choices=sorted(THEMES))
    preview = commands.add_parser('preview')
    preview.add_argument('draft', type=Path)
    preview.add_argument('--seconds', type=int, default=60)
    args = parser.parse_args()
    if args.command == 'list':
        name, start, clip = selection()
        for installed in sorted(THEMES):
            print('*' if installed == name else ' ', installed)
        remaining = start + len(clip) / (SIZE * FPS) - time.monotonic()
        if remaining > 0:
            print(f'Preview: {math.ceil(remaining)}s remaining')
    elif args.command == 'use':
        publish(args.name)
    else:
        if not 1 <= args.seconds <= LIMIT or not args.draft.is_file():
            parser.error(f'provide a draft file and 1..{LIMIT} seconds')
        frame = runpy.run_path(str(args.draft))['frame']
        publish(clip=b''.join(pixels(frame, i / FPS) for i in range(args.seconds * FPS)))


if __name__ == '__main__':
    main()
