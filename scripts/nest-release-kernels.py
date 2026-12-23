#!/usr/bin/env python3
"""Check the reviewed Linux inputs offline; as a CLI also check live release heads."""

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
from urllib.request import urlopen


TRACKS = {'stable': 'common', 'raspberrypi': 'platform/raspberrypi5'}


def check(checkout, source, members):
    def git(*args):
        return subprocess.check_output(['git', '-C', str(checkout), *args], timeout=30, text=True)

    if not git('ls-tree', source, '--', 'data/release/kernels.json'):
        raise ValueError('missing Linux LTS review: data/release/kernels.json')
    review = json.loads(git('show', source + ':data/release/kernels.json'))
    today = datetime.now(timezone.utc).date()
    age = (today - datetime.strptime(review['reviewed'], '%Y-%m-%d').date()).days
    if not 0 <= age < 7 or not review['security'].strip() or not review['configs'].strip():
        raise ValueError('refresh the Linux LTS security and configuration review')
    # Compare the complete inventory of canonical Hiera pin and suffix lines,
    # not just the two expected files: a stale host override wins over common.
    expected = ["data/common.yaml:  CONFIG_LOCALVERSION: ''", 'data/common.yaml:  CONFIG_LOCALVERSION_AUTO: n']
    for track, path in TRACKS.items():
        row = review[track]
        if not re.fullmatch(r'6\.18\.[1-9][0-9]*', row['version']) or not re.fullmatch('[0-9a-f]{40}', row['revision']):
            raise ValueError('expected an immutable Linux LTS patch release')
        expected.extend([f"data/{path}.yaml:nest::kernel_tag: '{track}/v{row['version']}'",
                         f"data/{path}.yaml:nest::kernel_revision: '{row['revision']}'"])
    actual = git('grep', '--no-color', '-E', r'''^[[:space:]]*['"]?(nest::kernel_(tag|revision)|CONFIG_LOCALVERSION(_AUTO)?)['"]?[[:space:]]*:''',
                 source, '--', 'data/*.yaml')
    if sorted(line.removeprefix(source + ':') for line in actual.splitlines()) != sorted(expected):
        raise ValueError('Linux source selection differs from the reviewed inventory')
    for member in members:
        if member['stage'] in ('stage2', 'stage3'):
            track = 'raspberrypi' if member['platform'] == 'raspberrypi5' else 'stable'
            if member['compatibility']['kernel'] != review[track]['version']:
                raise ValueError('release kernel differs from reviewed platform')
    return review


def current(review):
    with urlopen('https://www.kernel.org/releases.json', timeout=30) as response:
        releases = json.load(response)['releases']
    if not any(row['moniker'] == 'longterm' and row['iseol'] is False
               and row['version'] == review['stable']['version'] for row in releases):
        raise ValueError('review the latest supported kernel.org longterm release')

    def ref(repo, name):
        result = subprocess.check_output(['git', 'ls-remote', '--exit-code', repo, name], text=True, timeout=60)
        return result.split()[0]

    fork = 'git@gitlab.joyfullee.me:nest/forks/linux.git'
    for track, branch, upstream in [('stable', 'linux-6.18.y', 'https://github.com/gregkh/linux.git'),
                                    ('raspberrypi', 'rpi-6.18.y', 'https://github.com/raspberrypi/linux.git')]:
        row = review[track]
        tag = 'v' + row['version']
        base = ref(upstream, 'refs/tags/' + tag + '^{}' if track == 'stable' else 'refs/heads/' + branch)
        head = 'refs/heads/' + track + '/' + branch
        if (base != ref(fork, head) or row['revision'] != ref(fork, head + '-nest')
                or row['revision'] != ref(fork, 'refs/tags/' + track + '/' + tag)):
            raise ValueError('refresh and inspect the ' + track + ' fork stack')
        print(track, tag, base, row['revision'])


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    sha = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    current(check(root, sha, []))
