"""Disconnected Stage 3 authority adapter. No signing key or trust discovery."""
import ctypes as c
import hashlib
import json
from pathlib import Path
import runpy

PAYLOAD = runpy.run_path(str(Path(__file__).with_name('nest-release-payload.py')))
R = PAYLOAD['R']
fields, require, match, canonical = (R[k] for k in ('fields', 'require', 'match', 'canonical'))
PIN = PAYLOAD['PIN']


def _pinned(raw, digest, label):
    match(digest, PIN, label)
    require(type(raw) is bytes and hashlib.sha256(raw).hexdigest() == digest, label + ' pin mismatch')


def _record(raw, digest, label):
    require(type(raw) is bytes and len(raw) <= R['LIMIT'], 'invalid evidence size')
    _pinned(raw, digest, label)
    try:
        row = json.loads(raw.decode('ascii'), object_pairs_hook=R['unique_object'], parse_int=R['json_integer'])
        require(canonical(row) == raw, 'noncanonical evidence')
    except (ValueError, RecursionError) as exc:
        raise ValueError('invalid canonical evidence') from exc
    return row


def _checked(*, inputs, lineage, archive, observed, native, native_sha256, seal, seal_sha256,
             public_key, authority_sha256):
    _pinned(public_key, authority_sha256, 'authority')
    require(len(public_key) == 32, 'invalid Ed25519 public key')
    production = _record(native, native_sha256, 'native production')
    fields(production, 'kind output lineage', 'native production')
    require(production['kind'] == 'nest-native-production-v1', 'wrong production kind')
    actual = production['lineage']
    fields(actual, 'base_layers_sha256 toolchain_sha256 caches_sha256 public_inputs_sha256 runner_sha256', 'lineage')
    for name, value in actual.items():
        match(value, PIN, name)
    require(actual == lineage, 'unexpected native inputs')

    member = PAYLOAD['construct'](**inputs)
    output = production['output']
    fields(output, 'member producer archive_sha256', 'native output')
    require(canonical(output['member']) == canonical(member), 'unexpected native member')
    R['producer'](output['producer'], 'nest/stage3', member['sources'])
    require(type(archive) is bytes and archive, 'missing archive')
    _pinned(archive, output['archive_sha256'], 'archive')

    mapping = _record(seal, seal_sha256, 'seal')
    fields(mapping, 'kind release host archive_sha256 generation', 'seal')
    generation = mapping['generation']
    fields(generation, 'pool_guid dataset_guid creation_txg content_digest readonly', 'generation')
    for name in ('pool_guid', 'dataset_guid', 'creation_txg'):
        match(generation[name], r'[1-9][0-9]{0,19}', name)
        require(int(generation[name]) < 2**64, 'overflow: ' + name)
    match(generation['content_digest'], 'sha256:' + PIN, 'generation content')
    require(generation['readonly'] is True, 'unsealed generation')
    require(canonical(mapping) == canonical(dict(kind='nest-payload-seal-v1', release=member['release'],
                                                host=member['host'], archive_sha256=output['archive_sha256'],
                                                generation=observed)), 'seal or readback mismatch')
    message = canonical(dict(kind='nest-payload-authority-v1', authority_sha256=authority_sha256,
                             production=production, seal=mapping))
    return message, output


def statement(**evidence):
    """Reconstruct the only signable bytes from independently protected evidence."""
    return _checked(**evidence)[0]


def trusted_lookup(*, signature, **evidence):
    """Verify once per observation and return a single release/host lookup for admit."""
    message, output = _checked(**evidence)
    require(type(signature) is bytes and len(signature) == 64, 'invalid Ed25519 signature length')
    sodium = c.CDLL('libsodium.so')
    require(sodium.sodium_init() >= 0, 'libsodium initialization failed')
    verify = sodium.crypto_sign_ed25519_verify_detached
    verify.argtypes = (c.c_char_p, c.c_char_p, c.c_ulonglong, c.c_char_p)
    verify.restype = c.c_int
    require(verify(signature, message, len(message), evidence['public_key']) == 0, 'invalid authority signature')
    key = output['member']['release'], output['member']['host']
    snapshot = canonical(output)

    def lookup(release, host):
        require((release, host) == key, 'wrong release or host')
        return snapshot

    return lookup
