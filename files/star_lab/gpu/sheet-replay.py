"""Synthetic hardware replay on Owl, using an isolated job store."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess as sp
import tempfile
import time

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument('backend', choices=('hip', 'cuda'))
parser.add_argument('--copies', type=int, choices=range(1, 801), metavar='1..800', default=128)
opts = parser.parse_args()
client = here / 'star-gpu'
api = runpy.run_path(str(client))
base = json.loads((here / 'patch.json').read_text())
vertices, elements = [], []
for i in range(opts.copies):
    offset = len(vertices)
    stretch = .61 + (i*37 % 100)*.008 if i else 1.
    vertices.extend([[x*stretch, y, z] for x, y, z in base['vertices']])
    for ids, uv, probe, overlap in base['elements']:
        elements.append([[j+offset for j in ids], uv, probe, overlap])
fixture = json.dumps(dict(synthetic=True, vertices=vertices, elements=elements), separators=(',', ':'))
args = ['run', '--backend', opts.backend, '--solver']


def invoke(*cmd, data='', success=True):
    result = sp.run([client, *cmd], text=True, input=data, capture_output=True, timeout=75)
    if (result.returncode == 0) != success:
        raise RuntimeError((cmd, result.stdout[:100], result.stderr[:1000]))
    return result


def remove(job):
    invoke('remove', job)
    assert 'unknown job' in invoke('status', job, success=False).stderr


with tempfile.TemporaryDirectory(dir=Path.cwd()) as home:
    os.environ['HOME'] = home
    (Path(home)/'.local/share').mkdir(parents=True)
    for rev in ('sheet1', 'sheet2'):
        start = time.monotonic()
        job = invoke(*args, rev, data=fixture).stdout.strip()
        receipt = json.loads(invoke('get', job).stdout)
        receipt['through_get_s'] = time.monotonic()-start
        values = receipt.pop('values')
        assert len(values) == 3*len(vertices)+(3 if rev == 'sheet1' else 4)*len(elements)
        assert receipt['arch'] == {'hip': 'gfx1151', 'cuda': 'sm_89'}[opts.backend]
        assert 0 < receipt['tree_peak_bytes'] <= 512 << 20
        assert receipt['buffer_bytes'] <= 1 << 20
        assert invoke('status', job).stdout.strip() == 'completed'
        remove(job)
        print(json.dumps(dict(job=job, removed=True, **receipt)), flush=True)
    for bad in ('{}', fixture.replace('true', 'false'), fixture.replace('true', 'NaN'),
                fixture.replace('"synthetic":', '"synthetic":true,"synthetic":'),
                fixture.replace('[0,1,2]', '[0,1,-1]'), fixture.replace('[0,1,2]', '[0,1,1]'),
                ' '*1048577):
        assert not invoke(*args, 'sheet2', data=bad, success=False).stdout
    assert not invoke(*args, '../sheet', data=fixture, success=False).stdout
    wrong = 'gfx1151' if opts.backend == 'cuda' else 'sm_89'
    neg = invoke(*args, 'sheet2', '--expect-arch', wrong, data=fixture, success=False)
    assert 'device mismatch' in neg.stderr
    failed = neg.stdout.strip()
    invoke('get', failed, success=False)
    remove(failed)
    with sp.Popen([client, *args, 'sheet2', '--delay', '10'], stdin=sp.PIPE, stdout=sp.PIPE, text=True) as proc:
        assert proc.stdin and proc.stdout
        proc.stdin.write(fixture)
        proc.stdin.close()
        job = proc.stdout.readline().strip()
        time.sleep(2)
        status = invoke('status', job).stdout
        assert 'ActiveState=active' in status and 'MemoryMax=536870912' in status
        assert 'already active' in invoke(*args, 'sheet1', data=fixture, success=False).stderr
        invoke('cancel', job)
        assert proc.wait(timeout=15) != 0
    invoke('get', job, success=False)
    remove(job)
    cmd = api['remote']('inactive '+job) if opts.backend == 'cuda' else api['control']('inactive', job)
    state = sp.run(cmd, text=True, capture_output=True, timeout=15).stdout.strip()
    assert state in ('inactive', 'unknown')
    assert all(p.suffix == '.lock' for p in (Path(home)/'.local/share/star-pattern-lab/gpu').iterdir())
    print(json.dumps(dict(identity_rejected=failed, cancelled=job, unit=state, invalid_inputs='rejected', store='clean')))
