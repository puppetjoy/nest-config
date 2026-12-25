#!/usr/bin/python3 -IB
"""One offline Joyride journal window. No service or grant operations."""
import base64
from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
import ctypes
import errno
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import pty
import re
import resource
import runpy
import select
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
from types import SimpleNamespace

if __name__ == '__main__':
    sys.path[:0] = [str(Path(__file__).resolve().parent), '/usr/local/lib/eyrie-storage']
import controller_maintenance as c
from controller_maintenance import private, require, run

TMP = Path('/var/tmp')
RUN = Path('/run')
PROC = Path('/proc')
SYS = Path('/sys/class/block')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(fd, size, target=None):
    h = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    count = 0
    while block := os.read(fd, 4 << 20):
        count += len(block)
        require(count <= size)
        h.update(block)
        if target is not None:
            require(os.write(target, block) == len(block))
    require(count == size)
    return h.hexdigest()


def sync_dir(path):
    with closing_fd(path, os.O_DIRECTORY) as fd:
        os.fsync(fd)


@contextmanager
def closing_fd(path, flags=0):
    fd = os.open(path, flags | os.O_NOFOLLOW, 0o600)
    try:
        yield fd
    finally:
        os.close(fd)


def check_path(fd, path, mode):
    info = os.fstat(fd)
    require(os.path.samestat(info, path.lstat()) and info.st_nlink == 1 and info.st_uid == os.geteuid())
    require(info.st_mode == stat.S_IFREG | mode)


def copy(fd, path, size):
    with closing_fd(path, os.O_RDWR | os.O_CREAT | os.O_EXCL) as out:
        check_path(out, path, 0o600)
        value = digest(fd, size, out)
        os.fsync(out)
        require(digest(out, size) == value)
        check_path(out, path, 0o600)
    sync_dir(path.parent)
    return value


def header(fd, uid, dirty):
    text = subprocess.check_output(['dumpe2fs', '-h', f'/proc/self/fd/{fd}'], pass_fds=(fd,), text=True)

    def field(name):
        value, = re.findall('^' + name + r':[ \t]+(.+)$', text, re.M)
        return value.strip()

    require(field('Filesystem UUID') == uid and field('Filesystem state') == 'clean')
    flags = field('Filesystem features').split()
    require('has_journal' in flags and field('Journal inode') == '8' and 'Journal device:' not in text)
    require(('needs_recovery' in flags) == dirty and ('orphan_present' in flags) == dirty)
    start = int(field('Journal start'))
    require(start > 0 if dirty else start == 0)
    return start


# One opt-in exception. Retire after this exact immutable generation is recovered.
PROD_UID = 'b0ea4adb-df64-42d6-9ce7-58dd83d15a1b'
PROD_GUID = '16769104999310774823'
ORIGINAL = '58ae549a665d8741eeff65f83f620c8f2122b387cd9082bfa18a3bc0b3574fb4'
SUPER = 'a92e440949a48327bf51ff0f38e16680a071655096a0f874a65418457d85cc6b'
EXCEPTION = 'joyride-free-blocks-1886083-to-1886081-inodes-522710-to-522711'


def exception(ns, pin, evidence):
    if 'summary' not in evidence:
        return False
    require(ns == 'joyride' and pin.claim_uid == PROD_UID and pin.guid == PROD_GUID and pin.size == 8 << 30)
    require(evidence['summary'] == EXCEPTION and evidence['original_sha256'] == ORIGINAL and
            evidence['directory'] == 'joyride-2697-joyride')
    return True


def summary_report(path, clean):
    issue = '' if clean else 'Free blocks count wrong (1886083, counted=1886081).\nFix? no\n\nFree inodes count wrong (522710, counted=522711).\nFix? no\n\n'
    files, used = (1577, 211071) if clean else (1578, 211069)
    return ('e2fsck 1.47.4 (6-Mar-2025)\n'
            'Pass 1: Checking inodes, blocks, and sizes\n'
            'Pass 2: Checking directory structure\n'
            'Pass 3: Checking directory connectivity\n'
            'Pass 4: Checking reference counts\n'
            'Pass 5: Checking group summary information\n'
            f'{issue}{path}: {files}/524288 files (2.8% non-contiguous), {used}/2097152 blocks\n')


def check_report(path, text, clean):
    require(text == summary_report(path, clean))


