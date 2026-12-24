#!/usr/bin/env python3
"""Operator-only Config snapshot checks and single native graph submission."""

import argparse
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
from typing import Any

G = runpy.run_path(str(Path(__file__).with_name('nest-release-graph.py')))
B, D, R = G['B'], G['D'], G['R']
require = R['require']
BASE = B['prefix']('nest/config')


class Operator(G['GitLab']):
    def read(self, suffix):
        return B['decode'](self._read(BASE + suffix, 'operator'))

    def submit(self, body):
        # One POST only. Never retry an ambiguous creation.
        result = subprocess.run(['glab', 'api', '--hostname', B['HOST'], '--method', 'POST',
                                 '-H', 'Content-Type: application/json', '--input', '-', BASE + '/pipeline'], input=R['canonical'](body),
                                capture_output=True, check=True, timeout=60)
        return B['decode'](result.stdout)


def protection(api, sha):
    project = api.read('')
    require(project['id'] == 3 and project['path_with_namespace'] == 'nest/config'
            and project['default_branch'] == 'main', 'wrong Config project')
    require(project['ci_pipeline_variables_minimum_override_role'] in ('maintainer', 'owner'),
            'pipeline overrides not restricted to trusted operators')
    ref = 'nest-release/' + sha
    # Deliberately reject a full page rather than miss any overlapping rule.
    rules: list[dict[str, Any]] = api.read('/protected_tags?per_page=100')
    require(type(rules) is list and len(rules) < 100, 'incomplete protection inventory')
    matching: list[dict[str, Any]] = []
    for rule in rules:
        name = rule['name']
        require(type(name) is str and name, 'invalid protection rule')
        if re.fullmatch(re.escape(name).replace(r'\*', '.*'), ref, re.IGNORECASE):
            matching.append(rule)
    require(len(matching) == 1 and matching[0]['name'] == ref, 'need one exact protected tag rule')
    grants = matching[0]['create_access_levels']
    require(type(grants) is list and len(grants) == 1 and grants[0]['access_level'] == 40
            and all(grants[0].get(key) is None for key in ('user_id', 'group_id', 'deploy_key_id')),
            'need only the Maintainer role')
    require(api.read('/repository/branches?search=%5Enest-release%2F' + sha + '%24') == [],
            'branch twin exists')
    return ref


def issuance(api, request, reviewed, mr, release, created):
    G['selection'](request)
    B['positive'](mr)
    require('snapshot' in request and request['expectations']['sources']['nest/config'] == reviewed
            and request['expectations']['release'] == release, 'wrong reviewed release')
    merged = api.read('/merge_requests/' + str(mr))
    require(merged['iid'] == mr and merged['target_project_id'] == 3 and merged['target_branch'] == 'main'
            and merged['state'] == 'merged' and merged['merge_commit_sha'] == reviewed,
            'reviewed commit is not the merged Config change')
    G['anchor'](api, request)
    ref = protection(api, reviewed)
    if created:
        require(D['snapshot_ref'](api, reviewed) == ref, 'snapshot not installed')
    else:
        require(api.read('/repository/tags?search=%5Enest-release%2F' + reviewed + '%24') == [],
                'tag exists; never replace it')
    branch = api.read('/repository/branches/main')
    require(branch['name'] == 'main' and branch['protected'] is True and branch['commit']['id'] == reviewed,
            'not the protected main tip')
    return dict(project=3, ref=ref, sha=reviewed, release=release, mr=mr, anchor=request['snapshot'],
                phase='sealed' if created else 'preflight')


def submit(api, request, sealed):
    G['selection'](request)
    expected = request['expectations']
    sha = expected['sources']['nest/config']
    ref = G['graph_ref'](request)
    require('snapshot' in request and sealed['phase'] == 'sealed' and sealed['project'] == 3 and sealed['sha'] == sha
            and sealed['release'] == expected['release'] and sealed['ref'] == ref
            and sealed['anchor'] == request['snapshot'], 'wrong snapshot receipt')
    G['anchor'](api, request)
    require(protection(api, sha) == D['snapshot_ref'](api, sha) == ref, 'snapshot changed')
    row = api.submit(dict(ref=ref, variables=[dict(key='RELEASE_GRAPH', value='true'),
                                              dict(key='RELEASE_GRAPH_SNAPSHOT', value=expected['release']),
                                              dict(key='RELEASE_GRAPH_FILE', variable_type='file',
                                                   value=R['canonical'](request).decode('ascii'))]))
    B['positive'](row['id'])
    fresh = api.read('/pipelines/' + str(row['id']))
    for observed in (row, fresh):
        require(observed['project_id'] == 3 and observed['id'] == row['id'] and observed['source'] == 'api'
                and observed['tag'] is True and observed['ref'] == ref and observed['sha'] == sha,
                'wrong submitted pipeline')
    require(protection(api, sha) == D['snapshot_ref'](api, sha) == ref, 'snapshot changed during submission')
    return dict(project=3, pipeline=row['id'], ref=ref, sha=sha, release=expected['release'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('preflight', 'seal', 'submit'))
    parser.add_argument('graph')
    parser.add_argument('--reviewed-sha')
    parser.add_argument('--mr', type=int)
    parser.add_argument('--release', required=True)
    parser.add_argument('--receipt')
    args = parser.parse_args()
    try:
        require(not os.environ.get('CI') and not os.environ.get('CI_JOB_TOKEN'), 'operator only')
        request = R['load'](args.graph)
        api = Operator()
        if args.action == 'submit':
            require(args.receipt and args.release == request['expectations']['release'], 'missing receipt or release')
            result = submit(api, request, R['load'](args.receipt))
        else:
            result = issuance(api, request, args.reviewed_sha, args.mr, args.release, args.action == 'seal')
            if args.action == 'seal':
                require(args.receipt and R['load'](args.receipt) == dict(result, phase='preflight'),
                        'missing matching preflight')
        sys.stdout.buffer.write(R['canonical'](result))
        return 0
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError, RecursionError):
        print('Snapshot refused or unverified. Inspect GitLab before any retry.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
