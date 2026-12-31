"""Owl operator: create-only Garmin Secrets, never render values through Helm."""
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import subprocess

import yaml

ROOT = Path.home() / '.local/share/joyride-garmin'
KEYS = ROOT / 'gateway-v1.eyaml'
NS = 'joyride-garmin'
UID = 'e56584b5-8848-42b5-8999-27a2c453c22e'


def require(condition):
    if not condition:
        raise ValueError


def run(*command, data=None):
    return subprocess.run(command, input=data, capture_output=True, check=True, timeout=30).stdout


def kube(ns, *args, data=None):
    return run('kubectl', '--context=talon-admin@eyrie', '-n', ns, *args, data=data)


def get(ns, kind, name):
    raw = kube(ns, 'get', kind, name, '--ignore-not-found', '-o', 'json')
    return json.loads(raw or '{}')


def check_binding():
    claim = get(NS, 'pvc', 'garmin-ledger')
    require(claim['metadata']['uid'] == UID and claim['status']['phase'] == 'Bound')
    require(claim['spec']['volumeName'] == 'pvc-' + UID)
    pv = get(NS, 'pv', 'pvc-' + UID)['spec']
    require(pv['claimRef']['uid'] == UID and pv['persistentVolumeReclaimPolicy'] == 'Retain')
    require(pv['accessModes'] == ['ReadWriteOncePod'] and pv['volumeMode'] == 'Filesystem')
    require(pv['csi']['volumeHandle'] == 'pvc-' + UID and pv['csi']['driver'] == 'zfs.csi.openebs.io')
    require(pv['csi']['volumeAttributes']['openebs.io/poolname'] == 'owl/crypt/kubernetes')


def provision(ns, name, data, apply, kind='Opaque'):
    obj = {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'namespace': ns, 'name': name},
           'type': kind, 'immutable': True, 'data': data}
    live = get(ns, 'secret', name)
    if not live:
        mode = 'none' if apply else 'server'
        kube(ns, 'create', '--dry-run=' + mode, '-f', '-', '-o', 'name', data=json.dumps(obj).encode())
        if not apply:
            return
        live = get(ns, 'secret', name)
    require(live['type'] == kind and live['data'] == data and live.get('immutable') is True)


def generate():
    return {**{env + '_CALLER': secrets.token_hex(32) for env in ('TEST', 'PRODUCTION')},
            **{field: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
               for field in ('TEST_VAULT_KEY', 'PRODUCTION_VAULT_KEY', 'MEMBER')}}


def encrypt(values):
    result = {k: run('eyaml', 'encrypt', '--stdin', '-o', 'string', data=v.encode()).decode().strip()
              for k, v in values.items()}
    require(all(v.startswith('ENC[PKCS7,') and v.endswith(']') for v in result.values()))
    return yaml.safe_dump(result).encode()


def decrypt(raw):
    require(all(v.startswith('ENC[PKCS7,') for v in yaml.safe_load(raw).values()))
    return yaml.safe_load(run('eyaml', 'decrypt', '--stdin', data=raw))


def encoded(values):
    return {k: base64.b64encode(v.encode()).decode() for k, v in values.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('pull', 'bootstrap', 'provider', 'member', 'production'))
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    check_binding()
    if args.stage == 'pull':
        data = get('test', 'secret', 'joyride-test-pull')['data']
        require(set(data) == {'.dockerconfigjson'})
        config = json.loads(base64.b64decode(data['.dockerconfigjson']))
        require(set(config['auths']) == {'registry.gitlab.joyfullee.me'})
        provision(NS, 'garmin-pull', data, args.apply, 'kubernetes.io/dockerconfigjson')
        return
    require(ROOT.stat().st_uid == os.getuid() and not ROOT.stat().st_mode & 0o077)
    app = decrypt((ROOT / 'pending-prod.eyaml').read_bytes())
    require(set(app) == {'GARMIN_CLIENT_ID', 'GARMIN_CLIENT_SECRET'})
    require(all(v and v.isascii() and v.isprintable() and v == v.strip() for v in app.values()))
    if args.stage == 'bootstrap':
        require(not KEYS.exists() and not get(NS, 'secret', 'garmin-provider'))
        require(not get('test', 'secret', 'joyride-test-garmin'))
        require(not get(NS, 'deployment', 'garmin-gateway'))
        require(not get(NS, 'job', 'garmin-initialize'))
        values = generate()
        raw = encrypt(values)
        require(decrypt(raw) == values)
        if args.apply:
            with KEYS.open('xb') as file:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
            os.fsync(os.open(ROOT, os.O_DIRECTORY))
            require(decrypt(KEYS.read_bytes()) == values)
        return
    values = decrypt(KEYS.read_bytes())
    require(values.keys() == generate().keys() and len(set(values.values())) == len(values))
    for key, value in values.items():
        if key.endswith('_CALLER'):
            require(len(value) == 64 and bytes.fromhex(value).hex() == value)
        else:
            decoded = base64.urlsafe_b64decode(value)
            require(len(decoded) == 32 and base64.urlsafe_b64encode(decoded).decode() == value)
    member = {'GATEWAY_TOKEN': values['TEST_CALLER'], 'TOKEN_KEY': 'v1:' + values.pop('MEMBER')}
    app.update({'GARMIN_' + k: v for k, v in values.items()})
    if args.stage == 'provider':
        provision(NS, 'garmin-provider', encoded(app), args.apply)
    else:
        require(get(NS, 'secret', 'garmin-provider')['data'] == encoded(app))
        if args.stage == 'member':
            provision('test', 'joyride-test-garmin', encoded(member), args.apply)
            return
        # Keep production member encryption independent of both gateway
        # vaults and TEST. Persist encrypted custody before first install.
        path = ROOT / 'production-member-v1.eyaml'
        if path.exists():
            raw = path.read_bytes()
        else:
            require(not get('joyride', 'secret', 'joyride-garmin'))
            fresh = {'MEMBER': generate()['MEMBER']}
            raw = encrypt(fresh)
            require(decrypt(raw) == fresh)
            if args.apply:
                with path.open('xb') as file:
                    file.write(raw)
                    file.flush()
                    os.fsync(file.fileno())
                os.fsync(os.open(ROOT, os.O_DIRECTORY))
                require(path.read_bytes() == raw)
        production = decrypt(raw)
        require(set(production) == {'MEMBER'})
        key = production['MEMBER']
        decoded = base64.urlsafe_b64decode(key)
        require(len(decoded) == 32 and base64.urlsafe_b64encode(decoded).decode() == key)
        require(key not in values.values() and 'v1:' + key != member['TOKEN_KEY'])
        caller = {'GATEWAY_TOKEN': values['PRODUCTION_CALLER'], 'TOKEN_KEY': 'v1:' + key}
        provision('joyride', 'joyride-garmin', encoded(caller), args.apply)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main()
    except Exception:
        raise SystemExit('Garmin provisioning refused; check binding, custody and stage privately') from None
    print('Garmin provisioning checks passed')
