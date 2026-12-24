"""Single-owner reconciliation. Keep this database with the storage recovery set.

Use a private local state directory, never a volume served by this controller.
Restore only with the original cluster. An ambiguous publication without a PV
requires operator reconciliation; never replace a possibly released volume.
"""
import fcntl
import json
import sqlite3
import subprocess
import uuid
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
from pathlib import Path

from eyrie_provision import capacity_mib, check_transport, expand, provision, require


@contextmanager
def ledger(directory):
    directory = Path(directory)
    with (directory / 'controller.lock').open('a') as lock, closing(sqlite3.connect(directory / 'claims.db')) as db:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS claims (uid TEXT PRIMARY KEY, identity TEXT NOT NULL, '
                   'size INTEGER NOT NULL, guid TEXT, pv TEXT, target INTEGER)')
        db.execute('CREATE TABLE IF NOT EXISTS attachments (guid TEXT PRIMARY KEY, claim TEXT UNIQUE NOT NULL, '
                   'identity TEXT UNIQUE NOT NULL, fenced INTEGER NOT NULL CHECK(fenced IN (0,1)))')
        db.execute('CREATE TABLE IF NOT EXISTS attachment_boot (identity TEXT PRIMARY KEY, boot TEXT NOT NULL)')
        yield db


def binding(db, ticket, environment, storage_class):
    row = db.execute('SELECT identity,size,guid,pv,target FROM claims WHERE uid=?', (ticket.claim_uid,)).fetchone()
    if row is None:
        raise RuntimeError('unknown attachment claim')
    require(ticket.volume == 'pvc-' + ticket.claim_uid)
    identity, size, guid, pv, target = row
    fields = [environment, ticket.driver, storage_class, ticket.namespace, ticket.claim, None]
    require(type(ticket.ext4) is bool)
    if ticket.ext4:
        fields.append('ext4')
    require(json.loads(identity) == fields)
    require(target is None and guid and pv and guid == ticket.guid and pv == ticket.pv_uid)
    require(capacity_mib(size) == {'storage': ticket.capacity})
    record = asdict(replace(ticket, receipt=None))
    if not ticket.ext4:
        del record['ext4']  # Preserve existing raw attachment identities.
    return json.dumps(record, sort_keys=True)


def forget(db, ticket, identity):
    with db:
        result = db.execute('DELETE FROM attachments WHERE guid=? AND claim=? AND identity=? AND fenced=1',
                            (ticket.guid, ticket.claim_uid, identity))
        require(result.rowcount == 1)
        db.execute('DELETE FROM attachment_boot WHERE identity=?', (identity,))


def boot_id():
    value = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    require(str(uuid.UUID(value)) == value)
    return value


@contextmanager
def serve_attachment(directory, api, environment, storage_class, ticket, enable, fence, *, previous_boot=None, grouped=False):
    """Reserve the published allocation before the first possible backend effect.

    Caller pins cluster and node and holds the backend lease. Never hold
    the global ledger lock over the lifetime of a mounted volume.
    """
    with ledger(directory) as db:
        identity = binding(db, ticket, environment, storage_class)
        if previous_boot is not None:
            # Caller holds attacher.lock and the freshly verified exclusive
            # backstore. Continue only the original published session, never
            # a pending, deleting, already fenced or pre-witness reservation.
            require((environment, storage_class) == ('production', 'roost-production-block'))
            require(ticket.namespace in (('default', 'joyride', 'test') if grouped else ('default',)))
            require(ticket.ext4 and ticket.receipt is not None and str(uuid.UUID(previous_boot)) == previous_boot)
            current = boot_id()
            require(previous_boot != current)
            ticket._protected(api, False, True)
            with db:
                result = db.execute('UPDATE attachment_boot SET boot=? WHERE identity=? AND boot=? AND EXISTS '
                                    '(SELECT 1 FROM attachments WHERE identity=? AND guid=? AND claim=? AND fenced=0)',
                                    (current, identity, previous_boot, identity, ticket.guid, ticket.claim_uid))
                require(result.rowcount == 1)
        else:
            with db:
                db.execute('INSERT INTO attachments VALUES (?,?,?,0)', (ticket.guid, ticket.claim_uid, identity))
                db.execute('INSERT INTO attachment_boot VALUES (?,?)', (identity, boot_id()))

    def confirm(pin):
        require(pin is ticket and fence(pin) == ticket.uid)
        with ledger(directory) as db, db:
            result = db.execute('UPDATE attachments SET fenced=1 WHERE guid=? AND claim=? AND identity=? AND fenced=0',
                                (ticket.guid, ticket.claim_uid, identity))
            require(result.rowcount == 1)
        return ticket.uid

    if previous_boot is None:
        with ticket.serve(api, enable, confirm):
            yield
    else:
        try:
            ticket._protected(api, False, True)
            require(enable(ticket) == ticket.uid)
            ticket._protected(api, False, True)
            yield
            ticket._protected(api, True, True)
        finally:
            confirm(ticket)
        ticket.release(api, ticket.uid)
    with ledger(directory) as db:
        forget(db, ticket, identity)


