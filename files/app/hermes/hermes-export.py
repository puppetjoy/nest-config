#!/usr/bin/env python3
"""Bind the locked requirements bytes to their inputs without exporting in noop."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile


def inputs(command):
    project = Path(command[command.index('--project') + 1])
    digest = hashlib.sha256()
    digest.update(os.fsencode(repr(command)))
    digest.update(subprocess.check_output([command[0], '--version']))
    for name in ('pyproject.toml', 'uv.lock', 'uv.toml', '.python-version'):
        path = project / name
        if name in ('pyproject.toml', 'uv.lock') or path.exists():
            digest.update(name.encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.digest()


def signature(key, body):
    return b'# nest-export: ' + hashlib.sha256(key + body).hexdigest().encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('output', type=Path)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    output = args.output
    if args.check:
        if not output.is_file() or output.is_symlink():
            return False
        stamp, _, body = output.read_bytes().partition(b'\n')
        return bool(body) and stamp == signature(inputs(args.command), body)

    before = inputs(args.command)
    body = subprocess.check_output(args.command)
    if not body or before != inputs(args.command):
        raise RuntimeError('empty export or inputs changed during export')
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(signature(before, body) + b'\n' + body)
            stream.close()
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    return True


if __name__ == '__main__':
    raise SystemExit(not main())
