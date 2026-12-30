#!/usr/bin/env python3
"""Synthetic disconnected inventory; no GitLab or registry access."""

import copy
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/nest-release-os-inventory.py'
G = runpy.run_path(str(ROOT / 'scripts/nest-release-graph.py'))
F = runpy.run_path(str(Path(__file__).with_name('nest_release_bind_test.py')))
R = G['R']
image = F['MANIFEST']['image']

# qualification-38 member names only. All pins and observations are synthetic.
TARGETS = {
    'arm1176': 'raspberrypi-server',
    'cortex-a8': 'beagleboneblack-server',
    'cortex-a72': 'rock4-server rock5-server raspberrypi5-workstation vmware-fusion-workstation',
    'haswell': 'wellsburg-server wellsburg-workstation',
    'zen5': 'strix-halo-server strix-halo-mobile',
    'sifive-u74': 'milkv-mars-server',
    'thead-c920': 'milkv-pioneer-server',
}


def fixture():
    sources = {'nest/' + key: format(i, '040x') for i, key in enumerate(
        'config overlay gentoo/portage gentoo/haskell stage0 stage1 stage2'.split(), 1)}
    freeze: dict[str, Any] = dict(schema=1, kind='nest_os_selection', release='synthetic', sources=sources, graphs=[])
    receipts = []
    artifacts = {}
    parts = [(cpu, stage) for cpu in TARGETS for stage in ('bases', 'platforms')]
    for i, (cpu, partition) in enumerate(parts):
        arch = G['B']['CPUS'][cpu]
        number = ['cortex-a53', 'haswell', 'sifive-u74'].index(arch)
        expected: dict[str, Any] = dict(schema=2, kind='nest_release_expectations', release='synthetic', sources=sources,
                        executor=dict(source=sources['nest/config'], image=image(900 + number)),
                        members=[], consumers=[])
        executor = F['receipt'](expected, arch)
        executor.update(job=901 + number, pipeline=800 + number)
        graph: dict[str, Any] = dict(schema=1, kind='nest_release_graph', expectations=expected,
                     executor_job=dict(job=executor['job'], pipeline=executor['pipeline']), nodes=[])
        outputs = []
        observations = {}

        def add(stage, target, variant, bases, bindings):
            name = stage + '-' + target + ('' if stage == 'stage0' else '-' + variant)
            policy = dict(kernel='test', modules_abi='test', firmware='test', bootloader='test')
            member: dict[str, Any] = dict(id=name, stage=stage, project='nest/' + stage, cpu=cpu, variant=variant,
                          platform=target if stage == 'stage2' else None, host=None, identity_root=None,
                          compatibility=policy if stage == 'stage2' else {}, mode='fresh', bases=bases)
            expected['members'].append(copy.deepcopy(member))
            graph['nodes'].append(dict(member=name, job_name='Candidate ' + target + '-' + variant,
                                       bindings=bindings, placement=None))
            for edge in bindings:
                bases[edge['base']] = artifacts[edge['producer']][edge['artifact']]
            job = 1000 + len(artifacts)
            artifacts[name] = (dict(image=image(job)) if stage == 'stage2' else
                               dict(normal=image(job), debug=image(job + 100)))
            producer = dict(project=member['project'], pipeline=job + 200, job=job, sha=sources[member['project']])
            outputs.append(dict(member=member, artifacts=artifacts[name], producer=producer, executor=expected['executor']))
            selector = dict(member=name, project=member['project'], pipeline=producer['pipeline'], job=job,
                            input_pipeline=500 + i, input_job=job + 400, input_sha256='a'*64, result_sha256='b'*64)
            observations[name] = dict(selector=selector, native=dict(
                root=dict(id=job+500, project_id=3, sha=sources['nest/config'], status='success',
                          source='parent_pipeline', ref='main'),
                bridge=dict(id=job+600, name='Build frozen member', downstream=dict(
                    id=producer['pipeline'], project_id=10, sha=producer['sha'], ref='main',
                    status='success', source='pipeline')),
                jobs=[dict(id=job, name=graph['nodes'][-1]['job_name'])],
                input_job=dict(project='nest/config', source=sources['nest/config'], pipeline=500+i,
                               job=job+400, name='Freeze release inputs ' + name, archive_size=99),
                member_job=dict(project=member['project'], pipeline=producer['pipeline'], job=job,
                                source=producer['sha'], name=graph['nodes'][-1]['job_name'], archive_size=100)))

        if partition == 'bases':
            add('stage0', cpu, 'server', dict(image=image(i)), [])
            for variant in sorted({t.rsplit('-', 1)[1] for t in TARGETS[cpu].split()}):
                add('stage1', cpu, variant, dict(normal=image(80), debug=image(81)),
                [dict(base=k, artifact=k, producer='stage0-' + cpu) for k in ('normal', 'debug')])
        if partition == 'platforms':
            for target in TARGETS[cpu].split():
                platform, variant = target.rsplit('-', 1)
                add('stage2', platform, variant, dict(image=artifacts['stage1-' + cpu + '-' + variant]['debug']), [])
        for project in sorted(R['TOOL_CONSUMERS'] | {m['project'] for m in expected['members']}):
            ids = [m['id'] for m in expected['members'] if m['project'] == project]
            expected['consumers'].append(dict(project=project, members=ids, reason='fixture',
                                              decision='rebuild' if ids else 'defer'))
        G['selection'](graph)
        freeze['graphs'].append(dict(request=graph, executor_receipt=executor))
        final = copy.deepcopy(expected)
        final['members'] = [o['member'] for o in outputs]
        candidate = dict(schema=1, kind='nest_release_candidate', release='synthetic',
                         expectations_digest=R['digest'](final), outputs=outputs)
        flags = dict(schema=1, resource_verification='successful_native_jobs_and_exact_artifact_bytes_only',
                     image_compatibility_verification='not_performed', promotion_authorized=False)
        job = dict(graph['executor_job'], name='Build ' + arch, source=executor['sha'], project='nest/config', archive_size=1)
        rebuilt = dict(kind='nest_release_assembled_candidate', manifest=R['validate'](final, candidate),
                       executor=dict(job=job, receipt_digest=R['digest'](executor)), members=observations, **flags)
        receipts.append(dict(kind='nest_release_graph_acceptance', inputs=graph, graph_pipeline=500+i,
                             acceptance_job=600+i, graph_sha256=R['digest'](graph)[7:], rebuilt=rebuilt,
                             unbuilt_decisions=[c for c in expected['consumers'] if not c['members']], **flags))
    return freeze, copy.deepcopy(receipts)


