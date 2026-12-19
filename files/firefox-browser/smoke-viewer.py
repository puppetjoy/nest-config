"""Run only in a fresh disposable Firefox image with --network none.

Mount this directory read-only at /probe and use --entrypoint python3
IMAGE -u /probe/smoke-viewer.py fixed ping. Omit fixed to check stock Kasm;
omit ping to test a socket cut independently of Firefox network probes.
"""
import json
import os
from pathlib import Path
import signal
import subprocess as sp
import sys
import time
import urllib.request


def api(path, data=None):
    req = urllib.request.Request('http://127.0.0.1:4444/session' + path,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=30) as response:
        return json.load(response)['value']


def start(command):
    return sp.Popen(command.split(), start_new_session=True, stdout=log, stderr=log)


def connect():
    return start('socat TCP-LISTEN:7999,reuseaddr,fork TCP:127.0.0.1:' + port)


def state():
    return api(session + '/execute/sync', {'script': 'return [document.documentElement.className, document.getElementById("noVNC_status").textContent,performance.timeOrigin]', 'args': []})


def ready():
    status = None
    for _ in range(40):
        status = state()
        if 'noVNC_connected' in status[0]:
            return status[2]
        time.sleep(.25)
    raise AssertionError(status)


log = open('/tmp/viewer.log', 'w')
os.environ.update(HOME='/tmp', MOZ_HEADLESS='1')
sp.run('openssl req -x509 -newkey rsa:2048 -nodes -subj /CN=localhost -keyout /tmp/key -out /tmp/crt'.split(), check=True, stderr=sp.DEVNULL)
start('/opt/kasmweb/bin/Xvnc :4 -interface 127.0.0.1 -PublicIP 127.0.0.1 -RectThreads 0 -disableBasicAuth -SecurityTypes None -sslOnly 1 -cert /tmp/crt -key /tmp/key -httpd /opt/kasmweb/share/kasmvnc/www -websocketPort 6901 -geometry 800x600 -Log *:stdout:100')
start('geckodriver')
port = '6901'
if 'fixed' in sys.argv:
    os.environ.update(KASM_HOST='127.0.0.1', VIEWER_ORIGIN='https://127.0.0.1:6901')
    proxy = start('python3 /probe/viewer.py')
    port = '7443'
transport = connect()
time.sleep(1)
if port == '7443':
    asset, = Path('/opt/kasmweb/share/kasmvnc/www/assets').glob('ui-*.js')
    asset.write_bytes(sp.check_output(['curl', '-kfsS', 'https://127.0.0.1:7443/assets/' + asset.name]))
session = '/' + api('', {'capabilities': {'alwaysMatch': {'browserName': 'firefox', 'acceptInsecureCerts': True,
    'moz:firefoxOptions': {'binary': '/usr/lib64/firefox/firefox', 'prefs': {
        'network.websocket.timeout.ping.request': 2 if 'ping' in sys.argv else 0,
        'network.websocket.timeout.ping.response': 3}}}}})['sessionId']
api(session + '/url', {'url': 'https://127.0.0.1:6901/?port=7999'})
original = ready()
print('connected', state())
if 'ping' in sys.argv:
    time.sleep(9)
    print('idle', state(), 'ignored pings', Path(log.name).read_text().count('opcode 0x9'))
    assert ready() == original
    tab = api(session + '/window')
    other = api(session + '/window/new', {'type': 'tab'})['handle']
    api(session + '/window', {'handle': other})
    time.sleep(8)
    api(session + '/window', {'handle': tab})
    print('after background', state())
    assert ready() == original
    for i in range(7):
        api(session + '/actions', {'actions': [{'type':'pointer','id':'mouse','actions':[{'type':'pointerMove','x':100+i,'y':120}]}]})
        time.sleep(1)
    print('active', state())
    assert ready() == original
    evidence = Path(log.name).read_text()
    assert 'opcode 0x9' not in evidence and 'Connections: closed:' not in evidence and evidence.count('Connections: accepted:') == 1
os.killpg(transport.pid, signal.SIGKILL)
transport.wait()
time.sleep(1.5)
print('loss', state())
assert 'noVNC_reconnecting' in state()[0], state()
transport = connect()
assert ready() == original
print('recovered', state())
time.sleep(3)
assert state()[0] == 'noVNC_connected' and state()[2] == original
assert Path(log.name).read_text().count('Connections: accepted:') == 2
assert Path(log.name).read_text().count('Connections: closed:') == 1
os.killpg(transport.pid, signal.SIGKILL)
transport.wait()
time.sleep(17)
assert 'noVNC_disconnected' in state()[0], state()
transport = connect()
time.sleep(5)
assert 'noVNC_disconnected' in state()[0], state()
assert Path(log.name).read_text().count('Connections: accepted:') == 2
print('persistent outage: stopped retrying')
