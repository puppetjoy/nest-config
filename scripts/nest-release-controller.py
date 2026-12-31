"""Disconnected preflight only. Import from a trusted installation, never a checkout.

Policy is protected caller state, NOT a job parameter or part of the evidence.
No policy loader, signing service, launch, build, publication or promotion here.
"""
import ctypes as c
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import runpy

PAYLOAD = runpy.run_path(str(Path(__file__).with_name('nest-release-payload.py')))
R = PAYLOAD['R']
require, canonical, match = R['require'], R['canonical'], R['match']


@dataclass(frozen=True)
class Policy:
    observer: bytes  # independently provisioned Ed25519 public key
    inventory: str
    inputs: str
    worker: str
    public_inputs: str
    source: str  # protected Config main, separate from historical OS sources
    image: str
    controller: str
    graph: str  # canonical published graph.yml, not inventory graph_sha256
    build_pipeline: int
    build_job: int
    compiler: int
    publication: int
    bridge: int
    child: int
    job: int
    scratch: int


def pin(raw):
    return hashlib.sha256(raw).hexdigest()


def expected_observation(p, inputs, inventory):
    """Exact normalized independent observer statement; not evidence by itself."""
    name = 'Freeze release inputs stage3-' + inputs['host']
    root = dict(project_id=3, project='nest/config', sha=p.source, ref='main',
                protected=True, tag=False, status='running')
    parent = dict(root, id=p.compiler, source='api')
    child = dict(root, id=p.child, source='parent_pipeline')
    build = dict(root, status='success', source='push', pipeline=p.build_pipeline,
                 job=p.build_job, name='Build public controller', image=p.image,
                 controller_sha256=p.controller, worker_sha256=p.worker)
    leaf = check_leaf(inventory, inputs['target']['predecessor']['member'], inputs['result']['output'],
                      inputs['expected']['release'], inputs['expected']['sources'])
    request = dict(kind='nest-public-controller-request-v1', inventory_sha256=p.inventory,
                   predecessor=leaf,
                   inputs_sha256=p.inputs, public_inputs_sha256=p.public_inputs,
                   worker_sha256=p.worker, scratch_bytes=p.scratch)
    request_pin = pin(canonical(request))
    publication = dict(kind='nest_release_graph_publication', schema=1, source=p.source,
                       pipeline=p.compiler, job=p.publication, graph_sha256=p.graph, nodes=1,
                       request_sha256=request_pin, execution='not_started', promotion_authorized=False)
    compiler = dict(name='Compile release graph', id=p.publication, pipeline=p.compiler,
                    sha=p.source, status='success', allow_failure=False, receipt=publication)
    edge = dict(name='Run release graph', id=p.bridge, pipeline=parent, downstream_pipeline=child,
                status='running', allow_failure=False, artifact='release-graph/graph.yml',
                artifact_job=p.publication, graph_sha256=p.graph)
    current = dict(name=name, id=p.job, pipeline=child, status='running', runner_id=126,
                   allow_failure=False, tags=['builder', 'zen5'], image=p.image,
                   resolved_image=p.image, stage='Candidates', checkout=False,
                   inherit={'variables': False}, controller_sha256=p.controller,
                   argv=['/usr/bin/python3', '-ISB', '/opt/nest/controller.py'],
                   hooks=[], services=[], extra_code=[], variables={
                       'RELEASE_GRAPH_INPUT_PIPELINE': str(p.compiler),
                       'RELEASE_GRAPH_INPUT_JOB': str(p.publication),
                       'RELEASE_GRAPH_INPUT_SHA256': request_pin,
                       'RELEASE_GRAPH_ROOT_PIPELINE': str(p.child),
                       'RELEASE_GRAPH_MEMBER': 'stage3-' + inputs['host']})
    # One disconnected continuation per accepted leaf/host. No legacy route child.
    variables = dict(current['variables'], RELEASE_GRAPH_ROOT_PIPELINE='$CI_PIPELINE_ID',
                     GIT_STRATEGY='none')
    graph = {
        'workflow': {'rules': [{'if': '$CI_PIPELINE_SOURCE == "parent_pipeline"'}, {'when': 'never'}],
                     'auto_cancel': {'on_new_commit': 'none'}},
        'stages': ['Candidates'],
        name: dict(stage='Candidates', needs=[], allow_failure=False, inherit={'variables': False},
                   image=p.image, tags=['builder', 'zen5'], variables=variables,
                   script=[' '.join(current['argv'])]),
    }
    worker = dict(image=p.image, executable_sha256=p.worker,
                  argv=['/usr/bin/python3', '-ISB', '/opt/nest/stage3-payload-worker.py'],
                  network='none', mounts=[], sockets=[], credentials=[], devices=[],
                  capabilities=[], privileged=False, no_new_privileges=True, uid=65534,
                  namespaces='private', root_readonly=True, env={'LC_ALL': 'C'},
                  fds=['null', 'archive-pipe', 'diagnostic-pipe'],
                  scratch=dict(kind='fresh-private', hard_limit_bytes=p.scratch,
                               public_inputs_sha256=p.public_inputs))
    return dict(kind='nest-controller-preflight-v1', request=request, compiler=compiler,
                graph=graph, image_build=build, bridges=[edge], jobs=[current], bearer_job=p.job, worker=worker)