def checksum(sb):
    require(len(sb) == 1024)
    crc = ctypes.CDLL('libext2fs.so.2').ext2fs_crc32c_le
    crc.argtypes = (ctypes.c_uint32, ctypes.c_char_p, ctypes.c_size_t)
    crc.restype = ctypes.c_uint32
    return crc(0xffffffff, sb, 1020).to_bytes(4, 'little')


def normalized(sb):
    # Replay time varies. Validate the checksum separately, including that time.
    return sha(sb[:48] + sb[52:1020])


def corrected(sb):
    require(normalized(sb) == SUPER and checksum(sb) == sb[1020:])
    require(int.from_bytes(sb[12:16], 'little') == 1886083)
    require(int.from_bytes(sb[16:20], 'little') == 522710)
    result = sb[:12] + (1886081).to_bytes(4, 'little') + (522711).to_bytes(4, 'little') + sb[20:]
    return result[:1020] + checksum(result)


def compare(fd, reference, size):
    # Everything outside the independently pinned primary superblock.
    for start, end in ((0, 1024), (2048, size)):
        while start < end:
            count = min(4 << 20, end - start)
            block = os.pread(reference, count, start)
            require(len(block) == count and os.pread(fd, count, start) == block)
            start += count


def summary(fd, reference, guard):
    header(fd, PROD_UID, False)
    before = os.pread(fd, 1024, 1024)
    after = corrected(before)
    corrected(os.pread(reference, 1024, 1024))
    compare(fd, reference, 8 << 30)
    guard()
    # Reopen only the pinned inode. No interactive repair or writable full check.
    with closing(os.fdopen(os.open(f'/proc/self/fd/{fd}', os.O_RDWR | os.O_EXCL), 'r+b', buffering=0)) as out:
        target = out.fileno()
        require(os.path.samestat(os.fstat(fd), os.fstat(target)) and os.fstat(fd).st_rdev == os.fstat(target).st_rdev)
        require(os.pread(target, 1024, 1024) == before)
        require(os.pwrite(target, after, 1024) == 1024)
        os.fsync(target)
    require(os.pread(fd, 1024, 1024) == after)
    compare(fd, reference, 8 << 30)
    check(fd, True)
    header(fd, PROD_UID, False)


def journal(fd, locks, correction=None):
    # e2fsck insists on a terminal. Never write a byte to the master.
    master, slave = pty.openpty()
    path = f'/proc/self/fd/{fd}'
    buf = bytearray()
    with closing(os.fdopen(master, 'rb', buffering=0)) as channel:
        try:
            job = subprocess.Popen(['e2fsck', '-E', 'journal_only', path], pass_fds=(fd, master, *locks),
                                   stdin=slave, stdout=slave, stderr=slave)
        finally:
            os.close(slave)
        try:
            while True:
                require(select.select([channel], [], [], 180)[0])
                try:
                    chunk = channel.read(4096)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    break
                if not chunk:
                    break
                buf.extend(chunk)
                require(len(buf) < 65536 and b'?' not in buf)
        finally:
            # EOF can accept a default. Keep the master alive through exit,
            # including in the child if supervision is lost. A prompt stalls
            # under the retained leases for manual investigation, never EOF.
            status = job.wait()
    lines = buf.decode().splitlines()
    require(status == 0 and lines[0].startswith('e2fsck 1.') and lines[1:] == [path + ': recovering journal'])
    os.fsync(fd)
    check(fd, False if correction else None)
    if correction:
        summary(fd, *correction)


def check(fd, clean):
    path = f'/proc/self/fd/{fd}'
    text = subprocess.check_output(['e2fsck', '-fn', path], stdin=subprocess.DEVNULL, pass_fds=(fd,), text=True,
                                   stderr=subprocess.STDOUT)
    if clean is not None:
        check_report(path, text, clean)
        print(text, flush=True)
        return
    require(re.findall(r'^Pass (\d+):', text, re.M) == list('12345'))
    require(not re.search(r'warning|error|skip|ignore|\?', text, re.I))


