#!/usr/bin/env python3
"""Compile and freeze a same-source native release DAG using existing CI routes."""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
D = runpy.run_path(str(ROOT / 'scripts/nest-release-discover.py'))
B = D['BIND']
R = D['R']
I = runpy.run_path(str(ROOT / 'scripts/nest-release-inputs.py'))
A = runpy.run_path(str(ROOT / 'scripts/nest-release-assemble.py'))
require = R['require']
KEYS = ('RELEASE_GRAPH', 'RELEASE_GRAPH_FILE', 'RELEASE_GRAPH_NODE', 'RELEASE_GRAPH_MEMBER',
        'RELEASE_GRAPH_INPUT_PIPELINE', 'RELEASE_GRAPH_INPUT_JOB', 'RELEASE_GRAPH_INPUT_SHA256',
        'RELEASE_GRAPH_ROOT_PIPELINE')

CONFLICTS = ('EXECUTOR_BOOTSTRAP', 'RELEASE_BOOTSTRAP_FILE', 'RELEASE_BOOTSTRAP_PIPELINE',
             'RELEASE_BOOTSTRAP_JOB', 'RELEASE_BOOTSTRAP_SHA256', 'BUILD', 'EXECUTOR_ONLY',
             'RELEASE_CANDIDATE', 'RELEASE_VALIDATE_ONLY', 'NEST_DAG_FIXTURE', 'RELEASE_DAG',
             'RELEASE_DAG_FIXTURE', 'RELEASE_EXPECTATIONS_FILE', 'RELEASE_DISCOVERY_FILE',
             'RELEASE_ROUTE', 'RELEASE_ROUTE_MEMBER', 'RELEASE_ROUTE_EXECUTOR_PIPELINE',
             'RELEASE_ROUTE_EXECUTOR_JOB', 'RELEASE_ROUTE_PLACEMENT', 'REFRESH',
             'NEST_LEGACY_BUILD', 'FROM_GENTOO', 'STAGE0_RESUME', 'CPU', 'VARIANT',
             'PLATFORM', 'CLUSTER', 'PROFILE', 'RUNNER_SMOKE_TAG')


class GitLab(D['GitLab']):
    def get(self, path):
        if path == 'job':
            require(os.environ.get('CI_JOB_TOKEN'), 'missing job token')
            return self._read(path, 'job')
        if re.fullmatch(r'projects/nest%2Fconfig/jobs/[1-9][0-9]{0,19}/artifacts/release-graph/(?:request|receipt)\.json', path):
            return self._read(path, 'artifact')
        return super().get(path)


def selected(env):
    if not any(env.get(k) for k in KEYS):
        return None
    require(not any(env.get(k) for k in CONFLICTS), 'conflicting graph selection')
    if env.get('CI_COMMIT_TAG'):
        require(env['CI_COMMIT_TAG'] == 'nest-release/' + env.get('CI_COMMIT_SHA', '') and not env.get('CI_COMMIT_BRANCH')
                and (env.get('RELEASE_GRAPH_NODE') == 'true' or (env.get('RELEASE_GRAPH') == 'true'
                     and env.get('RELEASE_GRAPH_SNAPSHOT') and env.get('CI_PIPELINE_SOURCE') == 'api')),
                'invalid snapshot selection')
    else:
        require(not env.get('RELEASE_GRAPH_SNAPSHOT'), 'snapshot requires tag')
    if env.get('RELEASE_GRAPH') in ('true', 'verify-inputs'):
        require(env.get('CI_PIPELINE_SOURCE') in ('api', 'web', 'trigger'), 'unsupported graph source')
        require(env.get('RELEASE_GRAPH_FILE') and not env.get('RELEASE_INPUTS')
                and not any(env.get(k) for k in KEYS[2:]), 'invalid graph compilation selection')
        return 'compile'
    require(env.get('RELEASE_GRAPH_NODE') in ('true', 'verify-inputs') and env.get('RELEASE_INPUTS') == 'true'
            and env.get('CI_PIPELINE_SOURCE') == 'parent_pipeline'
            and not env.get('RELEASE_GRAPH') and not env.get('RELEASE_GRAPH_FILE'), 'invalid graph node selection')
    R['match'](env.get('RELEASE_GRAPH_MEMBER'), R['TOKEN'], 'graph member')
    for key in ('RELEASE_GRAPH_INPUT_PIPELINE', 'RELEASE_GRAPH_INPUT_JOB', 'RELEASE_GRAPH_ROOT_PIPELINE'):
        R['match'](env.get(key), r'[1-9][0-9]{0,19}', 'graph resource')
    R['match'](env.get('RELEASE_GRAPH_INPUT_SHA256'), r'[0-9a-f]{64}', 'graph artifact digest')
    return 'node'


