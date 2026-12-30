#!/usr/bin/env python3
"""Join retained native acceptances offline, not a manifest or promotion gate.

Pass an independently frozen JSON selection (schema 1, kind nest_os_selection,
release, sources, graphs: [{request: native graph, executor_receipt: complete
executor member}, ...]) then one native acceptance JSON per graph in any order.
Freeze external bases in the requests; only native bindings can replace them.
Authenticate selection and successful acceptance job artifacts independently.
This checks consistency, not GitLab status, registry contents or bootability.
"""

import argparse
import copy
from pathlib import Path
import runpy
import sys
from typing import Any

G = runpy.run_path(str(Path(__file__).with_name('nest-release-graph.py')))
B, R = G['B'], G['R']
require, fields, digest = R['require'], R['fields'], R['digest']

# Qualification scope, not a source of build inputs. The shared ARM executor
# is intentionally distinct from the OS CPUs selected here.
PLATFORMS = {
    'raspberrypi': ('arm1176', 'server'), 'beagleboneblack': ('cortex-a8', 'server'),
    'raspberrypi5': ('cortex-a72', 'workstation'), 'vmware-fusion': ('cortex-a72', 'workstation'),
    'rock4': ('cortex-a72', 'server'), 'rock5': ('cortex-a72', 'server'),
    'wellsburg': ('haswell', 'server workstation'), 'strix-halo': ('zen5', 'server mobile'),
    'milkv-mars': ('sifive-u74', 'server'), 'milkv-pioneer': ('thead-c920', 'server'),
}


def matrix():
    rows = {}
    for platform, (cpu, variants) in PLATFORMS.items():
        rows['stage0-' + cpu] = ('stage0', cpu, None, 'server')
        for variant in variants.split():
            rows[f'stage1-{cpu}-{variant}'] = ('stage1', cpu, None, variant)
            rows[f'stage2-{platform}-{variant}'] = ('stage2', cpu, platform, variant)
    return rows


def header(row, kind, extra):
    fields(row, 'schema kind resource_verification image_compatibility_verification promotion_authorized ' + extra, kind)
    require(type(row['schema']) is int and row['schema'] == 1 and row['kind'] == kind
            and row['resource_verification'] == 'successful_native_jobs_and_exact_artifact_bytes_only'
            and row['image_compatibility_verification'] == 'not_performed'
            and row['promotion_authorized'] is False, 'invalid native receipt')


def check_graph(part, receipt):
    graph, executor = part['request'], part['executor_receipt']
    indexed, nodes, _, order = G['selection'](graph)
    require(set(indexed) == set(nodes), 'only rebuilt OS members allowed')
    expected = copy.deepcopy(graph['expectations'])
    require(digest(receipt['inputs']) == digest(graph), 'changed graph inputs')
    require(receipt['unbuilt_decisions'] == [c for c in expected['consumers'] if c['decision'] != 'rebuild'],
            'changed graph decisions')
    arch = B['check_executor'](executor, expected, indexed[order[0]]['cpu'])
    rebuilt = receipt['rebuilt']
    header(rebuilt, 'nest_release_assembled_candidate', 'manifest executor members')
    selected = rebuilt['executor']
    fields(selected, 'job receipt_digest', 'executor observation')
    job = selected['job']
    B['positive'](job['archive_size'])
    require(selected['receipt_digest'] == digest(executor)
            and graph['executor_job'] == dict(job=executor['job'], pipeline=executor['pipeline'])
            and job == dict(graph['executor_job'], project='nest/config', source=executor['sha'],
                            name='Build ' + arch, archive_size=job['archive_size']), 'executor substitution')

    # Replay the native compiler's only allowed transformation of frozen bases.
    manifest = rebuilt['manifest']
    candidate = manifest['candidate']
    outputs = {o['member']['id']: o for o in candidate['outputs']}
    require(set(outputs) == set(nodes) == set(rebuilt['members']), 'incomplete graph membership')
    for member in expected['members']:
        name = member['id']
        for edge in nodes[name]['bindings']:
            member['bases'][edge['base']] = outputs[edge['producer']]['artifacts'][edge['artifact']]
        observation = rebuilt['members'][name]
        selector = observation['selector']
        producer = outputs[name]['producer']
        evidence = observation['native']
        native = evidence['member_job']
        freezer = evidence['input_job']
        source = expected['sources']['nest/config']
        require(freezer['project'] == 'nest/config' and freezer['source'] == source
                and freezer['name'] in B['input_job_names'](name)
                and freezer['pipeline'] == selector['input_pipeline'] and freezer['job'] == selector['input_job'],
                'wrong native input')
        root, bridge = evidence['root'], evidence['bridge']
        downstream = bridge['downstream']
        require(root['sha'] == source and root['project_id'] == 3 and root['source'] == 'parent_pipeline'
                and root['status'] == 'success' and root['ref'] == G['graph_ref'](graph)
                and bridge['name'] == 'Build frozen member'
                and downstream['id'] == producer['pipeline'] and downstream['sha'] == producer['sha']
                and downstream['status'] == 'success' and downstream['source'] == 'pipeline'
                and [j['id'] for j in evidence['jobs'] if j['name'] == native['name']] == [producer['job']],
                'wrong native edge')
        require(selector['member'] == name and selector['input_pipeline'] == receipt['graph_pipeline']
                and all(selector[k] == native[k] == producer[k] for k in ('project', 'pipeline', 'job'))
                and native['source'] == producer['sha'] and native['name'] == nodes[name]['job_name'],
                'wrong native producer')
        B['positive'](selector['input_job'])
        for key in ('input_sha256', 'result_sha256'):
            R['match'](selector[key], r'[0-9a-f]{64}', 'native artifact')
    require(digest(R['validate'](expected, candidate)) == digest(manifest), 'changed assembled manifest')
    return arch, outputs


