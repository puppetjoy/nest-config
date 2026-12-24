"""Run on Owl with a supplied absolute star-gpu path. Synthetic fixtures only."""
import json
import os
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import time

client = Path(sys.argv[1]).resolve(strict=True)
backend, arch, wrong = {'hip': ('hip', 'gfx1151', 'sm_89'), 'cuda': ('cuda', 'sm_89', 'gfx1151')}[sys.argv[2]]
args = [str(client), 'run'] + (['--backend', backend] if backend == 'cuda' else [])
pairs = [[i % 41, (i % 113)*0.25] for i in range(65536)]
fixture = json.dumps(pairs, separators=(',', ':'))


def invoke(*cmd, data='', success=True):
    p = sp.run(cmd, input=data, capture_output=True, text=True, timeout=75)
    if (p.returncode == 0) != success:
        raise RuntimeError((cmd, p.returncode, p.stdout[:100], p.stderr[:1000]))
    return p


with TemporaryDirectory(dir=Path.cwd()) as home:
    os.environ['HOME'] = home
    root = Path(home)/'.local/share/star-pattern-lab'
    root.parent.mkdir(parents=True)
    gpu = root/'gpu'
    job = invoke(*args, data=fixture).stdout.strip()
    assert invoke(client, 'status', job).stdout.strip() == 'completed'
    result = json.loads(invoke(client, 'get', job).stdout)
    assert result.pop('squared_residuals') == [(x-y)**2 for x,y in pairs]
    assert result['arch'] == arch and result['backend'] == backend
    print(job, result, 'samples', len(pairs), flush=True)
    artifact = gpu/(job+'.json')
    assert [p.stat().st_mode & 0o777 for p in (root, gpu, artifact)] == [0o700, 0o700, 0o600]
    control = root/'keep'
    control.touch()
    for p in (control, artifact):
        os.utime(p, (0, 0))
    invoke(client, 'prune')
    assert control.exists() and not artifact.exists()
    neg = invoke(*args, '--expect-arch', wrong, data='[[2,1]]', success=False)
    print(neg.stderr.strip())
    assert 'device mismatch' in neg.stderr
    invoke(client, 'get', neg.stdout.strip(), success=False)
    invoke(client, 'remove', neg.stdout.strip())
    with sp.Popen([*args, '--delay', '10'], stdin=sp.PIPE, stdout=sp.PIPE, text=True) as p:
        assert p.stdin is not None and p.stdout is not None
        p.stdin.write('[[1,2]]')
        p.stdin.close()
        job = p.stdout.readline().strip()
        time.sleep(1)
        status = invoke(client, 'status', job).stdout
        print(job, status)
        assert 'ActiveState=active' in status and 'MemoryMax=536870912' in status
        assert 'already active' in invoke(*args, data='[[2,1]]', success=False).stderr
        invoke(client, 'cancel', job)
        assert p.wait(timeout=15) != 0
    assert 'failed or cancelled' in invoke(client, 'status', job).stdout
    invoke(client, 'get', job, success=False)
    invoke(client, 'remove', job)
    assert all(p.suffix == '.lock' for p in gpu.iterdir())
    prefix = ['ssh', '-oBatchMode=yes', '-oStrictHostKeyChecking=yes', 'joy@falcon.nest'] if backend == 'cuda' else []
    state = invoke(*prefix, 'systemctl', '--user', 'is-active', 'star-lab-'+job+'.service', success=False)
    assert state.stdout.strip() in ('inactive', 'unknown')
    print(backend, 'permissions, retention, negative identity, contention, cancellation, removal, unit cleanup OK')