def selection(request: Any) -> tuple[dict[str, Any], dict[str, Any], dict[str, set[str]], list[str]]:
    extra = ' snapshot' if 'snapshot' in request else ''
    R['fields'](request, 'schema kind expectations executor_job nodes' + extra, 'release graph')
    if extra:
        R['fields'](request['snapshot'], 'pipeline job', 'main publication')
        for value in request['snapshot'].values():
            B['positive'](value)
    require(type(request['schema']) is int and request['schema'] == 1
            and request['kind'] == 'nest_release_graph', 'unsupported graph')
    indexed = R['expectations'](request['expectations'])
    R['fields'](request['executor_job'], 'pipeline job', 'graph executor')
    for value in request['executor_job'].values():
        B['positive'](value)
    require(all(m['cpu'] in B['CPUS'] for m in indexed.values())
            and len({B['CPUS'][m['cpu']] for m in indexed.values()}) == 1, 'graph requires one executor architecture')
    nodes = request['nodes']
    require(type(nodes) is list and 0 < len(nodes) <= 32, 'invalid graph node inventory')
    rebuilt = {m['id'] for m in indexed.values() if next(c['decision'] for c in request['expectations']['consumers']
                                                       if c['project'] == m['project']) == 'rebuild'}
    names = [n['member'] for n in nodes]
    require(len(set(names)) == len(names) and set(names) == rebuilt, 'graph must cover every rebuilt member exactly once')
    dependencies = {}
    for node in nodes:
        R['fields'](node, 'member job_name placement bindings', 'graph node')
        member = indexed[node['member']]
        require(member['project'] in B['PROJECTS'] - {'nest/config'}, 'unsupported graph producer')
        R['text'](node['job_name'], 'candidate job name')
        require(node['job_name'].startswith('Candidate ') and '$' not in node['job_name'], 'invalid candidate job name')
        if member['stage'] == 'stage3':
            R['absolute_path'](node['placement'], 'graph placement')
            require('$' not in node['placement'], 'variable expansion in placement')
        else:
            require(node['placement'] is None, 'placement outside Stage 3')
        edges = node['bindings']
        require(type(edges) is list and len(edges) <= 2, 'invalid graph bindings')
        slots = set()
        parents = set()
        for edge in edges:
            R['fields'](edge, 'base producer artifact', 'graph edge')
            require(edge['base'] in member['bases'] and edge['base'] not in slots, 'duplicate or unknown base slot')
            require(type(edge['producer']) is str and edge['producer'] in rebuilt
                    and edge['producer'] != member['id'], 'unknown or self dependency')
            B['compatible'](member, edge['base'], indexed[edge['producer']], edge['artifact'])
            slots.add(edge['base'])
            parents.add(edge['producer'])
        require(not edges or slots == set(member['bases']), 'partial member binding')
        require(member['stage'] != 'stage1' or len(parents) <= 1, 'split Stage 1 base pair')
        dependencies[node['member']] = parents
    # Deterministic topological ordering; no arbitrary global serialization.
    order = []
    remaining = set(names)
    while remaining:
        ready = sorted(n for n in remaining if dependencies[n] <= set(order))
        require(ready, 'cyclic graph')
        order.extend(ready)
        remaining.difference_update(ready)
    require(b'$' not in R['canonical'](request), 'variable expansion in graph input')
    return indexed, {n['member']: n for n in nodes}, dependencies, order


def verification_selection(request):
    """A real scoped freezer, but no candidate or invented predecessor output."""
    indexed, nodes, dependencies, order = selection(request)
    require(len(nodes) == 1, 'input verification requires exactly one independent node')
    member = indexed[order[0]]
    require(not dependencies[order[0]] and member['stage'] == 'stage0'
            and member['project'] == 'nest/stage0' and member['variant'] == 'server'
            and member['mode'] == 'refresh', 'input verification only supports independent Stage 0 refresh')


def graph_ref(request):
    return 'nest-release/' + request['expectations']['sources']['nest/config'] if 'snapshot' in request else 'main'


def anchor(api, request):
    """A later graph must continue a real main publication of this release."""
    binding = request['snapshot']
    expected = request['expectations']
    source = expected['sources']['nest/config']
    parent = D['pipeline'](api, 'nest/config', binding['pipeline'], source, root=True)
    require(parent['ref'] == 'main' and parent['source'] in ('api', 'web', 'trigger'), 'not a main graph')
    job = B['job'](api, 'nest/config', parent['id'], binding['job'], source)
    require(job['name'] == 'Compile release graph', 'not a graph publication')
    path = B['prefix']('nest/config') + '/jobs/' + str(binding['job']) + '/artifacts/release-graph/'
    raw = api.get(path + 'request.json')
    receipt = B['decode'](api.get(path + 'receipt.json'))
    original = B['decode'](raw)
    selection(original)
    require(receipt['kind'] == 'nest_release_graph_publication' and receipt['source'] == source
            and receipt['pipeline'] == parent['id'] and receipt['job'] == binding['job']
            and receipt['request_sha256'] == hashlib.sha256(raw).hexdigest()
            and 'snapshot' not in original and original['expectations']['release'] == expected['release']
            and original['expectations']['sources']['nest/config'] == source, 'wrong main release binding')


def authenticate(api, env, source, *, required=False):
    # Never select the current job by a caller-supplied ID. /job identifies
    # the bearer; the exact pipeline endpoint supplies ref type and source.
    job = B['decode'](api.get('job'))
    if required:
        require(job.get('allow_failure') is False, 'required graph job only')
    parent = job['pipeline']
    row = D['pipeline'](api, 'nest/config', parent['id'], source, root=True)
    B['positive'](job['id'])
    require(env['CI_PROJECT_PATH'] == 'nest/config' and env['CI_PROJECT_ID'] == '3', 'wrong Config environment')
    require(job['status'] == row['status'] == 'running' and job['name'] == env['CI_JOB_NAME']
            and job['id'] == int(env['CI_JOB_ID']) and row['id'] == int(env['CI_PIPELINE_ID'])
            and parent['project_id'] == 3 and parent['sha'] == job['commit']['id'] == source
            and parent['ref'] == job['ref'] == env['CI_COMMIT_REF_NAME'] == row['ref']
            and row['source'] == env['CI_PIPELINE_SOURCE'] and job['tag'] is (row['ref'] != 'main')
            and (env.get('CI_COMMIT_TAG') or env.get('CI_COMMIT_BRANCH')) == row['ref']
            and not (env.get('CI_COMMIT_TAG') and env.get('CI_COMMIT_BRANCH')), 'wrong running Config job')
    return row['ref']