def check_edges(outputs):
    for output in outputs.values():
        member = output['member']
        cpu, stage = member['cpu'], member['stage']
        if stage == 'stage0':
            continue  # External immutable seed from the frozen request.
        if stage == 'stage1':
            parent, roles = 'stage0-' + cpu, {'normal': 'normal', 'debug': 'debug'}
        else:
            parent, roles = 'stage1-' + cpu + '-' + member['variant'], {'image': 'debug'}
        source = outputs[parent]
        for slot, role in roles.items():
            B['compatible'](member, slot, source['member'], role)
            require(member['bases'][slot] == source['artifacts'][role], 'wrong predecessor artifact')


def join(selection, receipts):
    fields(selection, 'schema kind release sources graphs', 'selection')
    parts: list[Any] = selection['graphs']
    scope = matrix()
    require(type(selection['schema']) is int and selection['schema'] == 1 and selection['kind'] == 'nest_os_selection'
            and type(parts) is list and 0 < len(parts) <= len(scope), 'invalid OS selection')
    accepted = {}
    jobs, pipelines = set(), set()
    for receipt in receipts:
        header(receipt, 'nest_release_graph_acceptance',
               'graph_sha256 graph_pipeline acceptance_job inputs rebuilt unbuilt_decisions')
        key = receipt['graph_sha256']
        B['positive'](receipt['acceptance_job'])
        B['positive'](receipt['graph_pipeline'])
        require(key not in accepted and receipt['acceptance_job'] not in jobs
                and receipt['graph_pipeline'] not in pipelines, 'duplicate graph acceptance')
        jobs.add(receipt['acceptance_job'])
        pipelines.add(receipt['graph_pipeline'])
        accepted[key] = receipt
    graphs, outputs, producers = [], {}, set()
    executor_digests: dict[str, str] = {}
    for part in parts:
        fields(part, 'request executor_receipt', 'partition')
        request = part['request']
        expected = request['expectations']
        require(expected['release'] == selection['release'], 'mixed release')
        require(expected['sources'] == selection['sources'], 'mixed sources')
        key = digest(request).removeprefix('sha256:')
        require(key in accepted, 'missing graph acceptance')
        receipt = accepted.pop(key)
        arch, rows = check_graph(part, receipt)
        executor_digest = receipt['rebuilt']['executor']['receipt_digest']
        require(executor_digests.setdefault(arch, executor_digest) == executor_digest,
                f'conflicting executor receipts for {arch}')
        for name, output in rows.items():
            member, producer = output['member'], output['producer']
            identity = tuple(member[k] for k in ('stage', 'cpu', 'platform', 'variant'))
            require(scope.get(name) == identity, 'outside OS scope')
            resource = (producer['project'], producer['job'])
            require(name not in outputs and resource not in producers, 'duplicate OS member or producer')
            producers.add(resource)
            outputs[name] = output
        graphs.append(dict(architecture=arch, graph_sha256=key, graph_pipeline=receipt['graph_pipeline'],
                           acceptance_job=receipt['acceptance_job'], acceptance_digest=digest(receipt),
                           executor=receipt['rebuilt']['executor'], members=sorted(rows)))
    require(not accepted and set(outputs) == set(scope), 'incomplete or extra OS inventory')
    check_edges(outputs)
    return dict(schema=1, kind='nest_os_inventory', selection_digest=digest(selection), release=selection['release'],
                sources=selection['sources'], graphs=graphs, outputs=outputs, promotion_authorized=False,
                resource_verification='offline_consistency_only', image_compatibility_verification='not_performed')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('selection')
    parser.add_argument('acceptances', nargs='+')
    args = parser.parse_args()
    try:
        require(len(args.acceptances) <= len(matrix()), 'too many acceptances')
        result = join(R['load'](args.selection), map(R['load'], args.acceptances))
        sys.stdout.buffer.write(R['canonical'](result))
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError) as exc:
        parser.error(str(exc) if isinstance(exc, R['Invalid']) else 'invalid inventory evidence')


if __name__ == '__main__':
    main()