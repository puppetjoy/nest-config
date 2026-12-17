"""Single-session worker login inside an exclusive private open-iscsi instance."""
import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from eyrie_device import locate, require


SESSIONS = Path('/sys/class/iscsi_session')
CONNECTIONS = Path('/sys/class/iscsi_connection')


def verify(target):
    session, = SESSIONS.glob('session*')
    require((session / 'targetname').read_text().strip() == target)
    connection, = CONNECTIONS.glob('connection*')
    require(connection.name == 'connection' + session.name[7:] + ':0')
    for name, value in [('address', '172.22.4.3'), ('port', '42460')]:
        require((connection / name).read_text().strip() == value)
    for name in ('header_digest', 'data_digest'):
        require((connection / name).read_text().strip() in ('CRC32C', '1', 'on'))


@contextmanager
def session(target, network):
    """Caller holds the host lock, private tmpfs database and daemon lifetime.

    Never adopt existing sessions. Even an unsuccessful login can leave a
    session. Uncertain exits require target-side fencing before reuse.
    """
    require(re.fullmatch(r'iqn\.[a-z0-9.:-]{1,219}', target))
    require(type(network) is int and network >= 3)
    require(not any(SESSIONS.iterdir()) and not any(CONNECTIONS.iterdir()))

    def admin(*args):
        subprocess.run(['nsenter', f'--net=/proc/self/fd/{network}', 'iscsiadm',
                        '-m', 'node', '-T', target, '-p', '172.22.4.3:42460', *args],
                       pass_fds=(network,), timeout=25, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)

    admin('-o', 'new')
    try:
        admin('--login')
        verify(target)
        for _ in range(100):
            try:
                disk = locate(target)
            except (ValueError, FileNotFoundError):
                pass
            else:
                if (Path('/dev') / disk.name).is_block_device():
                    break
            time.sleep(0.1)
        else:
            raise TimeoutError('missing iSCSI disk')
        # devtmpfs may publish the node before the initial partition scan
        # completes. An empty udev queue alone doesn't imply readiness.
        sequence = (disk / 'diskseq').read_text()
        subprocess.run(['udevadm', 'wait', '--initialized=yes', '--settle',
                        '--timeout=10', '/dev/' + disk.name], check=True, timeout=12)
        require(locate(target) == disk and (disk / 'diskseq').read_text() == sequence)
        verify(target)
        yield
    finally:
        if any(SESSIONS.iterdir()):
            current, = SESSIONS.glob('session*')
            require((current / 'targetname').read_text().strip() == target)
            admin('--logout')
        require(not any(SESSIONS.iterdir()) and not any(CONNECTIONS.iterdir()))


def configure(grant, passwords):
    """Populate fresh private tmpfs mounts before starting the private daemon."""
    host = grant.initiator
    require(re.fullmatch(r'iqn\.[a-z0-9.:-]{1,219}', host))
    require(grant.node in ('lab-eagle', 'lab-kite'))
    h = grant.node[4:]
    a, b = passwords
    require(a != b and all(re.fullmatch('[A-Za-z0-9+/]{16}', p) for p in (a, b)))
    mounts = Path('/proc/self/mountinfo').read_text().splitlines()
    for directory in ('/etc/iscsi', '/var/lib/iscsi'):
        entry, = [line for line in mounts if line.split()[4] == directory]
        fields, fs = entry.split(' - ', 1)
        require(fs.split()[0] == 'tmpfs' and fields.split()[3] == '/')
        require({'nodev', 'nosuid', 'noexec'} <= set(fields.split()[5].split(',')))
        require(not any(x.startswith('shared:') for x in fields.split()[6:]))
        path = Path(directory)
        require(path.resolve(strict=True) == path and not any(path.iterdir()))
        st = path.stat()
        require(st.st_uid == 0 and st.st_mode & 0o7777 == 0o700)

    def put(name, data):
        fd = os.open('/etc/iscsi/' + name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='ascii') as stream:
            stream.write(data)

    put('initiatorname.iscsi', 'InitiatorName='+host+'\n')
    put('iscsid.conf', f"""node.startup = manual
node.conn[0].iscsi.HeaderDigest = CRC32C
node.conn[0].iscsi.DataDigest = CRC32C
node.session.auth.authmethod = CHAP
node.session.auth.username = {h}
node.session.auth.password = {a}
node.session.auth.username_in = kestrel
node.session.auth.password_in = {b}
node.session.timeo.replacement_timeout = 5
node.conn[0].timeo.login_timeout = 5
node.session.initial_login_retry_max = 1
""")
