"""A carried fence proves history, not delivery or authority to interrupt."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path

import pytest

from test_firefox_windows import windows

spec = importlib.util.spec_from_file_location('preflight', Path(__file__).resolve().parents[3] / 'bin/firefox_native_preflight.py')
assert spec and spec.loader
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)
payload = {'scope': 'owner', 'action_key': 'fixture', 'selector': 'input', 'text': 'sample'}


def state(epoch, generation, pid):
    fingerprint = p.digest(json.dumps({'operation': 'type', 'payload': payload}, sort_keys=True).encode())
    return {'actions': {'fixture': {'digest': fingerprint, 'scope': 'owner', 'state': 'uncertain'}},
            'controller': {'epoch': epoch, 'generation': generation, 'pid': pid, 'state': 'ready'},
            'windows': {'owner': {'epoch': epoch, 'window': 'w', 'context': 'c', 'owner': True, 'state': 'open'}},
            'retired_action_keys': []}


def archive(root, prior):
    raw = json.dumps(prior).encode()
    path = root / 'generation-history' / (p.digest(raw) + '.json')
    path.write_bytes(raw)
    return path


@pytest.fixture
def resident(tmp_path, monkeypatch):
    monkeypatch.setattr(p, 'resident_identity', lambda root: 'resident')
    monkeypatch.setattr(p, 'firefox_process', lambda pid: pid == os.getpid())
    lock = tmp_path / 'endpoint.lock'
    lock.touch()
    (tmp_path / 'generation-history').mkdir()
    (tmp_path / 'state.json').write_text(json.dumps({'action_keys': {}}))
    live = state('a' * 48, windows.process_generation(os.getpid()), os.getpid())
    prior = state('b' * 48, 'c' * 64, os.getpid())  # reused PID, distinct start
    return tmp_path, lock, live, prior


def test_recheck_never_consumes_or_replays(resident):
    root, lock, live, prior = resident
    path = root / 'windows.json'
    path.write_text(json.dumps(live))
    witness = archive(root, prior)
    before = {f: f.read_bytes() for f in root.rglob('*') if f.is_file()}
    for _ in range(2):
        assert p.check(root, lock) == {'native_input': 'historical_uncertain_fenced', 'delivery': 'unknown',
                                       'prior_generations': 1, 'execution_authorized': False}
        engine = windows.Windows(path, connect=lambda: pytest.fail('unexpected connection'))
        engine._summary = lambda cid: {'url': 'https://example.invalid/'}
        result = engine._input('type', payload, live['windows']['owner'], {})
        assert result['status'] == 'delivery_uncertain'
        assert not result['delivery']['input_sent'] and result['delivery']['replay_blocked']
        with pytest.raises(ValueError):
            engine._input('type', dict(payload, text='changed'), live['windows']['owner'], {})
    assert before == {f: f.read_bytes() for f in root.rglob('*') if f.is_file()}
    witness.unlink()
    with pytest.raises(ValueError):
        p.check(root, lock)


@pytest.mark.parametrize('fault', ['generation', 'epoch', 'scope', 'key', 'digest', 'started', 'extra', 'current',
                                   'other_window', 'dead', 'stale', 'concurrent', 'corrupt', 'race', 'legacy', 'duplicate'])
def test_refusal(resident, monkeypatch, fault):
    root, lock, live, prior = resident
    record = prior['actions']['fixture']
    if fault == 'generation':
        live['controller']['generation'] = 'd' * 64
    elif fault == 'epoch':
        live['windows']['owner']['epoch'] = 'f' * 48
    elif fault == 'scope':
        record['scope'] = 'foreign'
    elif fault == 'key':
        prior['actions'] = {'wrong': record}
    elif fault == 'digest':
        record['digest'] = 'a' * 64
    elif fault == 'started':
        live['actions']['fixture']['state'] = 'started'
    elif fault == 'extra':
        live['actions']['another'] = record
    elif fault == 'current':
        prior['controller']['generation'] = live['controller']['generation']
    elif fault == 'other_window':
        live['windows']['other'] = dict(live['windows']['owner'], owner=False)
    elif fault == 'dead':
        live['controller']['pid'] = 0
    elif fault == 'stale':
        monkeypatch.setattr(p, 'time', type('Clock', (), {'monotonic': iter([1, 12]).__next__}))
    elif fault == 'legacy':
        (root / 'state.json').write_text(json.dumps({'action_keys': {'other': {'delivery_state': 'delivery_started'}}}))
    elif fault == 'race':
        monkeypatch.setattr(p, 'resident_identity', lambda root: next(identities))
        identities = iter(['server', 'server', 'other', 'other'])
    path = root / 'windows.json'
    path.write_text(json.dumps(live))
    if fault == 'duplicate':
        path.write_text('{"actions": {},' + path.read_text()[1:])
    witness = archive(root, prior)
    if fault == 'corrupt':
        witness.write_bytes(witness.read_bytes() + b' ')
    with lock.open('rb') as holder:
        if fault == 'concurrent':
            fcntl.flock(holder, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError if fault == 'concurrent' else ValueError):
            p.check(root, lock)
