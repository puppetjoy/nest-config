"""Offline public Stage 3 contract. No build, trust discovery or production route."""

import copy
import hashlib
from pathlib import Path
import re
import runpy

BIND = runpy.run_path(str(Path(__file__).with_name('nest-release-bind.py')))
R = BIND['RELEASE']
fields, match, require = R['fields'], R['match'], R['require']
KIND = 'nest-stage3-payload-v1'
PIN = r'[0-9a-f]{64}'


def _stage2(expected, result, member):
    # The protected result pin already covers the exact producer IDs. Reuse
    # the existing job/receipt and output checks; never pass the receipt on.
    try:
        producer = result['output']['producer']
        selector = dict(member=member, project='nest/stage2', pipeline=producer['pipeline'], job=producer['job'])
        return BIND['check_result'](expected, result, selector)
    except (KeyError, TypeError, AttributeError, IndexError):
        raise R['Invalid']('malformed Stage 2 result') from None


def construct(*, host, target, expected, result):
    """Use protected host selection and frozen Stage 2 expectations, not builder assertions."""
    fields(target, 'host cpu platform variant compatibility executor predecessor identity_policy_sha256 ca_pem_sha256', 'target')
    require(target['host'] == host, 'wrong host')
    match(host, R['TOKEN'], 'host')
    for key in ('identity_policy_sha256', 'ca_pem_sha256'):
        match(target[key], PIN, key)
    executor = target['executor']
    fields(executor, 'source image', 'public executor')
    match(executor['source'], R['SHA'], 'public executor source')
    match(executor['image'], R['IMAGE'], 'public executor image')
    indexed = R['expectations'](expected)
    require(all(row['stage'] != 'stage3' for row in indexed.values()), 'legacy Stage 3 input')
    require(all(row['cpu'] != 'cortex-a53' and row['platform'] != 'radxazero'
                for row in indexed.values() if row['stage'] != 'tool'), 'deferred OS target')
    sources = expected['sources']
    public = {'nest/config', 'nest/overlay', 'nest/gentoo/portage', 'nest/gentoo/haskell',
              'nest/stage0', 'nest/stage1', 'nest/stage2', 'nest/stage3'} | R['TOOL_CONSUMERS']
    require('nest/stage3' in sources and set(sources) <= public, 'unexpected source closure')
    predecessor = target['predecessor']
    fields(predecessor, 'member image result_sha256', 'predecessor')
    require(hashlib.sha256(R['canonical'](result)).hexdigest() == predecessor['result_sha256'], 'wrong Stage 2 result')
    match(predecessor['member'], R['TOKEN'], 'Stage 2 member')
    require(predecessor['member'] in indexed, 'unknown predecessor')
    output = _stage2(expected, result, predecessor['member'])
    BIND['compatible'](dict(target, stage='stage3', mode='fresh', project='nest/stage3'), 'image', output['member'], 'image')
    require(output['artifacts']['image'] == predecessor['image'], 'wrong Stage 2 image')
    require(executor['image'].split('@')[1] != expected['executor']['image'].split('@')[1],
            'cannot reuse legacy executor')
    for value in target['compatibility'].values():
        match(value, R['TOKEN'], 'boot compatibility')
    match(target['compatibility']['kernel'], r'[0-9]+[.][0-9]+[.][0-9]+', 'kernel version')
    member = dict(target, kind=KIND, release=expected['release'], sources=sources)
    require(not re.search(rb'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', R['canonical'](member)),
            'UUID in public member')
    return copy.deepcopy(member)


def admit(*, host, target, expected, result, output, archive_sha256, trusted_lookup=None):
    """Compare against independently authenticated executable provenance, never a builder flag."""
    member = construct(host=host, target=target, expected=expected, result=result)
    fields(output, 'member producer archive_sha256', 'payload output')
    require(output['member'] == member, 'public member mismatch')
    R['producer'](output['producer'], 'nest/stage3', member['sources'])
    match(archive_sha256, PIN, 'observed archive digest')
    require(output['archive_sha256'] == archive_sha256, 'archive mismatch')
    snapshot = copy.deepcopy(output)
    require(callable(trusted_lookup), 'missing provenance verifier')
    authenticated = trusted_lookup(member['release'], host)
    require(type(authenticated) is bytes and authenticated == R['canonical'](snapshot),
            'missing or mismatched executable provenance')
    return snapshot