def cold_fence(directory, api, ticket, previous_boot, probe, *, group=()):
    """Require independent cold-start evidence and exclusive backend possession.

    Caller owns attacher.lock, pins the live ledger and original ticket and
    supplies the Kestrel backend probe. Never release or regrant here.
    """
    require(ticket.ext4 and ticket.receipt is None)
    if group:
        from eyrie_block import DRIVER, validate_group
        validate_group(group, 'kite')
        require(len(group) == 3 and ticket.node == 'kite' and ticket.driver == DRIVER)
        require((ticket.namespace, ticket.claim) in (('test', 'joyride-test-cnpg-1'), ('joyride', 'joyride-cnpg-1')))
        pin, = [item for item in group if item.claim_uid == ticket.claim_uid]
        require((pin.guid, pin.pv_uid, pin.volume) == (ticket.guid, ticket.pv_uid, ticket.volume))
        require(capacity_mib(pin.mib) == {'storage': ticket.capacity})
    else:
        require(ticket.namespace == 'default')
    require(str(uuid.UUID(previous_boot)) == previous_boot != boot_id())
    with ledger(directory) as db:
        identity = binding(db, ticket, 'production', 'roost-production-block')
        row = db.execute('SELECT boot, size FROM attachments a JOIN attachment_boot b ON a.identity=b.identity '
                         'JOIN claims c ON c.uid=a.claim WHERE a.identity=? AND a.guid=? AND a.claim=? AND a.fenced=0',
                         (identity, ticket.guid, ticket.claim_uid)).fetchone()
        require(row and row[0] == previous_boot)
        with probe(ticket, row[1] << 20) as fenced_uid:
            require(fenced_uid == ticket.uid)
            ticket._bound(api)
            attached = api(ticket.path).get('status', {}).get('attached', False)
            ticket._protected(api, True, attached)
        with db:
            result = db.execute('UPDATE attachments SET fenced=1 WHERE identity=? AND guid=? AND claim=? AND fenced=0',
                                (identity, ticket.guid, ticket.claim_uid))
            require(result.rowcount == 1)


def resume_release(directory, api, environment, storage_class, ticket):
    """Finish an interrupted release under the backend lock. Never regrant."""
    with ledger(directory) as db:
        identity = binding(db, ticket, environment, storage_class)
        row = db.execute('SELECT fenced FROM attachments WHERE guid=? AND claim=? AND identity=?',
                         (ticket.guid, ticket.claim_uid, identity)).fetchone()
        require(row == (1,))
        ticket.release(api, ticket.uid)
        forget(db, ticket, identity)


def allocator(environment, kind, operation, uid, size, guid):
    args = ['/usr/local/sbin/eyrie-allocate', operation, environment, kind, uid, str(size)]
    if guid is not None:
        args.append(guid)
    # Only initialization scans every byte. Budget 16 MiB/s plus setup.
    timeout = 60
    if kind == 'ext4' and operation == 'create':
        timeout = 120 + (size + (16 << 20) - 1) // (16 << 20)
    receipt = json.loads(subprocess.check_output(args, timeout=timeout))
    parent = 'block' if kind in ('zvol', 'ext4') else kind
    require(receipt['dataset'] == f'roost/eyrie/{environment}/{parent}/pvc-{uid}')
    return receipt


def reconcile(directory, api, environment, driver, storage_class, namespace, claim, uid, mib,
              *, wired_integrity=False, server=None, restore=None, backend=allocator, ext4=False, class_uid=None):
    """Reconcile a policy-selected claim. restore is an independently pinned
    (PV UID, ZFS GUID) pair for verified import, never inferred from the API.
    All attachment changes must hold the same controller lock.
    """
    require(environment in ('test', 'production'))
    require(type(ext4) is bool and (not ext4 or server is None))
    kind = 'files' if server is not None else ('ext4' if ext4 else 'zvol')
    check_transport(server, wired_integrity)
    fields = [environment, driver, storage_class, namespace, claim, server]
    if wired_integrity:
        fields.append('krb5i')
    if ext4:
        fields.append('ext4')
    identity = json.dumps(fields)
    args = (driver, storage_class, namespace, claim, uid)
    with ledger(directory) as db:
        row = db.execute('SELECT identity,size,guid,pv,target FROM claims WHERE uid=?', (uid,)).fetchone()
        if row is None:
            size = mib
            pv, guid = restore if restore is not None else (None, None)
            target = None
        else:
            stored, size, guid, pv, target = row
            require(stored == identity and (restore is None or (pv, guid) == restore))

        def save(current, dataset, volume, goal=None):
            with db:
                db.execute('INSERT OR REPLACE INTO claims VALUES (?,?,?,?,?,?)',
                           (uid, identity, current, dataset, volume, goal))

        def allocate(key, amount, expected):
            require(key == uid and amount == size << 20 and expected == guid)
            if guid is None:
                require(row is None and restore is None and pv is None)
                result = backend(environment, kind, 'create', uid, amount, None)
                require(result['quota'] == amount)
                save(size, result['guid'], None)
                return result
            return backend(environment, kind, 'verify', uid, amount, guid)

        if target is not None or mib != size:
            require(not ext4)  # A zvol resize alone does not grow a filesystem.
            require(not db.execute('SELECT 1 FROM attachments WHERE claim=? OR guid=?', (uid, guid)).fetchone())
            require(pv and guid and restore is None and mib > size and target in (None, mib))

            def grow(key, amount, expected):
                require((key, amount, expected) == (uid, mib << 20, guid))
                save(size, guid, pv, mib)
                return backend(environment, kind, 'grow', uid, amount, guid)

            result = expand(api, grow, *args, pv, guid, size, mib, wired_integrity=wired_integrity, server=server, class_uid=class_uid)
            save(mib, guid, pv)
            return result

        binding = (pv, guid) if pv else None
        result = provision(api, allocate, *args, size, wired_integrity=wired_integrity, server=server, binding=binding,
                           ext4=ext4, class_uid=class_uid)
        if pv is None or row is None:
            save(size, result['spec']['csi']['volumeAttributes']['guid'], result['metadata']['uid'])
        return result
