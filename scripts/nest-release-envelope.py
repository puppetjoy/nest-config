#!/usr/bin/env python3
"""Acquire a complete multi-architecture release without relabelling executors.

Authenticated GETs only; no build, trigger, alias promotion or host operation.
"""

import argparse
import copy
import json
from pathlib import Path
import runpy
import subprocess
import sys
from typing import Any

A = runpy.run_path(str(Path(__file__).with_name('nest-release-assemble.py')))
R = A['R']
require = R['require']
ARCHITECTURES = {'haswell', 'cortex-a53', 'sifive-u74'}


def selection(request: Any):
    """Validate the entire requested closure before any external acquisition."""
    R['fields'](request, 'schema kind release sources consumers assemblies', 'envelope request')
    require(type(request['schema']) is int and request['schema'] == 1
            and request['kind'] == 'nest_release_envelope_request', 'unsupported envelope request')
    return program(request['assemblies'], A['selection'], request)


def program(architectures, select, policy=None):
    """Shared static admission, independent of native resource acquisition."""
    require(type(architectures) is dict and architectures and set(architectures) <= ARCHITECTURES,
            'invalid architecture inventory')
    common = policy
    members, images, jobs = [], set(), set()
    for architecture, item in architectures.items():
        expected, _, selected_architecture = select(item)
        if common is None:
            common = expected
        require(expected['release'] == common['release'] and expected['sources'] == common['sources'],
                'architecture has different release or source closure')
        require(selected_architecture == architecture, 'member in wrong architecture')
        job = item['executor_job']['job']
        require(job not in jobs, 'executor job reused across architectures')
        jobs.add(job)
        require(expected['executor']['image'] not in images, 'executor image reused across architectures')
        images.add(expected['executor']['image'])
        members.extend(expected['members'])
    require(len(members) <= 128, 'envelope member inventory exceeds bound')
    # Reuse the existing complete member/consumer schema for global uniqueness,
    # identity and decision coverage only. No output is validated under this
    # temporary executor: each manifest retains its own independently read one.
    consumers = combined_consumers(architectures) if policy is None else policy['consumers']
    whole = copy.deepcopy(next(iter(architectures.values()))['expectations'])
    whole['members'], whole['consumers'] = members, consumers
    R['expectations'](whole)
    global_consumers = {c['project']: c for c in consumers}
    for item in architectures.values():
        local_consumers = {c['project']: c for c in item['expectations']['consumers']}
        require(set(local_consumers) == set(global_consumers), 'different consumer inventory across architectures')
        for project, local in local_consumers.items():
            global_row = global_consumers[project]
            require(set(local['members']) <= set(global_row['members']), 'local consumer outside selected program')
            require(local['decision'] == (global_row['decision'] if local['members'] else
                                         ('defer' if global_row['members'] else global_row['decision'])),
                    'architecture decision contradicts global consumer policy')
    return len(members)


def combined_consumers(graphs):
    """Infer a possible global policy; program checks every row against it."""
    consumers: dict[str, Any] = {}
    for graph in graphs.values():
        for row in graph['expectations']['consumers']:
            combined = consumers.setdefault(row['project'], dict(row, members=[]))
            if row['members']:
                combined['decision'] = row['decision']
                combined['members'].extend(row['members'])
    return list(consumers.values())


def preflight(graphs: Any):
    graph = runpy.run_path(str(Path(__file__).with_name('nest-release-graph.py')))

    def select(item):
        indexed, _, _, _ = graph['selection'](item)
        # Native selection already requires exactly one mapped architecture.
        cpu = next(iter(indexed.values()))['cpu']
        return item['expectations'], indexed, graph['B']['CPUS'][cpu]

    return program(graphs, select)


def envelope(request: Any, api):
    count = selection(request)
    assemblies = request['assemblies']
    acquired = {}
    resources = set()
    root_guids = set()
    for architecture in sorted(assemblies):
        result = A['assemble'](assemblies[architecture], api)
        for output in result['manifest']['candidate']['outputs']:
            producer = output['producer']
            identity = (producer['project'], producer['pipeline'], producer['job'])
            require(identity not in resources, 'producer reused across architectures')
            resources.add(identity)
            if output['member']['stage'] == 'stage3':
                guid = output['artifacts']['root']['dataset_guid']
                require(guid not in root_guids, 'host root GUID reused across architectures')
                root_guids.add(guid)
        acquired[architecture] = result
    # A previous architecture can change while a later one is acquired. Re-run
    # the existing bounded acquisition, including exact artifact/executor bytes,
    # across the entire program before accepting the envelope.
    for architecture in sorted(assemblies):
        require(A['assemble'](assemblies[architecture], api) == acquired[architecture],
                'architecture resources changed during envelope acquisition')
    return dict(schema=1, kind='nest_release_envelope', release=request['release'],
                sources=copy.deepcopy(request['sources']), consumers=copy.deepcopy(request['consumers']),
                request_digest=R['digest'](request), architectures=acquired, members=count,
                resource_verification='successful_native_jobs_and_exact_artifact_bytes_only',
                image_compatibility_verification='not_performed', promotion_authorized=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--envelope')
    mode.add_argument('--preflight-graphs', help='offline executor CPU to native graph JSON map')
    parser.add_argument('--output-dir', help='existing canonical durable artifact directory')
    args = parser.parse_args()
    if args.preflight_graphs is not None and args.output_dir is not None:
        parser.error('--output-dir requires --envelope')
    try:
        if args.preflight_graphs is not None:
            graphs = R['load'](args.preflight_graphs)
            count = preflight(graphs)
            print(json.dumps(dict(schema=1, architectures=len(graphs), members=count,
                                  graphs_digest=R['digest'](graphs), promotion_authorized=False), sort_keys=True))
            return 0
        result = envelope(R['load'](args.envelope), A['D']['GitLab']())
        payload = R['canonical'](result)
        require(len(payload) <= R['LIMIT'], 'envelope exceeds readable artifact bound')
        path = R['retain'](args.output_dir, payload) if args.output_dir else None
        print(json.dumps(dict(schema=1, architectures=len(result['architectures']), members=result['members'],
                              envelope_digest=R['digest'](result), path=path, readback_verified=path is not None,
                              promotion_authorized=False), sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, StopIteration, RecursionError, subprocess.SubprocessError):
        if args.preflight_graphs is not None:
            print('Native graph preflight refused; no graphs submitted', file=sys.stderr)
        else:
            print('Native release envelope refused or failed; no accepted envelope published', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