def graph_child(api, request, compiler_id, child_id, bridge):
    source = request['expectations']['sources']['nest/config']
    compiler = D['pipeline'](api, 'nest/config', compiler_id, source, root=True)
    child = D['pipeline'](api, 'nest/config', child_id, source, root=True)
    require(compiler['source'] in ('api', 'web', 'trigger') and child['source'] == 'parent_pipeline'
            and compiler['ref'] == child['ref'] == graph_ref(request)
            and all(edge[k] == actual[k] for edge, actual in ((bridge['pipeline'], compiler),
                                                             (bridge['downstream_pipeline'], child))
                    for k in ('project_id', 'id', 'ref', 'sha')), 'wrong native Config lineage')
    if 'snapshot' in request:
        anchor(api, request)
    return child['ref']


GATEWAY_KIND = 'nest-public-controller-request-v1'


def gateway_image(request, env, source):
    # The protected source selects the stable portion before the image exists.
    # inputs_sha256 includes this commit and image. A separate reviewer binds
    # the *whole* request after the build. CI transports, never selects, the pin.
    raw = subprocess.check_output(['git', '--no-replace-objects', '-C', env['CI_PROJECT_DIR'], 'show',
                                   source + ':data/release/gateway-controller.json'],
                                  stderr=subprocess.DEVNULL, timeout=30)
    policy = B['decode'](raw)
    R['fields'](policy, 'host repository review_key request', 'Gateway selection')
    require(policy['host'] == 'gateway', 'wrong controller host')
    R['match'](policy['repository'], r'registry\.gitlab\.joyfullee\.me/nest/config/[a-z0-9][a-z0-9._-]*controller',
               'public controller repository')
    sha = r'[0-9a-f]{64}'
    R['match'](policy['review_key'], sha, 'Gateway review key')
    R['fields'](request, 'kind inventory_sha256 predecessor inputs_sha256 public_inputs_sha256 worker_sha256 scratch_bytes',
                'Gateway request')
    stable = request.copy()
    for field in ('inputs_sha256', 'public_inputs_sha256'):
        R['match'](stable.pop(field), sha, field)
    require(R['canonical'](stable) == R['canonical'](policy['request']), 'unreviewed Gateway request')
    for field in ('inventory_sha256', 'worker_sha256'):
        R['match'](request[field], sha, field)
    require(type(request['scratch_bytes']) is int and 0 < request['scratch_bytes'] < 2**63, 'invalid scratch limit')
    leaf = request['predecessor']
    R['fields'](leaf, 'member graph_pipeline request_sha256 acceptance_digest acceptance_job producer', 'Gateway leaf')
    require(leaf['member'] == 'stage2-wellsburg-server', 'wrong Gateway predecessor')
    for field in ('graph_pipeline', 'acceptance_job'):
        B['positive'](leaf[field])
    R['match'](leaf['request_sha256'], sha, 'accepted request')
    R['match'](leaf['acceptance_digest'], R['DIGEST'], 'acceptance digest')
    producer = leaf['producer']
    R['match'](producer['sha'], R['SHA'], 'Stage 2 source')
    R['producer'](producer, 'nest/stage2', {'nest/stage2': producer['sha']})

    pin = env.get('GATEWAY_CONTROLLER_PIN', '')
    R['match'](pin, sha + r'\.[0-9a-f]{128}', 'protected Gateway pin')
    digest, signature = pin.split('.')
    image = policy['repository'] + '@sha256:' + digest
    statement = dict(kind='nest-gateway-controller-pin-v1', host='gateway', source=source,
                     image=image, request_sha256=hashlib.sha256(R['canonical'](request)).hexdigest())
    controller = runpy.run_path(str(ROOT / 'scripts/nest-release-controller.py'))
    controller['verify'](bytes.fromhex(policy['review_key']), R['canonical'](statement), bytes.fromhex(signature))
    return image


def gateway_selection(request, env, api, job):
    require(api is not None and selected(env) == 'compile' and env['RELEASE_GRAPH'] == 'true'
            and env.get('CI_COMMIT_REF_PROTECTED') == 'true' and env.get('CI_COMMIT_BRANCH') == 'main'
            and env['CI_PIPELINE_SOURCE'] == 'api' and env['CI_JOB_NAME'] == job
            and not env.get('CI_COMMIT_TAG'), 'protected main API required')
    for key in env:
        if key.startswith(('RELEASE_', 'GATEWAY_', 'CONTROLLER_', 'NEST_', 'CI_MERGE_REQUEST_')):
            require(key in ('RELEASE_GRAPH', 'RELEASE_GRAPH_FILE', 'GATEWAY_CONTROLLER_PIN'), 'unexpected Gateway selector')
    require(not any(k in env for k in ('GIT_STRATEGY', 'GIT_DIR', 'GIT_WORK_TREE', 'GIT_OBJECT_DIRECTORY',
                                       'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_ALTERNATE_OBJECT_DIRECTORIES',
                                       'GIT_REPLACE_REF_BASE', 'GIT_CONFIG_COUNT', 'IMAGE', 'EXECUTOR_IMAGE')),
            'controller override')
    with open(env['RELEASE_GRAPH_FILE'], 'rb') as stream:
        require(stream.read(R['LIMIT'] + 1) == R['canonical'](request), 'noncanonical Gateway request')
    source = I['identity'](dict(env, RELEASE_INPUTS='true'), Path(env['CI_PROJECT_DIR']))
    require(authenticate(api, env, source, required=True) == 'main', 'wrong Gateway ref')
    return source, gateway_image(request, env, source)


