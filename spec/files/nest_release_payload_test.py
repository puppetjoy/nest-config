#!/usr/bin/env python3
"""Disconnected metadata only. No archives, private inputs or live jobs."""

import copy
import hashlib
from pathlib import Path
import runpy
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/nest-release-payload.py'
FIX = runpy.run_path(str(Path(__file__).with_name('nest_release_bind_test.py')))
R = FIX['R']


def sha(row):
    return hashlib.sha256(R['canonical'](row)).hexdigest()


class PayloadTest(unittest.TestCase):
    def setUp(self):
        self.api = runpy.run_path(str(SCRIPT))
        expected, candidate = FIX['MANIFEST']['fixture']()
        base = expected['members'][2]
        expected['members'] = [base]
        for consumer in expected['consumers']:
            if consumer['project'] != 'nest/stage2':
                consumer.update(decision='defer', members=[])
        base['compatibility']['kernel'] = '6.18.56'
        output = candidate['outputs'][2]
        output['member'] = copy.deepcopy(base)
        result = dict(schema=1, kind='nest_release_member_result', release=expected['release'],
                      expectations_digest=R['digest'](expected), executor_receipt=FIX['receipt'](expected), output=output)
        target = dict(host='fixture-host', cpu='haswell', platform='wellsburg', variant='server',
                      compatibility=copy.deepcopy(base['compatibility']), identity_policy_sha256='a' * 64,
                      ca_pem_sha256='b' * 64, executor=dict(source='c' * 40, image=FIX['MANIFEST']['image'](80)),
                      predecessor=dict(member=base['id'], image=output['artifacts']['image'], result_sha256=sha(result)))
        self.inputs: dict[str, Any] = dict(host='fixture-host', target=target, expected=expected, result=result)

    def test_construct(self):
        member = self.api['construct'](**self.inputs)
        self.assertEqual(member, dict(self.inputs['target'], kind='nest-stage3-payload-v1', release='fixture-only',
                                      sources=self.inputs['expected']['sources']))

    def test_strict_target(self):
        for key, value in [('identity_policy_sha256', 'A' * 64), ('ca_pem_sha256', '0' * 63),
                           ('identity_root', None), ('identity_reference', 'sentinel'), ('token', 'sentinel'),
                           ('platform', 'other'), ('host', 'other'), ('executor', self.inputs['expected']['executor'])]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.api['construct'](**dict(self.inputs, target=dict(self.inputs['target'], **{key: value})))
        for name in ('/path', '12345678-1234-4123-8123-123456789abc'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.api['construct'](**dict(self.inputs, host=name, target=dict(self.inputs['target'], host=name)))

    def test_malformed_predecessor(self):
        result = self.inputs['result']
        for row in ({}, dict(result, executor_receipt=None), dict(result, output={})):
            self.inputs['target']['predecessor']['result_sha256'] = sha(row)
            with self.subTest(keys=list(row)), self.assertRaises(ValueError):
                self.api['construct'](**dict(self.inputs, result=row))

    def test_predecessor(self):
        for key, value in [('member', 'stage1'), ('result_sha256', 'd' * 64), ('image', FIX['MANIFEST']['image'](81))]:
            inputs = copy.deepcopy(self.inputs)
            inputs['target']['predecessor'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.api['construct'](**inputs)
        self.inputs['expected']['sources']['nest/overlay'] = 'f' * 40
        with self.assertRaises(ValueError):
            self.api['construct'](**self.inputs)

    def test_arm_executor_is_not_an_os_target(self):
        expected, result, target = (self.inputs[k] for k in ('expected', 'result', 'target'))
        result['executor_receipt']['cpu'] = 'cortex-a53'
        for cpu in ('cortex-a72', 'cortex-a53'):
            for row in (target, expected['members'][0], result['output']['member']):
                row.update(cpu=cpu, platform='rock4' if cpu == 'cortex-a72' else 'radxazero')
            result['expectations_digest'] = R['digest'](expected)
            target['predecessor']['result_sha256'] = sha(result)
            if cpu == 'cortex-a72':
                self.assertEqual(self.api['construct'](**self.inputs)['cpu'], cpu)
            else:
                with self.assertRaisesRegex(ValueError, 'deferred'):
                    self.api['construct'](**self.inputs)


    def output(self):
        member = self.api['construct'](**self.inputs)
        return dict(member=member, producer=dict(project='nest/stage3', sha=member['sources']['nest/stage3'],
                                                 pipeline=31, job=32), archive_sha256='d' * 64)

    def test_admit(self):
        output = self.output()
        records = {('fixture-only', 'fixture-host'): R['canonical'](output)}
        admitted = self.api['admit'](**self.inputs, output=output, archive_sha256='d' * 64,
                                     trusted_lookup=lambda release, host: records[release, host])
        self.assertEqual(admitted, output)
        output['member'].clear()
        self.assertTrue(admitted['member'])

    def test_requires_independent_authenticated_record(self):
        output = self.output()
        for response in (None, True, sha(output), R['canonical'](dict(output, archive_sha256='f' * 64)),
                         R['canonical'](dict(output, producer=dict(output['producer'], job=33)))):
            with self.subTest(response=type(response)), self.assertRaisesRegex(ValueError, 'provenance'):
                self.api['admit'](**self.inputs, output=output, archive_sha256='d' * 64,
                                  trusted_lookup=lambda *_: response)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            self.api['admit'](**self.inputs, output=output, archive_sha256='d' * 64)
        with self.assertRaisesRegex(ValueError, 'archive'):
            self.api['admit'](**self.inputs, output=output, archive_sha256='e' * 64,
                              trusted_lookup=lambda *_: R['canonical'](output))

    def test_refuse_before_lookup(self):
        def unexpected(*_):
            self.fail('invalid output reached provenance lookup')

        output = self.output()
        member = output['member']
        variants = [dict(output, verified=True), dict(output, producer=dict(output['producer'], job=True)),
                    dict(output, producer=dict(output['producer'], sha='0' * 40)),
                    FIX['MANIFEST']['fixture']()[1]['outputs'][3]]
        for key, value in [('kind', 'nest_release_member_result'), ('host', 'other'), ('identity_root', '/path'),
                           ('identity_reference', None), ('private_key', 'sentinel'), ('ca_pem_sha256', 'e' * 64),
                           ('identity_policy_sha256', 'f' * 64), ('sources', dict(member['sources'], token='sentinel')),
                           ('compatibility', dict(member['compatibility'], kernel='6.18.57')),
                           ('predecessor', dict(member['predecessor'], image=FIX['MANIFEST']['image'](82)))]:
            variants.append(dict(output, member=dict(member, **{key: value})))
        for index, variant in enumerate(variants):
            with self.subTest(index=index), self.assertRaises(ValueError):
                self.api['admit'](**self.inputs, output=variant, archive_sha256='d' * 64, trusted_lookup=unexpected)


if __name__ == '__main__':
    unittest.main()
