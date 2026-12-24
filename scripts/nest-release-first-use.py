#!/usr/bin/env python3
"""Check a first-use rollback inventory offline. No registry, pointer or host operations."""

import argparse
from pathlib import Path
import runpy
import sys

P = runpy.run_path(str(Path(__file__).with_name('nest-release-promote.py')))
R = P['R']
require, fields, match = R['require'], R['fields'], R['match']


def production(member, role):
    # Only the ordinary OS outputs of plans/build/stage{0,1,2}.pp.
    stage = member['stage']
    require(stage in ('stage0', 'stage1', 'stage2'), 'unsupported first-use producer')
    repo = 'registry.gitlab.joyfullee.me/' + member['project']
    if stage != 'stage0':
        repo += '/' + member['variant']
    if role == 'debug':
        repo += '/debug'
    tag = member['platform'] if stage == 'stage2' else member['cpu']
    require(not tag.startswith(('candidate-', 'rollback-')), 'reserved production tag')
    return repo + ':' + tag


def aliases(rows: list[dict], outputs):
    expected = {(out['member']['id'], role): (production(out['member'], role), image)
                for out in outputs for role, image in out['artifacts'].items() if role != 'root'}
    require(type(rows) is list and rows and len(rows) == len(expected), 'incomplete image inventory')
    used = set()
    for row in rows:
        fields(row, 'member artifact alias new old retained retention_evidence', 'image')
        match(row['member'], R['TOKEN'], 'member')
        match(row['artifact'], 'normal|debug|image', 'artifact')
        key = row['member'], row['artifact']
        require(key in expected, 'duplicate or unknown member role')
        alias, image = expected.pop(key)
        repo = alias.rsplit(':', 1)[0]
        require(row['alias'] == alias and row['new'] == image, 'wrong production alias or candidate')
        match(row['old'], R['IMAGE'], 'reverse image')
        require(image.split('@')[0] == row['old'].split('@')[0] == repo, 'image repository mismatch')
        retained = row['retained']
        match(retained, P['TAG'], 'retained tag')
        require(retained.startswith(repo + ':rollback-') and not retained.endswith(':rollback-'),
                'expected independent rollback tag in same repository')
        require(alias not in used and retained not in used, 'repeated tag')
        used.update((alias, retained))
        match(row['retention_evidence'], R['DIGEST'], 'retention evidence')


def legacy(snapshot, rows: list[dict], outputs):
    roots = {out['member']['host']: out for out in outputs if out['member']['stage'] == 'stage3'}
    require(type(rows) is list and rows and len(rows) == len(roots), 'incomplete host inventory')
    fields(snapshot, 'dataset_guid name snapshot_guid hold evidence', 'legacy snapshot')
    match(snapshot['name'], r'data/crypt/export/hosts@[A-Za-z0-9][A-Za-z0-9_.:-]*', 'snapshot')
    match(snapshot['hold'], r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,254}', 'snapshot hold')
    match(snapshot['evidence'], R['DIGEST'], 'snapshot evidence')
    identities = {out['artifacts']['root']['dataset_guid'] for out in roots.values()}
    for field in ('dataset_guid', 'snapshot_guid'):
        guid = snapshot[field]
        match(guid, r'[1-9][0-9]{0,19}', field)
        require(int(guid) < 2**64 and guid not in identities, 'invalid or reused legacy identity')
        identities.add(guid)
    receipts = set()
    for row in rows:
        fields(row, 'member host legacy_path boot_target boot_evidence', 'legacy host')
        host = row['host']
        match(host, r'[a-z0-9][a-z0-9-]{0,62}', 'host')
        require(host in roots and roots.pop(host)['member']['id'] == row['member'],
                'duplicate or mismatched host selection')
        require(row['legacy_path'] == '/nest/hosts/' + host, 'wrong legacy directory')
        R['text'](row['boot_target'], 'rollback boot target')
        require(row['boot_target'].strip(), 'empty boot target')
        match(row['boot_evidence'], R['DIGEST'], 'boot evidence')
        require(row['boot_evidence'] not in receipts, 'reused host boot evidence')
        receipts.add(row['boot_evidence'])


def check(manifest, plan, expectations_digest, pointer):
    P['checked'](manifest)
    require(R['digest'](manifest['expectations']) == expectations_digest, 'changed selection')
    fields(plan, 'schema kind manifest_digest absent_pointer aliases snapshot hosts', 'first-use plan')
    require(type(plan['schema']) is int and plan['schema'] == 1 and plan['kind'] == 'nest_release_first_use',
            'unsupported first-use plan')
    require(plan['manifest_digest'] == R['digest'](manifest), 'changed candidate')
    path = R['absolute_path'](pointer, 'pointer')
    require(path.name and not pointer.startswith('//') and plan['absent_pointer'] == pointer,
            'wrong absent pointer selection')
    outputs = manifest['candidate']['outputs']
    aliases(plan['aliases'], outputs)
    legacy(plan['snapshot'], plan['hosts'], outputs)
    return R['digest'](plan)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--plan', required=True)
    parser.add_argument('--expectations-digest', required=True)
    parser.add_argument('--absent-pointer', required=True)
    args = parser.parse_args()
    try:
        digest = check(R['load'](args.manifest), R['load'](args.plan),
                       args.expectations_digest, args.absent_pointer)
    except R['Invalid'] as exc:
        sys.exit('first-use plan rejected: ' + str(exc))
    except (OSError, ValueError, RecursionError):
        sys.exit('cannot read first-use inputs')
    print('Structure only; no live checks or authorization. Plan digest:', digest)


if __name__ == '__main__':
    main()