class InventoryTest(unittest.TestCase):
    def setUp(self):
        self.freeze, self.receipts = fixture()
        self.inventory = runpy.run_path(str(SCRIPT))

    def reject(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            self.inventory['join'](self.freeze, self.receipts)

    def test_real_native_acceptance_shape(self):
        fixture_module = runpy.run_path(str(Path(__file__).with_name('nest_release_graph_test.py')))
        case = fixture_module['GraphTest']()
        self.addCleanup(case.doCleanups)
        case.setUp()
        receipt = fixture_module['G']['accept_graph'](case.completed(), case.api)
        part = dict(request=case.request, executor_receipt=case.api.executor)
        arch, outputs = self.inventory['check_graph'](part, receipt)
        self.assertEqual(arch, 'haswell')
        self.assertEqual(set(outputs), {'stage0', 'stage1'})

    def test_wrong_route_ref(self):
        self.receipts[0]['rebuilt']['members']['stage0-arm1176']['native']['root']['ref'] = 'unrelated'
        self.reject('wrong native edge')

    def test_missing_acceptance(self):
        self.receipts.pop()
        self.reject('missing graph acceptance')

    def test_wrong_source(self):
        for project in self.freeze['sources']:
            with self.subTest(project=project):
                self.freeze['sources'] = dict(self.freeze['sources'], **{project: 'f'*40})
                self.reject('mixed sources')
                self.freeze['sources'] = self.freeze['graphs'][0]['request']['expectations']['sources']

    def test_mixed_release(self):
        self.freeze['graphs'][-1]['request']['expectations']['release'] = 'different'
        self.reject('mixed release')

    def test_executor_substitution(self):
        self.receipts[-1]['rebuilt']['executor'] = self.receipts[0]['rebuilt']['executor']
        self.reject('executor substitution')

    def test_executor_module_change(self):
        self.freeze['graphs'][0]['executor_receipt']['inputs']['modules'][1]['content_digest'] = 'sha256:' + 'e'*64
        self.reject('executor substitution')

    def test_shared_arm_executor_provenance(self):
        # Keep both ARM64 partitions consistent with each other, but not ARM32.
        for change in ('job and pipeline', 'module digest'):
            with self.subTest(change=change):
                self.freeze, self.receipts = fixture()
                for part, receipt in zip(self.freeze['graphs'], self.receipts):
                    graph = part['request']
                    if graph['expectations']['members'][0]['cpu'] != 'cortex-a72':
                        continue
                    executor = part['executor_receipt']
                    observed = receipt['rebuilt']['executor']
                    if change == 'job and pipeline':
                        graph['executor_job'].update(job=950, pipeline=850)
                        executor.update(graph['executor_job'])
                        observed['job'].update(graph['executor_job'])
                        receipt.update(inputs=graph, graph_sha256=R['digest'](graph)[7:])
                    else:
                        executor['inputs']['modules'][1]['content_digest'] = 'sha256:' + 'e'*64
                    observed['receipt_digest'] = R['digest'](executor)
                    self.assertEqual(self.inventory['check_graph'](part, receipt)[0], 'cortex-a53')
                self.reject('conflicting executor receipts for cortex-a53')

    def test_missing_member_even_if_omitted_from_selection(self):
        self.freeze['graphs'].pop()
        self.receipts.pop()
        self.reject('incomplete or extra')

    def test_duplicate_acceptance(self):
        self.receipts.append(self.receipts[0])
        self.reject('duplicate graph')

    def test_duplicate_member_in_distinct_graph(self):
        part = copy.deepcopy(self.freeze['graphs'][0])
        part['request']['snapshot'] = dict(pipeline=10, job=11)
        self.freeze['graphs'].append(part)
        receipt = copy.deepcopy(self.receipts[0])
        receipt.update(inputs=part['request'], graph_sha256=R['digest'](part['request'])[7:],
                       graph_pipeline=12, acceptance_job=13)
        for row in receipt['rebuilt']['members'].values():
            row['selector']['input_pipeline'] = 12
            row['native']['input_job']['pipeline'] = 12
            row['native']['root']['ref'] = G['graph_ref'](part['request'])
        self.receipts.append(receipt)
        self.reject('duplicate OS member')

    def test_cross_partition_wrong_debug_even_with_consistent_manifest(self):
        graph = self.freeze['graphs'][1]['request']
        receipt = self.receipts[1]
        manifest = receipt['rebuilt']['manifest']
        normal = self.receipts[0]['rebuilt']['manifest']['candidate']['outputs'][1]['artifacts']['normal']
        graph['expectations']['members'][0]['bases']['image'] = normal
        receipt.update(inputs=graph, graph_sha256=R['digest'](graph)[7:])
        manifest['expectations']['members'][0]['bases']['image'] = normal
        manifest['candidate']['outputs'][0]['member']['bases']['image'] = normal
        manifest['candidate']['expectations_digest'] = R['digest'](manifest['expectations'])
        self.reject('wrong predecessor artifact')

    def test_wrong_stage0_debug(self):
        self.receipts[0]['rebuilt']['manifest']['candidate']['outputs'][0]['artifacts']['debug'] = image(888)
        self.reject('changed inputs/matrix')

    def test_cortex_a53_os_not_shared_executor(self):
        graph = self.freeze['graphs'][0]['request']
        receipt = self.receipts[0]
        manifest = receipt['rebuilt']['manifest']
        for expected in (graph['expectations'], manifest['expectations']):
            for member in expected['members']:
                member['cpu'] = 'cortex-a53'
        for output in manifest['candidate']['outputs']:
            output['member']['cpu'] = 'cortex-a53'
        receipt.update(inputs=graph, graph_sha256=R['digest'](graph)[7:])
        manifest['candidate']['expectations_digest'] = R['digest'](manifest['expectations'])
        self.reject('outside OS scope')

    def test_wrong_input_job_source(self):
        self.receipts[0]['rebuilt']['members']['stage0-arm1176']['native']['input_job']['source'] = 'e'*40
        self.reject('wrong native input')

    def test_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            args = []
            for i, data in enumerate([self.freeze, *reversed(self.receipts)]):
                path = Path(tmp) / str(i)
                path.write_bytes(R['canonical'](data))
                args.append(str(path))
            proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(len(result['outputs']), 29)
            self.assertEqual(len(result['graphs']), 14)
            self.assertFalse(result['promotion_authorized'])
            self.assertEqual(result['graphs'][0]['architecture'], 'cortex-a53')


if __name__ == '__main__':
    unittest.main()