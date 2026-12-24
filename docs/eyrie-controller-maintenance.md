# Mixed-boot block controller maintenance

**Controller half only.** Use with the independently qualified Kite worker
procedure, original retained ledger, and one operator. Not a reboot, journal
writer or startup automation. No interruption until independent combined
review and exact-tree CI pass, backups are verified and the worker shutdown,
PDB, watchdog, cleanup-only and reactivation gates are demonstrably viable.
A blocked worker is a stop, not permission to change CSI or systemd timeouts.
Do not replay controller boot, prepare, pair, drain or restore. No Kestrel
reboot, shared router pause, manual unmount, force, finalizer edits, database
edits, key rotation, NFS interruption or unrelated service changes.

## Before interrupting anything

Run `python3 -B scripts/roost-canary/check_controller_maintenance.py -v` on
both the candidate and integrated branch. The tests use temporary SQLite,
the real attachment, independent slot, writer fence/flush, cold probe,
release, renewal validation and restart logic with simulated kernel, API,
unit and credential exchange boundaries. They do not prove a live shutdown.
Verify the reviewed `eyrie_controller.py` is available under
`/usr/local/lib/eyrie-storage` through the approved delivery path **without
restarting services**. Match installed sources, service fragment and retained
configuration to those reviewed. The running invocation must still be the
original, not a new process using a cold-start marker. Fail closed on drift.

From the Nest Bolt project, use Bash, the unchanged private pins file and
inventory escalation. Run each command separately; never batch mutations.
`seal` requires all three original Pods and protected VAs still present.
It tests access (including one short-lived TokenRequest), reads the active
ledger without changing it and seals the pins, bundle and keys in private
Kestrel tmpfs. It does not touch the active token. It is one-shot.

```bash
set -euo pipefail
pins=$(base64 -w0 "${P:?absolute original pins path}")
series=$(jq -er .series "$P")
old_controller=$(jq -er .controller "$P")
ctl() {
  bolt script run scripts/roost-canary/controller_maintenance.py "$1" "$2" "$pins" --targets kestrel --run-as root
}
bolt inventory show kestrel --detail --format json
bolt command run 'id -un && hostname -f' --targets kestrel --stream
ctl seal -
```

Verify Kestrel's operator kubeconfig remains accessible to `joy` via
`runuser` and points to the pinned Eyrie cluster. The helper uses it only
for namespace Pod lists and cluster identity, not writes. Keep it private.
The service account only gets named Pods. Verify there are no alternate
PVs, inline devices, hostPath or raw users of these allocations. Check
Kestrel ZFS health, sync, headroom, allocation GUIDs, device identities,
current MariaDB-only target and sole initiator. Confirm renewal is healthy
throughout shutdown. Keep the original controller running; loss of API
access is not disconnection. Preserve its invocation journal.

## Worker handoff and normal MariaDB release

* Check the worker series, both retained peer keys against their controller
  copies under private custody, the complete durable spent sets on Kite and
  Eagle and exact original Kite attachment membership. Preserve every marker.
  Verify all three worker Pod, disk, SID, sequence and mount identities and
  the original worker invocation. Do not print credentials or receipts.
* Park clients, automation and replacement reconcilers, use CNPG hibernation,
  prove clean MariaDB shutdown and stop all consumers. Drain other workloads
  normally. Require verified persistent publisher inhibition, graceful worker
  exit and the worker procedure's safe reboot gates; no forced cleanup.
* Keep Kite cordoned and normal publication inhibited through the offline
  TEST window. Independently verify a new kernel boot ID through inventory
  Bolt and the same Node UID reporting it. Verify both workers have no
  surviving sessions, devices, mounts, namespaces, open users or queued
  publishes. Eagle must remain idle for this group. Only qualified old-UID
  unpublish-only cleanup may run; stop it before reactivation. Verify replay
  histories unchanged. Never start a publisher to clear a stalled deletion.