def check_image(inv, image):
    match(image, R['IMAGE'], 'immutable controller image')
    digest = image.split('@')[1]
    for output in inv['outputs'].values():
        for old in [output['executor']['image'], *output['artifacts'].values()]:
            require(digest != old.split('@')[1], 'legacy executor or OS image')


def check_leaf(inv, name, output, release, sources):
    require(inv['kind'] == 'nest_os_inventory' and type(inv['schema']) is int and inv['schema'] == 1
            and inv['promotion_authorized'] is False and inv['release'] == release
            and inv['sources'] == sources, 'wrong retained scope')
    require(output['member']['stage'] == 'stage2' and output['member']['id'] == name
            and canonical(inv['outputs'].get(name)) == canonical(output), 'wrong accepted output')
    edges = [g for g in inv['graphs'] for member in g['members'] if member == name]
    require(len(edges) == 1, 'missing or ambiguous predecessor graph')
    match(edges[0]['graph_sha256'], PAYLOAD['PIN'], 'accepted request digest')
    match(edges[0]['acceptance_digest'], R['DIGEST'], 'acceptance digest')
    for key in ('graph_pipeline', 'acceptance_job'):
        require(type(edges[0][key]) is int and edges[0][key] > 0, 'bad acceptance identity')
    return dict(member=name, graph_pipeline=edges[0]['graph_pipeline'],
                request_sha256=edges[0]['graph_sha256'], acceptance_digest=edges[0]['acceptance_digest'],
                acceptance_job=edges[0]['acceptance_job'], producer=output['producer'])


def validate(p, data, inv, worker):
    require(type(worker) is bytes and pin(worker) == p.worker and worker
            and pin(canonical(data)) == p.inputs and pin(canonical(inv)) == p.inventory,
            'input, inventory or worker pin mismatch')
    for digest in (p.public_inputs, p.controller, p.graph):
        match(digest, PAYLOAD['PIN'], 'protected digest')
    match(p.source, R['SHA'], 'protected source')
    require(type(p.scratch) is int and 0 < p.scratch < 2**63, 'invalid scratch bound')
    for group in ((p.build_pipeline, p.compiler, p.child), (p.build_job, p.publication, p.bridge, p.job)):
        require(all(type(n) is int and n > 0 for n in group) and len(set(group)) == len(group),
                'invalid native identifiers')
    check_image(inv, p.image)
    require(data['target']['executor'] == dict(source=p.source, image=p.image), 'wrong public executor')
    expected = data['expected']
    require(p.image.split('@')[1] != expected['executor']['image'].split('@')[1], 'legacy receipt')
    check_leaf(inv, data['target']['predecessor']['member'], data['result']['output'],
               expected['release'], expected['sources'])


def verify(key, raw, signature):
    require(type(key) is bytes and len(key) == 32, 'invalid observer key')
    require(type(signature) is bytes and len(signature) == 64, 'invalid observer signature')
    sodium = c.CDLL('libsodium.so')
    check = sodium.crypto_sign_ed25519_verify_detached
    check.argtypes = (c.c_char_p, c.c_char_p, c.c_ulonglong, c.c_char_p)
    check.restype = c.c_int
    require(sodium.sodium_init() >= 0 and check(signature, raw, len(raw), key) == 0,
            'independent observer required')


def construct(policy, *, inputs, inventory, worker, observation, signature):
    """Only return the original public member; no ticket or executable authority."""
    require(type(policy) is Policy, 'missing protected policy')
    require(type(observation) is bytes, 'expected canonical signed statement')
    verify(policy.observer, observation, signature)
    snapshot = json.loads(canonical(inputs))
    retained = json.loads(canonical(inventory))
    try:
        validate(policy, snapshot, retained, worker)
    except (KeyError, TypeError, AttributeError, IndexError):
        raise ValueError('malformed admission inputs') from None
    expected = expected_observation(policy, snapshot, retained)
    require(pin(canonical(expected['graph'])) == policy.graph, 'wrong published graph')
    require(observation == canonical(expected),
            'controller observation mismatch')
    return PAYLOAD['construct'](**snapshot)