def compile_gateway(request, env, api):
    source, image = gateway_selection(request, env, api, 'Compile release graph')
    raw = R['canonical'](request)
    variables = dict(RELEASE_GRAPH_INPUT_PIPELINE=env['CI_PIPELINE_ID'], RELEASE_GRAPH_INPUT_JOB=env['CI_JOB_ID'],
                     RELEASE_GRAPH_INPUT_SHA256=hashlib.sha256(raw).hexdigest(),
                     RELEASE_GRAPH_ROOT_PIPELINE='$CI_PIPELINE_ID', RELEASE_GRAPH_MEMBER='stage3-gateway', GIT_STRATEGY='none')
    graph = {
        'workflow': {'rules': [{'if': '$CI_PIPELINE_SOURCE == "parent_pipeline"'}, {'when': 'never'}],
                     'auto_cancel': {'on_new_commit': 'none'}},
        'stages': ['Candidates'],
        'Freeze release inputs stage3-gateway': dict(
            stage='Candidates', needs=[], allow_failure=False, inherit={'variables': False},
            image=image, tags=['builder', 'zen5'], variables=variables,
            script=['/usr/bin/python3 -ISB /opt/nest/controller.py']),
    }
    return publish_graph(env, source, raw, graph, 1, False)


def compile_graph(request: Any, env, api=None):
    require(selected(env) == 'compile', 'graph compilation not selected')
    if isinstance(request, dict) and request.get('kind') == GATEWAY_KIND:
        return compile_gateway(request, env, api)
    indexed, nodes, dependencies, order = selection(request)
    verifying = env.get('RELEASE_GRAPH') == 'verify-inputs'
    if verifying:
        verification_selection(request)
    source = I['identity'](dict(env, RELEASE_INPUTS='true'), Path(env.get('CI_PROJECT_DIR', '')))
    require(source == request['expectations']['sources']['nest/config']
            and env.get('CI_JOB_NAME') == 'Compile release graph'
            and (env.get('CI_COMMIT_TAG') or env.get('CI_COMMIT_BRANCH')) == graph_ref(request),
            'wrong graph source, ref or job')
    if api is not None:
        require(authenticate(api, env, source) == graph_ref(request), 'unauthenticated graph ref')
    if 'snapshot' in request:
        require(api is not None and env.get('RELEASE_GRAPH_SNAPSHOT') == request['expectations']['release']
                and env.get('CI_COMMIT_TAG') and not verifying, 'snapshot not selected')
        require(request['snapshot']['pipeline'] < int(env['CI_PIPELINE_ID']), 'not a later graph root')
        anchor(api, request)
        executor = D['pipeline'](api, 'nest/config', request['executor_job']['pipeline'],
                                 request['expectations']['executor']['source'], root=True)
        require(executor['ref'] == 'main' and executor['status'] == 'success', 'snapshot executor not on main')
    raw = R['canonical'](request)
    graph = {'workflow': {'rules': [{'if': '$CI_PIPELINE_SOURCE == "parent_pipeline"'}, {'when': 'never'}]},
             'stages': ['Candidates']}
    if not verifying:
        graph['workflow']['auto_cancel'] = {'on_new_commit': 'none'}
    image = 'registry.gitlab.joyfullee.me/nest/tools/agent@sha256:820cc8a130309a07db90685958bb9cac87d8376ab63f2d45457e87431ad93e34'
    for name in order:
        freezer = 'Freeze release inputs ' + name
        graph[freezer] = {
            'stage': 'Candidates', 'needs': ['Release node ' + p for p in sorted(dependencies[name])],
            'allow_failure': False, 'inherit': {'variables': False},
            'image': image, 'tags': ['builder', 'zen5'],
            'script': ['python3 scripts/nest-release-graph.py --ci --freeze-node'],
            'variables': {'RELEASE_INPUTS': 'true', 'RELEASE_GRAPH_NODE': 'verify-inputs' if verifying else 'true', 'RELEASE_GRAPH_MEMBER': name,
                          'RELEASE_GRAPH_INPUT_PIPELINE': env['CI_PIPELINE_ID'],
                          'RELEASE_GRAPH_INPUT_JOB': env['CI_JOB_ID'],
                          'RELEASE_GRAPH_INPUT_SHA256': hashlib.sha256(raw).hexdigest(),
                          'RELEASE_GRAPH_ROOT_PIPELINE': '$CI_PIPELINE_ID'},
            'artifacts': {'when': 'on_success', 'paths': ['release-inputs/']}}
        graph['Release node ' + name] = {
            'stage': 'Candidates', 'needs': [freezer],
            'allow_failure': False, 'inherit': {'variables': False},
            'trigger': {'include': [{'artifact': 'release-inputs/candidate.yml', 'job': freezer}], 'strategy': 'mirror',
                        'forward': {'yaml_variables': True, 'pipeline_variables': False}}}
    graph['Accept release graph'] = {
        'stage': 'Candidates', 'needs': ['Release node ' + name for name in order],
        'allow_failure': False, 'inherit': {'variables': False},
        'image': 'registry.gitlab.joyfullee.me/nest/tools/agent@sha256:820cc8a130309a07db90685958bb9cac87d8376ab63f2d45457e87431ad93e34',
        'tags': ['builder', 'zen5'], 'script': ['python3 scripts/nest-release-graph.py --ci --accept'],
        'variables': {'RELEASE_INPUTS': 'true', 'RELEASE_GRAPH_INPUT_PIPELINE': env['CI_PIPELINE_ID'],
                      'RELEASE_GRAPH_INPUT_JOB': env['CI_JOB_ID'],
                      'RELEASE_GRAPH_INPUT_SHA256': hashlib.sha256(raw).hexdigest(),
                      'RELEASE_GRAPH_ROOT_PIPELINE': '$CI_PIPELINE_ID'},
        'artifacts': {'when': 'on_success', 'paths': ['release-graph-acceptance/']}}
    if verifying:
        # Input observations are not member results. Never send them to the
        # production assembler or emit a misleading graph acceptance receipt.
        del graph['Accept release graph']
    # Public source policy is checked before any graph can schedule Stage 3.
    I['check_kernels'](Path(env['CI_PROJECT_DIR']), source, request['expectations']['members'])
    I['identity_trust'](request['expectations'], Path(env['CI_PROJECT_DIR']), source)
    return publish_graph(env, source, raw, graph, len(nodes), verifying)


