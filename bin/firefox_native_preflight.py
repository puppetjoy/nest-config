"""Read-only, resident-side proof of a carried native fence, not an input outcome."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import time


def require(condition):
    if not condition:
        raise ValueError('native maintenance evidence unavailable or inconsistent')


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


# Same process identity as firefox_windows.process_generation. Do not import
# or execute controller code from the resident image during preflight.
def process_generation(pid):
    if type(pid) is not int or pid <= 0:
        raise ValueError("invalid native browser process")
    started = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[19]
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    namespace = os.stat(f"/proc/{pid}/ns/pid").st_ino
    return hashlib.sha256(f"{boot}:{namespace}:{pid}:{started}".encode()).hexdigest()


def resident_identity(root):
    servers = []
    for path in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            args = path.read_bytes().split(b'\0')
        except (FileNotFoundError, ProcessLookupError):
            continue
        if len(args) > 1 and Path(os.fsdecode(args[1])).name == 'firefox-bridge-server.py':
            servers.append(path.parent)
    server, = servers
    lease = root / 'windows-controller.lock'
    for fd in (server / 'fd').iterdir():
        if fd.samefile(lease) and re.search(r'FLOCK\s+ADVISORY\s+WRITE\s+' + server.name + r'\s',
                                          (server / 'fdinfo' / fd.name).read_text()):
            return process_generation(int(server.name))
    raise ValueError('resident lease unavailable')


def binding(state):
    controller = state['controller']
    owner = state['windows']['owner']
    require(controller['state'] == 'ready' and re.fullmatch('[0-9a-f]{48}', controller['epoch'])
            and re.fullmatch('[0-9a-f]{64}', controller['generation'])
            and owner['state'] == 'open' and owner['owner'] is True and not owner.get('terminal')
            and owner['epoch'] == controller['epoch']
            and all(isinstance(owner[k], str) and owner[k] for k in ('window', 'context')))
    for scope, other in state['windows'].items():
        if scope != 'owner':
            require(other.get('owner') is not True and other['state'] in ('closed', 'retired'))
    return controller


def uncertain(state):
    pending = []
    for key, record in state['actions'].items():
        require(1 <= len(key) <= 200 and set(record) == {'digest', 'scope', 'state'}
                and re.fullmatch('[0-9a-f]{64}', record['digest']))
        if record['state'] != 'delivered':
            require(record['state'] == 'uncertain' and record['scope'] == 'owner')
            pending.append((key, record))
    item, = pending
    return item


def read(path):
    require(not path.is_symlink() and path.is_file())
    raw = path.read_bytes()
    return digest(raw), json.loads(raw, object_pairs_hook=unique)


def firefox_process(pid):
    return Path(f'/proc/{pid}/exe').resolve(strict=True).name == 'firefox'


def snapshot(root):
    server = resident_identity(root)
    journal, state = read(root / 'windows.json')
    current = binding(state)
    require(process_generation(current['pid']) == current['generation'] and firefox_process(current['pid']))
    key, record = uncertain(state)
    legacy_hash, legacy = read(root / 'state.json')
    require(key not in legacy['action_keys'] and key not in state['retired_action_keys'])
    retired = []
    for old_key, action in legacy['action_keys'].items():
        if action['delivery_state'] != 'delivered':
            require(old_key in state['retired_action_keys']
                    and action['delivery_state'] in ('delivery_started', 'delivery_uncertain'))
            retired.append({'journal': 'state.json', 'key_sha256': digest(old_key.encode()),
                            'record_sha256': digest(json.dumps(action, sort_keys=True).encode())})
    expected = state.get('reconciliation', {}).get('retire_unresolved', [])
    require(sorted(retired, key=lambda x: x['key_sha256']) == sorted(expected, key=lambda x: x['key_sha256']))
    # A previous native browser exit archives windows.json byte for byte.
    # Grant bundles are a different format and cannot establish this fact.
    history = root / 'generation-history'
    require(not history.is_symlink())
    witnesses = {}
    for path in sorted(history.iterdir()):
        if path.suffix != '.json':
            continue
        fingerprint, prior = read(path)
        if set(prior) == {'grant', 'journals'}:
            continue
        require(path.name == fingerprint + '.json')
        if key not in prior['actions']:
            require(all(a['state'] == 'delivered' for a in prior['actions'].values()))
            continue
        require(uncertain(prior) == (key, record)
                and prior.get('reconciliation') == state.get('reconciliation')
                and all(state['actions'].get(k) == v for k, v in prior['actions'].items()))
        old = binding(prior)
        require(old['generation'] != current['generation'] and old['epoch'] != current['epoch']
                and old['generation'] not in witnesses)
        try:
            require(process_generation(old['pid']) != old['generation'])
        except (FileNotFoundError, ProcessLookupError):
            pass
        witnesses[old['generation']] = fingerprint
    require(witnesses and resident_identity(root) == server
            and process_generation(current['pid']) == current['generation']
            and digest((root / 'state.json').read_bytes()) == legacy_hash
            and digest((root / 'windows.json').read_bytes()) == journal)
    return server, journal, legacy_hash, witnesses


def check(root, endpoint):
    # No caller-supplied proof, cached verdict, override or receipt. Consume
    # the observation synchronously, under the same lock as native actions.
    with endpoint.open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        started = time.monotonic()
        evidence = snapshot(root)
        require(snapshot(root) == evidence and os.path.samestat(os.fstat(lock.fileno()), endpoint.stat())
                and time.monotonic() - started <= 10)
        return {'native_input': 'historical_uncertain_fenced', 'delivery': 'unknown',
                'prior_generations': len(evidence[3]), 'execution_authorized': False}


if __name__ == '__main__':
    try:
        print(json.dumps(check(Path(os.environ.get('FIREFOX_UI_STATE_DIR', '/home/kasm-user/.local/state/nest-firefox-ui')),
                               Path(os.environ.get('FIREFOX_BRIDGE_LOCK', '/tmp/nest-firefox/endpoint.lock')))))
    except Exception:
        raise SystemExit('Native evidence missing, busy, stale or ambiguous; preserve the browser.') from None