* Confirm all old Pods gone, no replacements and the old protected VAs
  deleting. If not, stop. Let the original `eyrie-attach` observe the exact
  deleting MariaDB VA and `Writer.disconnected()`. Its normal exit from the
  publication disables the portal, checks the ACL again, fsyncs the original
  device, revokes the ACL, commits the fence, releases status and protection,
  forgets the reservation and tears down the target. The earlier TEST slot
  failure makes the series exit **failed**, not drained. Require the original
  invocation, `Result=exit-code`, status 1, PID 0, empty cgroup, no pending
  jobs, matching journal and empty backend. Never stop the unit to get here.

```bash
bolt command run 'cat /proc/sys/kernel/random/boot_id' --targets kite --stream
fresh=$(kubectl get node kite -o jsonpath='{.status.nodeInfo.bootID}')
# Compare manually to the independent kernel read and original pins first.
bolt command run "journalctl -b --no-pager -o cat _SYSTEMD_INVOCATION_ID=$old_controller" --targets kestrel --run-as root
ctl status "$fresh"
```

Every post-boot call holds the original `attacher.lock`, verifies the failed
invocation and empty LIO and uses the retained bootstrap exchange for a fresh
15-minute token. This works across arbitrarily long parked intervals without
replaying cold restore. It atomically replaces only the tmpfs service token,
including on `status`, and checks the pinned cluster and renewal claims.
An uncertain exchange, leftover temp file or invalid authority stops the
operation. Do not retry uncertain requests automatically.

`status` reports `live` for an **unfenced reservation**, not a live session.
Normal result: default `gone`, both Joyride namespaces `live`. Require
`Published` and `Fenced and released` for the original MariaDB VA. If the
original slot instead failed after a proven durable fence and only its API
release is partial (`fenced` or `missing`), inspect the failure and use
`ctl finish-maria "$fresh"` before proceeding. This repeats no flush or
cold fence. A current-boot unfenced MariaDB reservation, failed flush,
unexplained disappearance, ambiguous grant or residual target is a hard stop.

## Separate cold fences and releases

Both original Joyride reservations must retire before normal startup can pass
`idle()`. This does **not** allow production journal replay or publication.
After each call verify the reported phase and backend emptiness. Expected
progress per namespace: `live` → `fenced` → `gone`.

```bash
ctl fence-test "$fresh"
ctl status "$fresh"
ctl release-test "$fresh"
ctl status "$fresh"
ctl fence-joyride "$fresh"
ctl status "$fresh"
ctl release-joyride "$fresh"
ctl offline "$fresh"
```

The exclusive backstore never maps a LUN. Only the original prior Kestrel
boot witness can enter grouped cold fencing. Release reacquires the volume
lease and uses the existing UID/resourceVersion-protected attacher. On a
lost response, reconcile with `status` first. Never repeat a committed fence.
If `fenced`, repeat only that release after examining the state; an already
false status skips the status PATCH. If `missing`, the same release requires
its prior intent, exact fenced identity, fresh exclusive probe, complete list
and named 404; only then can normal ledger retirement complete with no PATCH.
`gone` needs no retry. Missing protection on an existing object, replacement,
partial API visibility or loss of sealed evidence means stop. Never infer a
fence from a 404. Never delete or recreate the proof or spent directory.

## Offline windows and activation order

`offline` is a checkpoint, **not a continuing lock**. The parent owns the
separately reviewed journal runner. It must hold the original per-GUID flock
(`/run/eyrie-zvol-<guid>.lock`, exclusive nonblocking, same inode as
`eyrie_lio.backstore`) from before final verification until postchecks. For
TEST additionally hold `/var/lib/eyrie-controller/attacher.lock` first and
recheck failed controller, no reservations, no LIO and inhibited workers
under lock. Do not call `ctl` recursively while holding its locks.

