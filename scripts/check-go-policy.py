#!/usr/bin/env python3
"""Blocking Stage1 recipe and compiler checks. No public network required."""
import hashlib
import http.server
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
GO = ROOT / 'files/build/nest-go'


def unsafe(line):
    # Fail closed on new toolchain references; review rather than interpret shell.
    line = line.replace(r'\n', ' ').replace('GOTOOLCHAIN=${GOTOOLCHAIN-local}', '')
    line = re.sub(r'''GOTOOLCHAIN(?:=|: *)['"]?local(?=$|[\s'",;])''', '', line)
    return re.search(r'GOTOOLCHAIN|GOROOT|golang.org/toolchain|\bgo1\.\d+\.\d+', line)


class Policy(unittest.TestCase):
    def test_recipes(self):
        for bad in ('GOTOOLCHAIN=auto', 'GOTOOLCHAIN: "path"', 'unset GOTOOLCHAIN',
                    'GOTOOLCHAIN=local+auto', 'GOROOT=/cache', '/cache/go1.27.4/bin/go'):
            self.assertTrue(unsafe(bad), bad)
        for name in ('files/containers/containers.conf', 'manifests/lib/build.pp',
                     'manifests/base/portage.pp', 'Containerfile'):
            self.assertIn('GOTOOLCHAIN=local', (ROOT / name).read_text())
        self.assertIn('/opt/eyrie-control/nest-go', (ROOT / 'files/eyrie-control/build.sh').read_text())
        self.assertIn('/opt/eyrie-s3/nest-go', (ROOT / 'files/eyrie-s3/build.sh').read_text())
        # The source-only Portage backport names the Go release tarball
        # and checks the active selector. Require review of every byte.
        compiler = ROOT / 'files/eyrie-s3/compiler.sh'
        self.assertEqual(hashlib.sha256(compiler.read_bytes()).hexdigest(),
                         'd627d99ad9ec051efd3b6a3e45434e4ebb9510c37d31b853beab42219bcc616d')
        for name in ('stage0', 'stage1', 'stage2', 'stage3', 'tool'):
            self.assertIn('--env=GOTOOLCHAIN=local', (ROOT / f'plans/build/{name}.pp').read_text())
        for name in ('Containerfile', '.gitlab-ci.yml', '.gitlab', 'bin', 'data', 'plans',
                     'manifests', 'templates', 'files', 'scripts', 'tasks'):
            base = ROOT / name
            for path in base.rglob('*') if base.is_dir() else [base]:
                if not path.is_file() or path.is_symlink() or path in (GO, compiler, Path(__file__).resolve()):
                    continue
                if path.suffix in ('.md', '.pyc'):
                    continue
                for n, line in enumerate(path.read_bytes().splitlines(), 1):
                    if not any(word in line for word in (b'GOTOOLCHAIN', b'GOROOT', b'golang.org/toolchain', b'go1.')):
                        continue
                    text = line.decode(errors='replace')
                    if path == ROOT / 'plans/build/tool.pp' and '$change =~ /GOTOOLCHAIN|GOROOT/' in text:
                        continue
                    self.assertFalse(unsafe(text), f'{path}:{n}: unexpected Go selector')

    def test_stage1(self):
        self.assertEqual(os.environ.get('GOTOOLCHAIN'), 'local')
        requests = []

        class Proxy(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_error(404)

        with tempfile.TemporaryDirectory() as tmp, http.server.HTTPServer(('127.0.0.1', 0), Proxy) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            work = Path(tmp)
            env = dict(os.environ, HOME=tmp, GOWORK='off', GOCACHE=tmp + '/build',
                       GOMODCACHE=tmp + '/modules', GOPROXY=f'http://127.0.0.1:{server.server_port}')

            def run(*args, error=None, **changes):
                result = subprocess.run([GO, *args], cwd=tmp, env={**env, **changes}, text=True,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
                if error:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(error, result.stdout)
                else:
                    self.assertEqual(result.returncode, 0, result.stdout)
                return result.stdout

            system, arch, version = run('env', 'GOHOSTOS', 'GOHOSTARCH', 'GOVERSION').splitlines()
            mod = work / 'go.mod'
            mod.write_text('module example.org/probe\n\ngo 1.22\n')
            (work / 'main.go').write_text('package main\nfunc main() {}\n')
            trace = run('build', '-x', '-o', 'probe', '.')
            for tool in ('compile', 'link'):
                self.assertIn(f'/usr/lib/go/pkg/tool/{system}_{arch}/{tool} ', trace)
            metadata = run('version', '-m', 'probe')
            print(metadata.splitlines()[0], flush=True)
            self.assertIn(version, metadata.splitlines()[0])
            # Show that normal module resolution still reaches the configured proxy.
            run('mod', 'download', 'example.org/source@v1.0.0', error='404')
            self.assertTrue(any('/example.org/source/' in p for p in requests))
            requests.clear()
            cache = work / f'modules/golang.org/toolchain@v0.0.1-go1.99.0.{system}-{arch}/bin'
            cache.mkdir(parents=True)
            trap = cache / 'go'
            trap.write_text('#!/bin/sh\ntouch "$HOME/substituted"\nexit 42\n')
            trap.chmod(0o755)
            run('version', PATH=f"{cache}:{env['PATH']}", error='unexpected Go executable')
            run('version', GOROOT=str(cache.parent), error='unexpected GOROOT')
            run('build', GOFLAGS='-toolexec=' + str(trap), error='compiler overrides')
            mod.write_text('module example.org/probe\n\ngo 1.99.0\n')
            run('build', GOTOOLCHAIN='auto', error='expected GOTOOLCHAIN=local')
            run('build', error='requires go >= 1.99.0')
            self.assertFalse((work / 'substituted').exists())
            self.assertEqual(requests, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
