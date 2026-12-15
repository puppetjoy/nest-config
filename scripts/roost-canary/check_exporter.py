"""Unprivileged real NBD export, no device or host mount."""
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import uuid
from exporter import block, now
from publish_guard import Permit

if not __debug__ or not os.geteuid():
    raise RuntimeError('requires assertions and unprivileged user')


def attempt(root, path, p, initial):
    path.mkdir()
    return block(root, path, p, os.urandom(32), initial, now() + 30)


with tempfile.TemporaryDirectory(dir='build') as directory:
    base = Path(directory)
    root = base / 'volume'
    root.mkdir()
    claim = str(uuid.uuid4())
    image = root / 'volume.raw'
    for worker in ('eagle', 'kite'):
        p = Permit(worker, 'block-' + worker, str(uuid.uuid4()), claim, 'block', '42', 'test')
        scratch = base / worker
        with attempt(root, scratch, p, worker == 'eagle') as proc:
            uri = 'nbd+unix:///?socket=' + str((scratch / 'roost.sock').absolute())
            assert json.loads(sp.check_output(['qemu-img', 'info', '-f', 'raw', '--output=json', uri], timeout=8))['virtual-size'] == 32 << 20
            try:
                with attempt(root, base / (worker + '-race'), p, False):
                    raise AssertionError('second writer')
            except BlockingIOError:
                pass
        assert proc.poll() is not None
        assert sp.call(['flock', '-n', image, 'true']) == 0
        mark, = scratch.glob('.roost-export-*')
        info = sp.check_output(['debugfs', '-R', 'stat /' + mark.name, image], text=True)
        assert '0444' in info, info
    first, = (base / 'eagle').glob('.roost-export-*')
    p = Permit('kite', 'block-kite', str(uuid.uuid4()), claim, 'block', '42', 'test')
    assert sp.check_output(['debugfs', '-R', 'cat /' + first.name, image]) == first.read_bytes()
    try:
        with attempt(root, base / 'reinit', p, True):
            raise AssertionError('overwrote image')
    except PermissionError:
        pass
    print('NBD connect, exclusive lock, detach, reattach, retained markers and reinit refusal passed')
