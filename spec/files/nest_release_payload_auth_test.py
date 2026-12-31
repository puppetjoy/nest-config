#!/usr/bin/env python3
"""Offline authority, native observer and sealed generation fixtures only."""
import ctypes as c
import hashlib
from pathlib import Path
import runpy
import unittest

FIX = runpy.run_path(str(Path(__file__).with_name('nest_release_payload_test.py')))
canonical = FIX['R']['canonical']
SCRIPT = FIX['SCRIPT'].with_name('nest-release-payload-auth.py')


def pin(data):
    return hashlib.sha256(data).hexdigest()


def authority():
    sodium = c.CDLL('libsodium.so')
    if sodium.sodium_init() < 0:
        raise RuntimeError('libsodium initialization failed')
    public, secret = c.create_string_buffer(32), c.create_string_buffer(64)
    if sodium.crypto_sign_ed25519_keypair(public, secret) != 0:
        raise RuntimeError('key generation failed')

    def sign(message):
        signature = c.create_string_buffer(64)
        if sodium.crypto_sign_ed25519_detached(signature, None, message, c.c_ulonglong(len(message)), secret) != 0:
            raise RuntimeError('signing failed')
        return signature.raw

    return public.raw, sign


class AuthTest(unittest.TestCase):
    def setUp(self):
        fixture = FIX['PayloadTest']()
        fixture.setUp()
        self.contract = fixture.api
        self.inputs = fixture.inputs
        self.output = fixture.output()
        self.archive = b'offline archive bytes'
        self.output['archive_sha256'] = pin(self.archive)
        self.lineage = {name + '_sha256': pin(name.encode()) for name in
                        ('base_layers', 'toolchain', 'caches', 'public_inputs', 'runner')}
        self.native = dict(kind='nest-native-production-v1', output=self.output, lineage=self.lineage)
        self.generation = dict(pool_guid='42', dataset_guid='73', creation_txg='91',
                               content_digest='sha256:' + pin(b'sealed content'), readonly=True)
        self.seal = dict(kind='nest-payload-seal-v1', release='fixture-only', host='fixture-host',
                         archive_sha256=pin(self.archive), generation=self.generation)
        public, self.sign = authority()
        self.args = dict(inputs=self.inputs, lineage=self.lineage, archive=self.archive, observed=self.generation,
                         native=canonical(self.native), native_sha256=FIX['sha'](self.native),
                         seal=canonical(self.seal), seal_sha256=FIX['sha'](self.seal),
                         public_key=public, authority_sha256=pin(public))

        self.api = runpy.run_path(str(SCRIPT))
        self.message = self.api['statement'](**self.args)
        self.signature = self.sign(self.message)

    def lookup(self, **changes):
        return self.api['trusted_lookup'](**dict(self.args, signature=self.signature, **changes))

    def refuse_statement(self, **changes):
        with self.assertRaises(ValueError):
            self.api['statement'](**dict(self.args, **changes))

    def test_authority(self):
        other, sign = authority()
        for changes in (dict(public_key=other, signature=sign(self.message)),
                        dict(signature=sign(self.message)), dict(signature=self.sign(canonical(self.output))),
                        dict(signature=b''), dict(signature=True), dict(signature=self.signature + b'x')):
            with self.subTest(keys=list(changes)), self.assertRaises(ValueError):
                self.api['trusted_lookup'](**dict(self.args, **changes))
        replacement = self.api['statement'](**dict(self.args, public_key=other, authority_sha256=pin(other)))
        with self.assertRaisesRegex(ValueError, 'authority pin'):
            self.api['trusted_lookup'](**dict(self.args, public_key=other, signature=sign(replacement)))
        self.refuse_statement(public_key=other)
        self.refuse_statement(authority_sha256=pin(other))

    def test_replay_and_candidate_substitution(self):
        lookup = self.lookup()
        for key in [('other', 'fixture-host'), ('fixture-only', 'other')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                lookup(*key)
        self.output['producer']['job'] += 1
        with self.assertRaisesRegex(ValueError, 'provenance'):
            self.contract['admit'](**self.inputs, output=self.output, archive_sha256=pin(self.archive),
                                   trusted_lookup=lookup)
        self.refuse_statement(native=canonical(self.native))
        with self.assertRaisesRegex(ValueError, 'signature'):
            self.lookup(native=canonical(self.native), native_sha256=FIX['sha'](self.native))

    def test_lineage(self):
        for field in self.lineage:
            for replacement in ('A' * 64, None, True, '0' * 63, 'f' * 64):
                changed = dict(self.lineage, **{field: replacement})
                raw = canonical(dict(self.native, lineage=changed))
                with self.subTest(field=field, replacement=replacement):
                    self.refuse_statement(lineage=changed)
                    self.refuse_statement(native=raw, native_sha256=pin(raw))
                    if replacement != 'f' * 64:
                        self.refuse_statement(native=raw, native_sha256=pin(raw), lineage=changed)
                    else:
                        with self.assertRaisesRegex(ValueError, 'signature'):
                            self.lookup(native=raw, native_sha256=pin(raw), lineage=changed)
        for lineage in ({}, dict(self.lineage, verified=True)):
            raw = canonical(dict(self.native, lineage=lineage))
            self.refuse_statement(native=raw, native_sha256=pin(raw), lineage=lineage)

    def test_native_member(self):
        member = self.output['member']
        for field, value in [('host', 'other'), ('release', 'other'), ('sources', {}),
                             ('executor', dict(member['executor'], source='e' * 40)),
                             ('predecessor', dict(member['predecessor'], result_sha256='e' * 64))]:
            row = dict(self.output, member=dict(member, **{field: value}))
            raw = canonical(dict(self.native, output=row))
            with self.subTest(field=field):
                self.refuse_statement(native=raw, native_sha256=pin(raw))
        self.output['producer']['job'] = True
        self.refuse_statement(native=canonical(self.native), native_sha256=FIX['sha'](self.native))

    def test_strict_evidence(self):
        raw = self.args['native']
        for data in (raw.rstrip(), b' ' + raw, b'{"kind":null,' + raw[1:], b'{}',
                     canonical(dict(self.native, public_key='extra')), canonical(self.output), b'NaN'):
            self.refuse_statement(native=data, native_sha256=pin(data))
        self.refuse_statement(native_sha256=None)
        self.refuse_statement(seal_sha256=None)

    def test_archive_and_mapping(self):
        self.refuse_statement(archive=self.archive + b'!')
        for changes in (dict(host='other'), dict(release='other'), dict(archive_sha256='f' * 64)):
            raw = canonical(dict(self.seal, **changes))
            self.refuse_statement(seal=raw, seal_sha256=pin(raw))
        for field in ('pool_guid', 'dataset_guid', 'creation_txg', 'content_digest'):
            changed = dict(self.generation, **{field: 'sha256:' + 'f' * 64 if field == 'content_digest' else '92'})
            raw = canonical(dict(self.seal, generation=changed))
            with self.subTest(field=field):
                self.refuse_statement(observed=changed)
                self.refuse_statement(observed=changed, seal=raw)
                with self.assertRaisesRegex(ValueError, 'signature'):
                    self.lookup(observed=changed, seal=raw, seal_sha256=pin(raw))

    def test_malformed_seal(self):
        for changes in (dict(readonly=False), dict(readonly=1), dict(dataset_guid='01'), dict(pool_guid=42),
                        dict(creation_txg=str(2**64)), dict(content_digest='f' * 64), dict(extra=True)):
            generation = dict(self.generation, **changes)
            raw = canonical(dict(self.seal, generation=generation))
            self.refuse_statement(observed=generation, seal=raw, seal_sha256=pin(raw))

    def test_admission(self):
        lookup = self.lookup()
        admitted = self.contract['admit'](**self.inputs, output=self.output, archive_sha256=pin(self.archive),
                                          trusted_lookup=lookup)
        self.assertEqual(admitted, self.output)


if __name__ == '__main__':
    unittest.main()