For **each** volume independently, before any write: match original cluster,
Bound Retain PVC/PV, namespace, GUID, size, resolved zvol, major:minor, ext4
UUID and superblock. Exclude aliases, other openers, holders, sessions, LUNs,
mounts in all namespaces, competing maintenance and replacement workloads.
Check exclusive device access. Verify backups and an immutable root-only
pre-replay image on encrypted storage with identical full-length source and
image digests. Rehearse on a distinct private copy, never on the immutable
image. Require the expected journal-only result and clean read-only checks.
Repeat exclusion and source digest checks immediately before the original.
Only the parent may run `e2fsck -E journal_only` on the exact verified offline
device, with a supervised PTY and no answers, followed by `e2fsck -fn` and
superblock/UUID/feature verification. Stop on prompts, errors, unexpected
changes or further repair needs. Never mount for inspection. Do **TEST only**
now. Verify MariaDB separately with clean shutdown evidence and offline
read-only filesystem checks; do not replay its journal.

After TEST passes, keep production hibernated and every consumer parked.
Recheck both workers, spent sets, boot IDs, pins and zero old VAs. Archive the
failed unit evidence externally. Stage without starting:

```bash
ctl offline "$fresh"
ctl rearm "$fresh"
```

The helper reconstructs complete template slots with the unchanged peer keys,
archives the consumed runtime under `/run/eyrie-attach.maintenance-$old_controller/spent`
and promotes a verified tree with **no** `cold-start`, `started`, `drain` or
`start-requested`. A crash between the two renames permits only the same
`rearm` after checking the archive and pending tree; a partial build before
archival stops. No shared NFS config or service is restarted. Do not start if
any old Pod, VA, queue, hidden mount or publisher state has reappeared.

With fresh token lifetime remaining, use the qualified worker restoration
procedure once. Verify unchanged retained keys and spent markers, new worker
invocation, expected Node and CSINode UIDs, driver registration and group
capacity on both eligible workers, empty sessions and no unexpected admission.
Recheck controller staging and parked workloads. The normal series wrapper
requires `inactive`; after retaining failure evidence, acknowledge only the
already exited unit's failed state (not a host reset or restart). Run the
normal start once, immediately after checking inactive and PID 0:

```bash
bolt command run 'systemctl reset-failed eyrie-attach.service' --targets kestrel --run-as root
bolt command run 'systemctl show eyrie-attach.service -p ActiveState,MainPID' --targets kestrel --run-as root
bolt plan run nest::eyrie::production::series host=kestrel action=start series="$series" invocation=none
# Set new to the exact returned invocation, distinct from old.
bolt plan run nest::eyrie::production::series host=kestrel action=status series="$series" invocation="${new:?}"
```

Do not repeat a lost start. Inspect the new invocation, markers and journal;
verify ongoing token renewal, no grants before workload admission and NFS
continuity. Restore MariaDB and its clients only after its own clean checks.
For each activation verify a fresh scheduled Pod and VA UID, correct retained
template, peer, new spent marker, single writer and filesystem identity.
The group is not a per-slot admission switch: the parent must maintain
hibernation and exclude all competing reconcilers. Never unpark both at once.

1. **TEST**: resume only `test/joyride-test-cnpg-1` via its owning Cluster.
   Check recovery completion, primary readiness, RW mount, WAL and durable
   commit/readback, service endpoints, backups, then application and worker
   health. Require production still hibernated and no production VA or target.
2. **Production**: only after all TEST gates, establish a new volume-specific
   offline window for `joyride/joyride-cnpg-1`. TEST may remain active. Do
   not take its controller lock, stop TEST or reuse the global `offline`
   assertion. Hold the production GUID lock; independently check the active
   invocation, absent production reservation and VA, no consuming Pods, no
   production LIO storage object, target, session or worker mapping and only
   independently verified unrelated mappings. The running controller cannot
   acquire the same GUID lease; any attempted admission is a stop. Repeat
   **all** per-volume image, rehearsal, exclusion and journal gates above.
   Only after clean postchecks release the lease and resume production through
   its Cluster, then verify the same database, application and worker gates.
   No billing, release or data restoration actions are part of this procedure.
