"""Exact download custody at the public adapter; native fetch is in the canary."""
import base64
import hashlib
import json
from pathlib import Path

import pytest
from test_secure_browser_firefox_ui import load_tool


@pytest.mark.parametrize('mutation', [None, 'checksum', 'size', 'oversize', 'invalid_base64'])
def test_download_custody_and_refusals(tmp_path, monkeypatch, mutation):
    module, registry = load_tool()
    module.CONTROL_MODE = 'firefox-windows-v3'
    assert 'secure_browser_download' in registry.names
    monkeypatch.setattr(module, 'get_hermes_home', lambda: tmp_path)
    raw = bytes(range(256)) if mutation != 'oversize' else b'x' * 1048577
    receipt = {'status': 'ok', 'filename': '../../fixture.gpx', 'content_type': 'application/gpx+xml',
               'data': base64.b64encode(raw).decode(), 'sha256': hashlib.sha256(raw).hexdigest(), 'size_bytes': len(raw)}
    if mutation == 'checksum':
        receipt['sha256'] = '0' * 64
    if mutation == 'size':
        receipt['size_bytes'] += 1
    if mutation == 'invalid_base64':
        receipt['data'] = '!not-base64!'
    seen = []
    def bridge(command, payload):
        seen.append((command, payload))
        return dict(receipt)
    monkeypatch.setattr(module, '_bridge', bridge)
    result = json.loads(module.secure_browser_download_tool({'selector': 'a#original'}))
    assert seen == [('download', {'selector': 'a#original'})]
    if mutation is None:
        path = Path(result['file_path'])
        assert path.is_relative_to(tmp_path)
        assert path.read_bytes() == raw
        assert path.stat().st_mode & 0o777 == 0o600
        assert result['sha256'] == hashlib.sha256(raw).hexdigest()
        assert 'data' not in result
    else:
        assert result['status'] == 'error'
        assert not list(tmp_path.rglob('*.gpx'))

@pytest.mark.parametrize('fault', ['other_window', 'multiple', 'wrong_id', 'partial', 'failed', 'outside', 'symlink', 'oversize', 'stale', 'expired', 'changed', 'early', 'independent_timer', 'wrong_destination'])
def test_native_event_custody(tmp_path, monkeypatch, fault):
    from test_firefox_windows import windows as w, A
    monkeypatch.setenv('HOME', str(tmp_path))
    root = tmp_path / 'Downloads'
    root.mkdir()
    path = root / 'duplicate (1).gz'
    other = root / 'duplicate.gz'
    other.write_bytes(b'unrelated')
    if fault == 'outside':
        path = tmp_path / 'elsewhere'
    if fault == 'partial':
        path = root / 'duplicate.part'
    raw = b'x' * (w.NATIVE_LIMIT + 1 if fault == 'oversize' else 1048577)
    if fault == 'symlink':
        path.symlink_to(other)
    else:
        path.write_bytes(raw)
    engine = w.Windows(tmp_path / 'windows.json')
    engine.browser = object()
    record = dict(epoch=engine.epoch, window='bound', context='mine')
    transfer = w.Transfer(A, record, engine.browser)
    engine.downloads['key'] = transfer
    engine.state['actions']['key'] = dict(state='delivered', scope=A)
    def event(name, **fields):
        params = dict(context='mine', download='first', timestamp=120, url='blob:https://example.test/uuid')
        engine._download_event(dict(method='browsingContext.download' + name, params={**params, **fields}))
    event('WillBegin', context='foreign')
    event('End', context='foreign', filepath=str(other), status='complete')
    assert transfer.identity is None
    event('WillBegin')
    if fault == 'multiple':
        event('WillBegin', download='second')
    event('End', download='other' if fault == 'wrong_id' else 'first', filepath=str(path),
          status='canceled' if fault == 'failed' else 'complete')
    transfer.armed -= 7
    if transfer.raw is not None:
        transfer.finished -= 1
    if fault == 'stale':
        record['context'] = 'replacement'
    if fault == 'expired':
        transfer.expires = 0
    engine._witness = lambda t: {'changed': -1, 'early': 130}.get(fault, 100)
    engine._trace = lambda t: {'independent_timer': '', 'wrong_destination': 'https://example.test/other'}.get(fault, 'blob:https://example.test/uuid')
    def collect():
        return engine._native_download(dict(scope=A, mode='collect', action_key='key'), record)
    if fault == 'other_window':
        result = collect()
        assert base64.b64decode(result['data']) == raw
        path.write_bytes(b'replaced')
        assert collect() == result
        assert result['filename'] == 'download.gz'
    else:
        with pytest.raises(w.ControlError) as exc:
            collect()
        if fault in {'multiple', 'independent_timer', 'wrong_destination'}:
            assert exc.value.code == 'FIREFOX_DOWNLOAD_AMBIGUOUS'
        else:
            assert exc.value.code == ('FIREFOX_DOWNLOAD_OVERSIZE' if fault == 'oversize' else 'FIREFOX_DOWNLOAD_INTERRUPTED')


def test_native_adapter_collect_never_clicks(tmp_path, monkeypatch):
    module, _ = load_tool()
    module.CONTROL_MODE = 'firefox-windows-v3'
    monkeypatch.setattr(module, 'get_hermes_home', lambda: tmp_path)
    calls = []
    raw = b'Z' * 2000000
    def bridge(command, payload):
        calls.append((command, payload))
        if command == 'snapshot':
            return dict(url='https://example.test/', browser_generation='fixture')
        if payload['mode'] == 'native':
            return dict(status='pending')
        return dict(status='ok', data=base64.b64encode(raw).decode(), filename='download.gz',
                    size_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest(), url='never-return')
    monkeypatch.setattr(module, '_bridge', bridge)
    start = dict(mode='native', action_key='once', selector='button span')
    assert json.loads(module.secure_browser_download_tool(start))['status'] == 'pending'
    assert calls[1][1] == dict(start, expected_generation='fixture', expected_url='https://example.test/')
    for _ in range(2):
        result = json.loads(module.secure_browser_download_tool(dict(mode='collect', action_key='once')))
        assert 'data' not in result and 'url' not in result
        assert Path(result['file_path']).read_bytes() == raw
    assert calls[2:] == [('download', dict(mode='collect', action_key='once'))] * 2
    assert len(list(tmp_path.rglob('*.gz'))) == 1