def publish_graph(env, source, raw, graph, count, verifying):
    receipt = dict(schema=1, kind='nest_release_graph_publication', source=source,
                   pipeline=int(env['CI_PIPELINE_ID']), job=int(env['CI_JOB_ID']), nodes=count,
                   request_sha256=hashlib.sha256(raw).hexdigest(), graph_sha256=hashlib.sha256(R['canonical'](graph)).hexdigest(),
                   execution='not_started', promotion_authorized=False)
    if verifying:
        receipt['kind'] = 'nest_release_graph_input_verification_publication'
    publish(Path(env['CI_PROJECT_DIR']) / 'release-graph',
            {'request.json': raw, 'graph.yml': R['canonical'](graph), 'receipt.json': R['canonical'](receipt)})
    return receipt


def publish(directory, records):
    directory.mkdir(mode=0o700)
    for name, raw in records.items():
        require(len(raw) <= R['LIMIT'], 'oversized graph artifact')
        with (directory / name).open('xb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    for name, raw in records.items():
        require((directory / name).read_bytes() == raw, 'graph artifact readback failed')


def native_node(api, request: Any, root_id, name):
    """Resolve graph/freezer -> route child directly, without a config node layer."""
    sha = request['expectations']['sources']['nest/config']
    root = D['pipeline'](api, 'nest/config', root_id, sha, root=True)
    require(root['source'] == 'parent_pipeline' and root['ref'] == graph_ref(request), 'not a compiled graph child')
    bridge = D['selected'](D['listing'](api, 'nest/config', root_id, 'bridges'), 'Release node ' + name)
    require(bridge['pipeline']['id'] == root_id and bridge['pipeline']['sha'] == sha
            and bridge['pipeline']['project_id'] == root['project_id'] and bridge['pipeline']['ref'] == root['ref'], 'graph bridge parent mismatch')
    child = D['pipeline'](api, 'nest/config', bridge['downstream_pipeline']['id'], sha, root=True)
    require(child['ref'] == root['ref'] and child['status'] == 'success' and child['source'] == 'parent_pipeline'
            and all(bridge['downstream_pipeline'][k] == child[k] for k in ('id', 'project_id', 'sha', 'ref', 'status')),
            'route child has not succeeded or moved')
    routes = D['listing'](api, 'nest/config', child['id'], 'bridges')
    require(len(routes) == 1 and routes[0]['name'] == 'Build frozen member', 'unexpected route child bridge')
    jobs = D['listing'](api, 'nest/config', root_id, 'jobs')
    names = B['input_job_names'](name)
    inputs = [j for j in jobs if j['name'] in names]
    require(len(inputs) == 1 and inputs[0]['name'] == 'Freeze release inputs ' + name,
            'missing or ambiguous scoped graph freezer')
    freezer = D['selected'](inputs, inputs[0]['name'])
    observed = B['job'](api, 'nest/config', root_id, freezer['id'], sha)
    require(observed['name'] == freezer['name'], 'graph freezer identity changed')
    # GitLab adds volatile duration, runner and user metadata to bridge rows.
    # Compare resource identity, required success and exact parent/child pins,
    # not unrelated mutable display metadata, across independent acquisitions.
    stable_bridge = {key: bridge[key] for key in ('id', 'name', 'status', 'allow_failure')}
    stable_bridge['pipeline'] = {key: bridge['pipeline'][key] for key in ('id', 'project_id', 'sha')}
    stable_bridge['downstream_pipeline'] = {
        key: bridge['downstream_pipeline'][key] for key in ('id', 'project_id', 'sha', 'ref', 'status')}
    return dict(root_pipeline=child['id'], input_pipeline=root_id, bridge='Build frozen member'), dict(
        root=root, bridge=stable_bridge, child=child, freezer=observed)


def active_job(api, root_id, names, env, source):
    """Stable job identity only; duration, runner and user metadata are volatile."""
    jobs = D['listing'](api, 'nest/config', root_id, 'jobs')
    current = [j for j in jobs if j['name'] in names]
    require(len(current) == 1, 'missing or ambiguous active graph job')
    row = current[0]
    require(row['name'] == env['CI_JOB_NAME'] and row['id'] == int(env['CI_JOB_ID'])
            and row['status'] == 'running' and row.get('allow_failure') is False
            and row.get('erased_at') is None, 'graph job is not the active required job')
    parent = row['pipeline']
    B['positive'](row['id'])
    B['positive'](parent['id'])
    B['positive'](parent['project_id'])
    require(parent['id'] == root_id and parent['sha'] == source
            and parent['project_id'] == 3 and row['commit']['id'] == source,
            'active graph job identity mismatch')
    return dict(id=row['id'], name=row['name'], status=row['status'],
                pipeline=root_id, project_id=3, source=source)


def active_freezer(api, root_id, name, env, source):
    return active_job(api, root_id, B['input_job_names'](name), env, source)


def freeze_node(env, api):
    require(selected(env) == 'node'
            and env.get('CI_JOB_NAME') == 'Freeze release inputs ' + env['RELEASE_GRAPH_MEMBER'], 'node not selected')
    source = I['identity'](env, Path(env.get('CI_PROJECT_DIR', '')))
    graph_pipeline, graph_job = int(env['RELEASE_GRAPH_INPUT_PIPELINE']), int(env['RELEASE_GRAPH_INPUT_JOB'])
    root_id = int(env['RELEASE_GRAPH_ROOT_PIPELINE'])
    require(int(env['CI_PIPELINE_ID']) == root_id and root_id != graph_pipeline, 'wrong flattened graph pipeline')
    producer = B['job'](api, 'nest/config', graph_pipeline, graph_job, source)
    require(producer['name'] == 'Compile release graph', 'wrong graph publication job')
    path = B['prefix']('nest/config') + '/jobs/' + str(graph_job) + '/artifacts/release-graph/request.json'
    raw = api.get(path)
    require(hashlib.sha256(raw).hexdigest() == env['RELEASE_GRAPH_INPUT_SHA256'], 'graph input bytes changed')
    request = B['decode'](raw)
    indexed, nodes, dependencies, _ = selection(request)
    verifying = env.get('RELEASE_GRAPH_NODE') == 'verify-inputs'
    if verifying:
        verification_selection(request)
    require(request['expectations']['sources']['nest/config'] == source, 'graph uses another source')
    name = env['RELEASE_GRAPH_MEMBER']
    require(name in nodes, 'unknown graph node')
    # Bind the running freezer job to this graph, not a caller-supplied node pipeline.
    root = D['pipeline'](api, 'nest/config', root_id, source, root=True)
    require(root['source'] == 'parent_pipeline', 'wrong graph root source')
    active = active_freezer(api, root_id, name, env, source)
    # Prove the root is the compiler's artifact-backed child, not another graph.
    compiler_routes = D['listing'](api, 'nest/config', graph_pipeline, 'bridges')
    matches = [b for b in compiler_routes if b['name'] == 'Run release graph']
    require(len(matches) == 1 and matches[0]['status'] == 'running' and matches[0].get('allow_failure') is False
            and matches[0]['pipeline']['id'] == graph_pipeline and matches[0]['pipeline']['sha'] == source
            and matches[0]['downstream_pipeline']['id'] == root_id
            and matches[0]['downstream_pipeline']['sha'] == source
            and matches[0]['downstream_pipeline']['project_id'] == 3, 'graph root is not the published child')
    ref = graph_child(api, request, graph_pipeline, root_id, matches[0])
    require((env.get('CI_COMMIT_TAG') or 'main') == ref, 'wrong freezer ref')
    node = nodes[name]
    producers, observations = {}, {}
    for parent in sorted(dependencies[name]):
        resolved, observations[parent] = native_node(api, request, root_id, parent)
        producers[parent] = dict(project=indexed[parent]['project'], member=parent,
                                 job_name=nodes[parent]['job_name'], **resolved)
    expected = copy.deepcopy(request['expectations'])
    discovery = None
    if producers:
        discovery = dict(schema=1, kind='nest_release_base_discovery', expectations=expected,
                         executor_job=request['executor_job'], producers=producers,
                         bindings=[dict(target=name, **edge) for edge in node['bindings']])
    selected_input = discovery or expected
    # Reserve the local node before input publication. A retry is a fresh CI job,
    # never a trigger API retry or reuse of an ambiguous old result directory.
    submitted = Path(env['CI_PROJECT_DIR']) / 'graph-node-input.json'
    with submitted.open('xb') as stream:
        stream.write(R['canonical'](selected_input))
        stream.flush()
        os.fsync(stream.fileno())
    route_env = dict(env, RELEASE_ROUTE='verify-inputs' if verifying else 'true', RELEASE_ROUTE_MEMBER=name,
                     RELEASE_ROUTE_EXECUTOR_PIPELINE=str(request['executor_job']['pipeline']),
                     RELEASE_ROUTE_EXECUTOR_JOB=str(request['executor_job']['job']))
    # Consume the authenticated Config-only tag here; the standalone route
    # remains tag-hostile and the downstream ref is still its own main.
    route_env.pop('CI_COMMIT_TAG', None)
    # The ordinary route sees no graph selection and never recursively schedules it.
    for key in KEYS:
        route_env.pop(key, None)
    if node['placement'] is not None:
        route_env['RELEASE_ROUTE_PLACEMENT'] = node['placement']
    def guard():
        # Called after ordinary discovery AND route acquisition, immediately
        # before publication. A graph-parent retry during result reads must not
        # escape the ordinary leaf edge's independent race checks.
        for parent in sorted(producers):
            again, observation = native_node(api, request, root_id, parent)
            require(observation == observations[parent] and all(again[k] == producers[parent][k] for k in again),
                    'predecessor changed before freeze')
        require(B['job'](api, 'nest/config', graph_pipeline, graph_job, source) == producer and api.get(path) == raw,
                'graph publication changed during acquisition')
        require(active_freezer(api, root_id, name, env, source) == active, 'active graph freezer changed')
        for pipeline_id, bridge_name, original in ((graph_pipeline, 'Run release graph', matches[0]),):
            rows = D['listing'](api, 'nest/config', pipeline_id, 'bridges')
            found = [b for b in rows if b['name'] == bridge_name]
            require(len(found) == 1, 'active graph bridge disappeared')
            graph_child(api, request, graph_pipeline, root_id, found[0])
            for key in ('id', 'status', 'allow_failure'):
                require(found[0][key] == original[key], 'active graph bridge changed')
            for key in ('id', 'sha', 'project_id'):
                require(found[0]['pipeline'][key] == original['pipeline'][key]
                        and found[0]['downstream_pipeline'][key] == original['downstream_pipeline'][key],
                        'active graph lineage changed')
    return I['publish'](submitted, route_env, discovery=discovery is not None, api=api, before_publication=guard)


class AcceptanceCheck:
    """Only local literals identify the current check; never render exception data."""
    phase = 'selection'
    reason = 'authentication'

    def compiler_bridge(self, api, graph_pipeline, root_id, source):
        self.reason = 'inventory'
        compiler = D['listing'](api, 'nest/config', graph_pipeline, 'bridges')
        routes = [b for b in compiler if b['name'] == 'Run release graph']
        self.reason = 'bridge_count'
        require(len(routes) == 1, 'missing or ambiguous graph bridge')
        bridge = routes[0]
        self.reason = 'bridge_status'
        require(bridge['status'] == 'running', 'graph bridge not running')
        self.reason = 'bridge_requiredness'
        require(bridge.get('allow_failure') is False, 'graph bridge not required')
        self.reason = 'bridge_identity'
        require(bridge['pipeline']['id'] == graph_pipeline and bridge['pipeline']['sha'] == source
                and bridge['downstream_pipeline']['id'] == root_id
                and bridge['downstream_pipeline']['sha'] == source
                and bridge['downstream_pipeline']['project_id'] == 3, 'unbound graph acceptance')
        return bridge


def accept_graph(env, api, check=None):
    """Verify leaf outputs too; a green bridge alone is not a release receipt."""
    check = check or AcceptanceCheck()
    check.reason = 'inputs'
    require(env.get('CI_PIPELINE_SOURCE') == 'parent_pipeline' and env.get('CI_JOB_NAME') == 'Accept release graph'
            and not any(env.get(k) for k in CONFLICTS + KEYS[:4]), 'invalid graph acceptance selection')
    source = I['identity'](env, Path(env.get('CI_PROJECT_DIR', '')))
    for key in ('RELEASE_GRAPH_INPUT_PIPELINE', 'RELEASE_GRAPH_INPUT_JOB', 'RELEASE_GRAPH_ROOT_PIPELINE'):
        R['match'](env.get(key), r'[1-9][0-9]{0,19}', 'acceptance resource')
    R['match'](env.get('RELEASE_GRAPH_INPUT_SHA256'), r'[0-9a-f]{64}', 'graph artifact digest')
    graph_pipeline, graph_job = int(env['RELEASE_GRAPH_INPUT_PIPELINE']), int(env['RELEASE_GRAPH_INPUT_JOB'])
    root_id = int(env['RELEASE_GRAPH_ROOT_PIPELINE'])
    require(root_id == int(env['CI_PIPELINE_ID']) and root_id != graph_pipeline, 'wrong acceptance pipeline')
    check.reason = 'active_job'
    active = active_job(api, root_id, ('Accept release graph',), env, source)
    check.reason = 'publication'
    producer = B['job'](api, 'nest/config', graph_pipeline, graph_job, source)
    require(producer['name'] == 'Compile release graph', 'wrong graph publication')
    path = B['prefix']('nest/config') + '/jobs/' + str(graph_job) + '/artifacts/release-graph/request.json'
    raw = api.get(path)
    require(hashlib.sha256(raw).hexdigest() == env['RELEASE_GRAPH_INPUT_SHA256'], 'graph bytes changed')
    request = B['decode'](raw)
    indexed, nodes, _, order = selection(request)
    require(request['expectations']['sources']['nest/config'] == source, 'wrong acceptance source')
    check.phase = 'compiler'
    bridge = check.compiler_bridge(api, graph_pipeline, root_id, source)
    check.reason = 'graph_child'
    expected = copy.deepcopy(request['expectations'])
    require(graph_child(api, request, graph_pipeline, root_id, bridge) == (env.get('CI_COMMIT_TAG') or 'main'),
            'wrong acceptance ref')
    outputs: dict[str, Any] = {}
    acquired = {}
    producers, observations = {}, {}
    check.phase = 'downstream'
    for name in order:
        check.reason = 'native_node'
        resolved, observations[name] = native_node(api, request, root_id, name)
        selector = dict(project=indexed[name]['project'], member=name, job_name=nodes[name]['job_name'], **resolved)
        producers[name] = selector
        check.reason = 'edge'
        actual, native = D['edge'](api, source, expected['sources'][selector['project']], selector)
        acquired[name] = dict(selector=actual, native=native)
        check.reason = 'result'
        original = B['artifact'](api, 'nest/config', actual['input_job'], 'release-inputs/expectations.json', actual['input_sha256'])
        result = B['decode'](B['result_bytes'](api, selector['project'], actual['job'], name, actual['result_sha256']))
        output = B['check_result'](original, result, actual)
        selected_member = copy.deepcopy(indexed[name])
        for edge in nodes[name]['bindings']:
            selected_member['bases'][edge['base']] = outputs[edge['producer']]['artifacts'][edge['artifact']]
        original_expected = copy.deepcopy(request['expectations'])
        original_expected['members'] = [selected_member if m['id'] == name else m for m in original_expected['members']]
        require(original == I['project_member'](original_expected, name) and output['member'] == selected_member
                and output['executor'] == expected['executor'], 'graph leaf escaped frozen inputs or dependency bases')
        outputs[name] = output
        expected['members'] = [selected_member if m['id'] == name else m for m in expected['members']]
    # Assemble all rebuilt outputs with the existing independent executor/result
    # rechecks. Reuse/defer/retire decisions remain explicit and unclaimed here.
    expected['members'] = [m for m in expected['members'] if m['id'] in nodes]
    for consumer in expected['consumers']:
        consumer['members'] = [m for m in consumer['members'] if m in nodes]
        if not consumer['members'] and consumer['decision'] == 'reuse':
            consumer['decision'] = 'defer'
    check.phase = 'revalidation'
    check.reason = 'assembly'
    assembled = A['assemble'](dict(schema=1, kind='nest_release_assembly', expectations=expected,
                                 executor_job=request['executor_job'], producers=producers), api)
    # Assembly independently reacquires each leaf, but must not silently replace
    # the bytes or inner native edge used above to reconstruct descendant bases.
    # Two internally consistent observations are not one consistent graph.
    assembled_outputs = {row['member']['id']: row for row in assembled['manifest']['candidate']['outputs']}
    require(assembled['members'] == acquired and assembled_outputs == outputs,
            'graph member changed before assembly')
    for name in order:
        check.reason = 'native_node'
        _, observation = native_node(api, request, root_id, name)
        require(observation == observations[name], 'graph lineage changed during acceptance')
    check.reason = 'publication'
    require(B['job'](api, 'nest/config', graph_pipeline, graph_job, source) == producer and api.get(path) == raw,
            'graph publication changed during acceptance')
    fresh = check.compiler_bridge(api, graph_pipeline, root_id, source)
    check.reason = 'graph_child'
    graph_child(api, request, graph_pipeline, root_id, fresh)
    check.reason = 'bridge_identity'
    for key in ('id', 'status', 'allow_failure'):
        require(fresh[key] == bridge[key], 'graph compiler bridge changed')
    for key in ('id', 'sha', 'project_id'):
        require(fresh['pipeline'][key] == bridge['pipeline'][key]
                and fresh['downstream_pipeline'][key] == bridge['downstream_pipeline'][key],
                'graph compiler lineage changed')
    check.reason = 'active_job'
    require(active_job(api, root_id, ('Accept release graph',), env, source) == active,
            'active graph acceptance job changed')
    check.phase = 'publication'
    check.reason = 'receipt'
    receipt = dict(schema=1, kind='nest_release_graph_acceptance', graph_sha256=hashlib.sha256(raw).hexdigest(),
                   graph_pipeline=root_id, acceptance_job=active['id'], inputs=request, rebuilt=assembled,
                   unbuilt_decisions=[c for c in request['expectations']['consumers'] if c['decision'] != 'rebuild'],
                   resource_verification='successful_native_jobs_and_exact_artifact_bytes_only',
                   image_compatibility_verification='not_performed', promotion_authorized=False)
    publish(Path(env['CI_PROJECT_DIR']) / 'release-graph-acceptance', {'receipt.json': R['canonical'](receipt)})
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ci', action='store_true')
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--check-selection', action='store_true')
    choice.add_argument('--compile', action='store_true')
    choice.add_argument('--freeze-node', action='store_true')
    choice.add_argument('--accept', action='store_true')
    args = parser.parse_args()
    check = AcceptanceCheck()
    try:
        api = GitLab()
        if args.ci and not (args.compile or args.check_selection):
            authenticate(api, os.environ, os.environ['CI_COMMIT_SHA'])
        if args.check_selection:
            mode = selected(os.environ)
            require(mode is not None, 'no graph selected')
            request = R['load'](os.environ['RELEASE_GRAPH_FILE']) if mode == 'compile' else None
            if isinstance(request, dict) and request.get('kind') == GATEWAY_KIND:
                gateway_selection(request, os.environ, api if args.ci else None, 'Check release graph selection')
            elif args.ci:
                authenticate(api, os.environ, os.environ['CI_COMMIT_SHA'])
        elif args.compile:
            compile_graph(R['load'](os.environ['RELEASE_GRAPH_FILE']), os.environ, api if args.ci else None)
            print('Release graph retained; native CI executes only the explicitly selected build path')
        elif args.accept:
            accept_graph(os.environ, GitLab(), check)
        else:
            freeze_node(os.environ, GitLab())
        print('Release graph selection or artifact readback passed; no host operation performed')
        return 0
    except Exception as error:
        if args.accept:
            print(json.dumps(dict(schema=1, kind='nest_release_graph_acceptance_failure',
                                  phase=check.phase, reason=check.reason), sort_keys=True), file=sys.stderr)
            return 1
        if not isinstance(error, (OSError, ValueError, KeyError, TypeError, RecursionError, StopIteration, subprocess.SubprocessError)):
            raise
        print('Release graph refused or failed', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
