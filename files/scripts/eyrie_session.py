"""Serialized worker logins inside an exclusive private open-iscsi instance."""
import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from eyrie_device import locate, require


SESSIONS = Path('/sys/class/iscsi_session')
CONNECTIONS = Path('/sys/class/iscsi_connection')


def inventory(targets, sessions=SESSIONS, connections=CONNECTIONS):
    allowed = set(targets)
    require(len(allowed) == len(targets))
    result = {}
    expected = set()
    for session in sessions.iterdir():
        require(re.fullmatch('session[0-9]+', session.name))
        target = (session / 'targetname').read_text().strip()
        require(target in allowed and target not in result)
        require((session / 'state').read_text().strip() == 'LOGGED_IN')
        connection = connections / ('connection' + session.name[7:] + ':0')
        for name, value in [('address', '172.22.4.3'), ('port', '42460')]:
            require((connection / name).read_text().strip() == value)
        for field in ('header_digest', 'data_digest'):
            require((connection / field).read_text().strip() in ('CRC32C', '1', 'on'))
        expected.add(connection)
        result[target] = (session.resolve(strict=True), session.stat().st_ino,
                          connection.resolve(strict=True), connection.stat().st_ino)
    require(set(connections.iterdir()) == expected and result.keys() == allowed)
    return result


def transition(previous, target, adding, **paths):
    require(type(adding) is bool and (target in previous) != adding)
    remaining = previous.keys() - {target}
    current = inventory(remaining | ({target} if adding else set()), **paths)
    require(all(current[t] == previous[t] for t in remaining))
    return current


@contextmanager
def session(target, network, *, peers=None):
    """Caller holds the host lock, private tmpfs database and daemon lifetime.

    Never adopt existing sessions. Even an unsuccessful login can leave a
    session. Uncertain exits require target-side fencing before reuse.
    """
    require(re.fullmatch(r'iqn\.[a-z0-9.:-]{1,219}', target))
    require(type(network) is int and network >= 3)
    if peers is None:
        peers = {}
    require(target not in peers and inventory(peers) == peers)

    def admin(*args):
        subprocess.run(['nsenter', f'--net=/proc/self/fd/{network}', 'iscsiadm',
                        '-m', 'node', '-T', target, '-p', '172.22.4.3:42460', *args],
                       pass_fds=(network,), timeout=25, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    admin('-o', 'new')
    try:
        admin('--login')
        peers.update(transition(peers, target, True))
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
        require(inventory(peers) == peers)
        yield
    finally:
        # Never log out an unrelated target or accept a substituted session.
        matching = [s for s in SESSIONS.iterdir() if (s / 'targetname').read_text().strip() == target]
        if target in peers:
            require(inventory(peers) == peers)
        if matching:
            require(len(matching) == 1)
            admin('--logout')
        admin('-o', 'delete')
        if target in peers:
            transition(peers, target, False)
            del peers[target]
        require(inventory(peers) == peers)


def configure(grant, passwords):
    """Populate fresh private tmpfs mounts before starting the private daemon."""
    host = grant.initiator
    require(re.fullmatch(r'iqn\.[a-z0-9.:-]{1,219}', host))
    require(grant.node in ('lab-eagle', 'lab-kite', 'eagle', 'kite'))
    h = grant.node.removeprefix('lab-')
    if grant.node == h:
        require(os.uname().nodename.split('.')[0] == h)
    roots = {}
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
        roots[path] = (st.st_dev, st.st_ino)
        require(st.st_uid == 0 and st.st_mode & 0o7777 == 0o700)

    def put(name, data):
        fd = os.open('/etc/iscsi/' + name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='ascii') as stream:
            stream.write(data)

    put('initiatorname.iscsi', 'InitiatorName='+host+'\n')

    def stage(pair):
        # iscsiadm copies these defaults into the next new node record.
        # Existing records retain their own credentials until logout.
        a, b = pair
        require(a != b and all(re.fullmatch('[A-Za-z0-9+/]{16}', p) for p in (a, b)))
        for path, identity in roots.items():
            info = path.lstat()
            require((info.st_dev, info.st_ino) == identity)
        put('iscsid.new', f"""node.startup = manual
node.conn[0].iscsi.HeaderDigest = CRC32C
node.conn[0].iscsi.DataDigest = CRC32C
node.session.auth.authmethod = CHAP
node.session.auth.username = {h}
node.session.auth.password = {a}
node.session.auth.username_in = kestrel
node.session.auth.password_in = {b}
node.session.timeo.replacement_timeout = 1200
node.conn[0].timeo.login_timeout = 5
node.session.initial_login_retry_max = 1
""")
        os.replace('/etc/iscsi/iscsid.new', '/etc/iscsi/iscsid.conf')

    stage(passwords)
    return stage