def local_users(device, number, owned):
    sysfs = SYS / device.name
    require(not any((sysfs / 'holders').iterdir()) and not list(sysfs.glob(device.name + 'p*')))
    key = f'{os.major(number)}:{os.minor(number)}'
    require((sysfs / 'dev').read_text().strip() == key)
    for process in PROC.iterdir():
        if not process.name.isdecimal():
            continue
        try:
            for thread in (process / 'task').iterdir():
                try:
                    try:
                        mounts = (thread / 'mountinfo').read_bytes()
                    except OSError as error:
                        if error.errno != errno.EINVAL:
                            raise
                        # Unreaped tasks can outlive their namespace. Check this
                        # specific TID, never skip the rest of its thread group.
                        status = (thread / 'stat').read_bytes()
                        command, _, fields = status.rpartition(b') ')
                        # Linux stat fields 3–52: state, PPID, remaining counters.
                        require(command.startswith(thread.name.encode() + b' (') and
                                re.fullmatch(rb'Z [0-9]+(?: -?[0-9]+){48}\n', fields))
                        try:
                            os.readlink(thread / 'ns/mnt')
                        except FileNotFoundError:
                            require(not any((thread / 'fd').iterdir()))
                            continue
                        raise
                    for line in mounts.splitlines():
                        require(line.split()[2] != key.encode())
                    for entry in (thread / 'fd').iterdir():
                        try:
                            info = entry.stat()
                        except FileNotFoundError:
                            # A disappeared descriptor is OK, not an unreadable live one.
                            require(not os.path.lexists(entry))
                            continue
                        require(info.st_dev != number)
                        if stat.S_ISBLK(info.st_mode) and info.st_rdev == number:
                            require(int(process.name) == os.getpid() and int(entry.name) == owned)
                except FileNotFoundError:
                    require(not thread.exists())
        except FileNotFoundError:
            require(not process.exists())


def device_for(pin, address):
    dataset = 'roost/eyrie/production/block/' + pin.volume
    require(run('zfs', 'list', '-Hp', '-o', 'guid,volsize,sync,readonly', dataset).split() ==
            [pin.guid, str(pin.size), 'standard', 'off'])
    device = (Path('/dev/zvol') / dataset).resolve(strict=True)
    require(re.fullmatch('/dev/zd[0-9]+', str(device)))
    info = device.lstat()
    require(stat.S_ISBLK(info.st_mode) and address == [str(device), os.major(info.st_rdev), os.minor(info.st_rdev)])
    require(int((SYS / device.name / 'size').read_text()) * 512 == pin.size)
    return device


def mappings(root, expected):
    targets = list(root.targets)
    objects = list(root.storage_objects)
    sessions = list(root.sessions)
    require(len(targets) == len(objects) == len(sessions) == len(expected))
    for grant, device in expected:
        target, = [t for t in targets if t.wwn == grant.target]
        group, = list(target.tpgs)
        lun, = list(group.luns)
        acl, = list(group.node_acls)
        mapping, = list(acl.mapped_luns)
        require(group.enable and acl.node_wwn == grant.initiator and not mapping.write_protect)
        require(mapping.tpg_lun.path == lun.path and lun.lun == 0 and mapping.mapped_lun == 0)
        storage, = [o for o in objects if o.path == lun.storage_object.path]
        serial = f'{int(grant.guid):016x}'
        require(storage.wwn == serial and storage.name == 'eyrie-' + serial and storage.udev_path == str(device))
        session, = [s for s in sessions if s['parent_nodeacl'].path == acl.path]
        require(session['state'] == 'LOGGED_IN')
        connection, = session['connections']
        require(connection['cstate'] == 'LOGGED_IN' and connection['address'] == c.PEERS[grant.node])
        require('Session State: TARG_SESS_STATE_LOGGED_IN' in (Path(acl.path) / 'info').read_text())


def live_leases(grants):
    pid = run('systemctl', 'show', 'eyrie-attach.service', '--value', '-p', 'MainPID')
    require(pid.isdecimal() and int(pid) > 1)
    lines = (PROC / 'locks').read_text().splitlines()
    paths = [c.STATE / 'attacher.lock', *(RUN / ('eyrie-zvol-' + g.guid + '.lock') for g in grants)]
    for path in paths:
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1)
        key = f'{os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino}'
        require(any(line.split()[1:] == ['FLOCK', 'ADVISORY', 'WRITE', pid, key, '0', 'EOF'] for line in lines))


def online(spec, fresh, evidence, attach, members, keys, tickets, group):
    from eyrie_lio import lio
    new = evidence['invocation']
    require(re.fullmatch('[a-f0-9]{32}', new) and new != spec['controller'])
    c.unit(dict(spec, controller=new), True)
    require(not os.path.lexists(c.ROOT / 'drain') and not os.path.lexists(c.ROOT / 'cold-start'))
    require(not os.path.lexists(c.ROOT / 'drain-pending'))
    require(private(c.ROOT, 'start-requested') == spec['series'].encode())
    require((c.ROOT / 'started').lstat().st_size == 0)
    require(private(c.ROOT, 'production-series') == spec['series'].encode())
    require(private(c.ROOT, 'independent') == b'grouped')
    api, entries = c.load_policy(c.CONFIG, c.STATE)
    require(entries == [entry for entry, _ in members])
    node = api('/api/v1/nodes/kite')
    require(node['status']['nodeInfo']['bootID'] == fresh and
            node['metadata']['uid'] == members[0][1]['consumer']['workers']['kite']['node_uid'])
    slot = c.ROOT / tickets['joyride'].volume
    item, = [data for entry, data in members if entry.namespace == 'joyride']
    require(c.decode(private(slot, 'consumer.json')) == item['consumer'])
    active = evidence['active']
    require(set(active) in ({'test'}, {'test', 'default'}))
    pods = list(c.pods())
    vas = [v for v in c.listed_attachments(api) if v['spec']['attacher'] == c.DRIVER or
           v['spec']['source'].get('persistentVolumeName') in {t.volume for t in tickets.values()}]
    expected, records = [], {}
    with closing(sqlite3.connect(f'file:{c.STATE}/claims.db?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        for entry, _ in members:
            ns = entry.namespace
            old = tickets[ns]
            old._bound(api)
            c.binding(db, old, 'production', c.CLASS)
            users = [p for p in pods if p['metadata']['namespace'] == ns and any(
                v.get('persistentVolumeClaim', {}).get('claimName') == entry.claim for v in p['spec'].get('volumes', []))]
            if ns not in active:
                require(not users)
                c.absent(api, old.path)
                continue
            pod, = users
            row = active[ns]
            require(not pod['metadata'].get('deletionTimestamp') and pod['metadata']['name'] == c.SCOPE[ns][1])
            require(pod['metadata']['uid'] == row['pod'] != spec['claims'][entry.uid]['pod'])
            require(pod['spec']['nodeName'] == row['node'] and row['attachment'] != old.uid)
            require([x['status'] for x in pod['status']['conditions'] if x['type'] == 'Ready'] == ['True'])
            peers = [replace(p, node=row['node']) for p in group]
            template, = [p for p in peers if p.claim_uid == entry.uid]
            pin = replace(template, pod_uid=row['pod'])
            grant, secret = c.grouped_session(pin, keys['peer.' + pin.node], row['attachment'], peers)
            ticket, _ = attach.ticket_for(pin, grant, secret, entry, row['attachment'])
            require(ticket._protected(api, False, True)[1] == [ticket.finalizer])
            va = api(ticket.path)
            require(not va['status'].get('attachError') and not va['status'].get('detachError'))
            vas.remove(va)
            records[entry.uid] = (pin.guid, c.binding(db, ticket, 'production', c.CLASS), 0)
            expected.append((grant, device_for(pin, row['device'])))
        require(not vas and records == {k: (g, i, v) for k, g, i, v in db.execute(
            'SELECT claim,guid,identity,fenced FROM attachments')})
        require(dict(db.execute('SELECT identity,boot FROM attachment_boot')) == {v[1]: spec['kestrel'] for v in records.values()})
    live_leases([grant for grant, _ in expected])
    mappings(lio.RTSRoot(), expected)
    c.unit(dict(spec, controller=new), True)


def controller(ns, spec, pins, evidence, proof, attach):
    fresh = evidence['fresh']
    c.bootstrap.check_host()
    require(Path('/proc/self/ns/mnt').samefile('/proc/1/ns/mnt'))
    require(c.boot_id() == spec['kestrel'] == private(c.STORE, 'boot').decode())
    require(private(c.STORE, 'production-series') == spec['series'].encode() and not os.path.lexists(c.STORE / 'disabled'))
    keys = {'peer.' + node: private(c.STORE, 'peer.' + node) for node in c.PEERS}
    raw = private(c.STORE, 'bundle')
    require(private(proof, 'seal') == hashlib.sha256(pins + raw + keys['peer.kite'] + keys['peer.eagle']).digest())
    require(private(proof, 'fresh') == fresh.encode())
    bundle = c.decode(raw)
    state = 'roost/eyrie/production/block/pvc-' + bundle['state_uid']
    require(run('findmnt', '-nro', 'SOURCE', '-M', c.STATE) == state)
    require(run('zfs', 'get', '-Hp', '-o', 'value', 'guid', state) == bundle['state_guid'])
    require(c.decode(private(c.CONFIG, 'policy.json')) == bundle['policy'])
    stage = c.decode(private(c.CONFIG, 'stage.json'))
    require(stage == dict(bundle['stage'], cfg=stage['cfg']) and stage['series'] == spec['series'])
    members = c.controller_members(bundle['policy'], stage, 'production')
    tickets, group = c.expected(spec, members, keys['peer.kite'], attach)
    for key, t in tickets.items():
        require(private(proof, 'maria' if key == 'default' else key) == t.uid.encode())
    if ns == 'test':
        c.recover('offline', spec, fresh, attach, pins)
    else:
        c.runtime(proof / 'spent', spec, stage, members, keys, True)
        online(spec, fresh, evidence, attach, members, keys, tickets, group)


def gate(ns, spec, pins, evidence, proof):
    require(ns in ('test', 'joyride') and evidence['namespace'] == ns)
    c.validate(spec, evidence['fresh'])
    require(evidence['pins'] == sha(pins) and len({x['guid'] for x in spec['claims'].values()}) == 3)
    uid, = [k for k, v in spec['claims'].items() if v['namespace'] == ns]
    row = spec['claims'][uid]
    pin = c.Publication('kite', uid, row['pv'], row['pod'], row['guid'], row['mib'])
    pin.validate()
    require(evidence['claim_uid'] == uid and evidence['guid'] == pin.guid)
    require(type(evidence['observed']) in (float, int) and math.isfinite(evidence['observed']))
    require(0 <= time.time() - evidence['observed'] <= 3600)
    for role in ('backup', 'worker_fence'):
        raw = private(proof, ns + '-' + role)
        require(sha(raw) == evidence[role + '_sha256'])
        record = c.decode(raw)
        require(record['claim_uid'] == uid and record['guid'] == pin.guid and record['pins'] == sha(pins))
        require(record['fresh'] == evidence['fresh'] and record['verified'] is True)
        require(re.fullmatch('[a-f0-9]{64}', record['evidence_sha256']))
        require(0 <= evidence['observed'] - record['checked'] <= 900)
    require(evidence['backup_verified'] is True and evidence['admission_inhibited'] is True)
    if ns == 'test':
        require(re.fullmatch('[a-f0-9]{64}', evidence['original_sha256']))
    else:
        clean = private(proof, 'test-clean')
        require(evidence['test_clean_sha256'] == sha(clean))
        receipt = c.decode(clean)
        require(receipt['pins'] == sha(pins) and receipt['fresh'] == evidence['fresh'])
        require(receipt['namespace'] == 'test' and receipt['finished'] < evidence['observed'])
        require(re.fullmatch('[a-f0-9]{64}', evidence['test_health_sha256']))
        require(all(evidence['test_health'][k] is True for k in ('primary', 'wal', 'durable_readback', 'service', 'app', 'worker')))
    return pin


def window(ns, pin, directory, proof, evidence, source, locks, guard):
    base = directory / 'original.img'
    special = exception(ns, pin, evidence)
    trial = directory / ('summary-trial.img' if special else 'journal-trial.img')

    def replay(fd, original):
        if not special:
            journal(fd, locks)
            return
        prior = directory / 'journal-trial.img'
        with closing_fd(prior) as ref:
            check_path(ref, prior, 0o600)
            require(os.fstat(ref).st_size == pin.size and not os.path.samestat(os.fstat(ref), os.fstat(fd)))
            journal(fd, locks, (ref, lambda: guard(fd) if original else check_path(fd, trial, 0o600)))
            check_path(ref, prior, 0o600)

    require(not os.path.lexists(directory / 'attempt') and not os.path.lexists(trial))
    require(not os.path.lexists(proof / (ns + '-intent')))
    guard(None)
    with closing_fd(source) as fd:
        guard(fd)
        os.fsync(fd)
        start = header(fd, pin.claim_uid, True)
        if ns == 'joyride' and not special:
            directory.mkdir(mode=0o700)
            sync_dir(directory.parent)
        info = directory.lstat()
        require(info.st_mode == stat.S_IFDIR | 0o700 and info.st_uid == os.geteuid())
        require(shutil.disk_usage(directory).free > pin.size * (3 if ns == 'joyride' else 2))
        if ns == 'joyride' and not special:
            value = copy(fd, base, pin.size)
            base.chmod(0o400)
            run('chattr', '+i', base)
        else:
            value = evidence['original_sha256']
        with closing_fd(base) as image:
            def immutable():
                check_path(image, base, 0o400)
                require('i' in run('lsattr', '-d', base).split()[0])
                require(digest(image, pin.size) == value)

            immutable()
            require(digest(fd, pin.size) == value)
            require(copy(image, trial, pin.size) == value)
            with closing_fd(trial) as scratch:
                check_path(scratch, trial, 0o600)
                require(header(scratch, pin.claim_uid, True) == start)
                require(digest(scratch, pin.size) == value)
                replay(scratch, False)
                header(scratch, pin.claim_uid, False)
                check_path(scratch, trial, 0o600)
            immutable()
            require(digest(fd, pin.size) == value and header(fd, pin.claim_uid, True) == start)
            guard(fd)
            check_path(image, base, 0o400)
            require('i' in run('lsattr', '-d', base).split()[0])
            # Persistent one-shot intent, even on a lost response or partial replay.
            with closing_fd(directory / 'attempt', os.O_CREAT | os.O_EXCL | os.O_WRONLY) as marker:
                require(os.write(marker, value.encode()) == len(value))
                os.fsync(marker)
            sync_dir(directory)
            c.put(proof / (ns + '-intent'), value.encode())
            replay(fd, True)
            header(fd, pin.claim_uid, False)
            immutable()
            guard(fd)
    guard(None)
    result = dict(namespace=ns, pins=evidence['pins'], fresh=evidence['fresh'], original=value, finished=time.time())
    c.put(proof / (ns + '-clean'), json.dumps(result).encode())
    print('Verified', ns, 'journal and read-only check; original SHA256', value, flush=True)


def main(ns, encoded, expected):
    require(os.geteuid() == 0 and ns in ('test', 'joyride'))
    pins = base64.b64decode(encoded, validate=True)
    spec = c.decode(pins)
    c.validate(spec, None)
    proof = c.ROOT.with_suffix('.maintenance-' + spec['controller'])
    raw = private(proof, ns + '-window')
    require(sha(raw) == expected)
    evidence = c.decode(raw)
    pin = gate(ns, spec, pins, evidence, proof)
    attach = SimpleNamespace(**runpy.run_path('/usr/local/sbin/eyrie-attach'))
    directory = TMP / evidence['directory']
    require(re.fullmatch(r'joyride-[a-z0-9-]+-' + ns, evidence['directory']))
    var = run('findmnt', '-nro', 'SOURCE', '-T', TMP)
    require(var.startswith('kestrel/crypt/') and run('zfs', 'list', '-Ho', 'encryption,keystatus', var).split() ==
            ['aes-128-gcm', 'available'])
    with ExitStack() as stack:
        paths = [c.STORE, c.STATE / 'attacher.lock'] if ns == 'test' else []
        paths.append(RUN / ('eyrie-zvol-' + pin.guid + '.lock'))
        locks = []
        for path in paths:
            lock = stack.enter_context(closing_fd(path))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locks.append(lock)
        source = device_for(pin, evidence['device'])
        number = source.lstat().st_rdev

        def guard(fd):
            require(private(proof, ns + '-window') == raw and gate(ns, spec, pins, evidence, proof) == pin)
            require(not os.path.lexists(proof / (ns + '-clean')))
            controller(ns, spec, pins, evidence, proof, attach)
            require(device_for(pin, evidence['device']) == source and source.lstat().st_rdev == number)
            if fd is not None:
                require(os.path.samestat(source.lstat(), os.fstat(fd)) and os.fstat(fd).st_rdev == number)
            local_users(source, number, fd)
            # Keep a non-exclusive anchor. e2fsck opens O_RDWR|O_EXCL itself, including reopens.
            with closing_fd(source, os.O_EXCL) as probe:
                require(os.fstat(probe).st_rdev == number)
            for path, lock in zip(paths, locks):
                info = path.lstat()
                require(os.path.samestat(info, os.fstat(lock)) and not info.st_uid and not info.st_mode & 0o022)
                require(path == c.STORE or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1))
            if directory.exists():
                require(run('findmnt', '-nro', 'SOURCE', '-T', directory) == var)

        window(ns, pin, directory, proof, evidence, source, locks, guard)


if __name__ == '__main__':
    os.umask(0o077)
    os.environ.clear()
    os.environ.update(PATH='/usr/sbin:/usr/bin:/sbin:/bin', LC_ALL='C')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    main(*sys.argv[1:])