# One Joyride journal window at a time

This is the offline step in [controller maintenance](eyrie-controller-maintenance.md),
not an installer, service controller, or a general repair command. Only the parent
operator may run it on Kestrel, after independent GO on the combined tree and
passing exact CI. No interruption for qualification. No MariaDB replay. Keep
unrelated services running; resume Vaultwarden promptly after its own gates.

## Disposable qualification (repository root)

```bash
TMPDIR=$PWD python3 -B scripts/roost-canary/check_journal_maintenance.py -v
TMPDIR=$PWD PYTHONPATH=scripts/roost-canary python3 -B -c '
import subprocess, check_controller_maintenance as f, unittest
d = {"__name__": "offline"}
exec(compile(subprocess.check_output(["git", "show", "bce243d34c2eba1ad7b530fac13c704b27fa6e57:files/scripts/eyrie-attach"]), "installed", "exec"), d)
f.attach = f.NS(**d)
import check_journal_maintenance as j
unittest.main(module=j, argv=["offline", "Gates", "-v"])'
```

The fixture creates regular files, commits a debugfs journal transaction, checks
its payload after real replay, and verifies clean state. Kernel devices, immutable
attributes, LIO, systemd, credentials, remote evidence and Kubernetes are simulated.
The second command changes only the attacher source. The maintenance controller
module with grouped fencing must already be available to the helpers; never
restart the running service to change it. Verify the installed e2fsprogs (tested
with 1.47.4), Python, rtslib, ZFS and operator API access before interruption.

## Mandatory independent checks

1. Follow [worker maintenance](eyrie-worker-maintenance.md) and the controller
   sequence through `offline`. Require the sealed original inventory, clean
   shutdown, normal flush and detach, no timeout escalation, exact inhibited
   boot, complete namespace and process checks on **both** peers, and separate
   controller fence and retirement for each claim. A lost response, ambiguous
   admission, stale boot, unresolved users or a missing proof is a stop.
2. For the selected claim require operator hibernation, no alternate PV, raw,
   hostPath, inline, stale worker disk/session, pinned namespace, swap, open
   consumer or competing administrator. Check direct boot against Node, retained
   keys, all worker session inventories and complete API lists. Exclude privileged
   raw access and other maintenance continuously. On Kestrel require initial
   PID and mount namespaces, complete procfs/configfs visibility, healthy pool,
   independently pinned allocation, resolved path and device numbers, standard
   sync, encrypted `/var/tmp` and ample headroom. Verify retained backup objects
   and archive integrity against the correct pre-outage generation; verify the
   unchanged protected recovery point again for each window. No restore.
3. TEST first: all slots offline, publishers inhibited, controller failed as
   expected. Use the retained TEST immutable original and its **independently
   recorded** SHA256, not a new digest accepted from the current disk. The
   runner makes a new private trial, not a reuse of a previous clean trial.
4. After TEST success verify the receipt and kernel/pool logs. Only then follow
   controller rearm, worker activation and normal series startup. Keep production
   hibernated without a VA. Verify TEST's new single writer, RW mount, PostgreSQL
   recovery and primary readiness, WAL, durable commit and independent readback,
   endpoints, backup health, application and worker. Verify MariaDB independently
   if resumed. **Only now** prepare production evidence and run `joyride`; no
   earlier production image or rehearsal. Keep watching TEST and the exact new
   controller and peer invocations. No production admission until clean readback.
   Resume only through the owning Cluster, then repeat the service checks.

## Private inputs

Use the unchanged pins bytes from controller `seal`. Prepare separate root-only
JSON files (each at most 4096 bytes, no duplicate keys) outside source control.
Use the actual observations, not fixture values. All hashes are lowercase SHA256
of exact bytes. Times are Unix seconds on synchronized clocks. For namespace
`N` (`test` or `joyride`), prepare:

* `N-backup` and `N-worker_fence`: each has `pins` (pins hash), `fresh` (new
  Kite boot UUID), `claim_uid`, `guid` (decimal string), `verified` (true),
  `checked` (verification time) and `evidence_sha256` (hash of the corresponding
  private verification transcript). Bind each to the selected allocation. Keep
  the actual evidence private. The operator must verify these remote facts;
  the runner checks receipt contents and hashes, not remote archives or workers.
* `N-window`: same `pins`, `fresh`, `claim_uid`, `guid`, plus `namespace`,
  `observed` (after both checks, within 900 seconds; expires after one hour),
  `backup_sha256` and `worker_fence_sha256` (hashes of those two files),
  `backup_verified` and `admission_inhibited` (both true for this volume),
  `device` (array: canonical `/dev/zd…` string, integer major, integer minor on
  Kestrel, **not** the worker address), and `directory` (basename under
  `/var/tmp`, `joyride-<lowercase letters, digits or hyphens>-N`). TEST requires
  `original_sha256` and the existing private directory containing `original.img`.
  Production normally requires a nonexistent directory; see the exception below.
* Production additionally needs `test_clean_sha256` (hash of `test-clean` in
  the controller proof directory), `test_health_sha256` (operator's independently
  verified service transcript hash), `test_health` (object with `primary`, `wal`,
  `durable_readback`, `service`, `app`, `worker` all true), `invocation` (new
  attacher ID), and `active`. This object has key `test` and, only if serving,
  `default`. Each value has `node`, `pod` (new UID), `attachment` (new VA UID)
  and `device` (Kestrel array as above). Bind the health observations to these
  exact peers and the TEST receipt. Do not reuse evidence across transitions.

## Parent-only execution

From the prepared Bolt project, set `P` to the sealed local pins file and `E`
to the private local evidence directory. Use a verified root-owned private
staging directory so the two reviewed helpers are siblings. Verify local and
remote hashes and modes. Disable transport retries and ensure the configured
execution deadline comfortably exceeds the entire copy, rehearsal and check.
Never run the following as a batch across namespaces.

```bash
set -euo pipefail
pins=$(base64 -w0 "${P:?}")
old=$(jq -er .controller "$P")
[[ $old =~ ^[a-f0-9]{32}$ ]]
proof=/run/eyrie-attach.maintenance-$old
stage=$proof/journal
rootcmd() { bolt command run "$1" --targets kestrel --run-as root; }
rootcmd "mkdir -m 0700 '$stage'"
for f in controller_maintenance.py journal_maintenance.py; do
  bolt file upload "scripts/roost-canary/$f" "$stage/$f" --targets kestrel --run-as root
  sha256sum "scripts/roost-canary/$f"
  rootcmd "stat -c '%u %a' '$stage/$f'; sha256sum '$stage/$f'"
done
stage_inputs() {
  local n=$1 f
  [[ $n == test || $n == joyride ]]
  for f in "$n-backup" "$n-worker_fence" "$n-window"; do
    bolt file upload "${E:?}/$f" "$stage/$f" --targets kestrel --run-as root
    sha256sum "$E/$f"
    rootcmd "install -m 0600 '$stage/$f' '$stage/$f.private' && ln '$stage/$f.private' '$proof/$f' && unlink '$stage/$f.private' && sha256sum '$proof/$f'"
  done
}
journal_once() {
  local n=$1 hash
  [[ $n == test || $n == joyride ]]
  hash=$(sha256sum "${E:?}/$n-window" | cut -d' ' -f1)
  rootcmd "/usr/bin/python3 -IB '$stage/journal_maintenance.py' '$n' '$pins' '$hash'"
  rootcmd "sha256sum '$proof/$n-clean'"
}
stage_inputs test
```

After matching every hash and reviewing inputs and live gates:

```bash
journal_once test
```

After rearm and **all** independent TEST health gates above:

```bash
stage_inputs joyride
```

Recheck inputs and live gates before the separate command:

```bash
journal_once joyride
```

## Exclusion and stop behavior

TEST holds the store, attacher and exact GUID flocks, repeating controller
`offline` (including its token refresh). Production holds **only** its own GUID
flock and verifies active peer receipts, ledger, VA, Pods, kernel mappings and
attacher PID ownership of the global and serving GUID flocks in `/proc/locks`.
Locks must already exist from fencing. The runner keeps the source inode open,
checks all task mounts, FDs, holders and exclusive access at boundaries, and
passes the anchor via `/proc/self/fd`. Linux `O_EXCL` is not a barrier to arbitrary
raw opens. Do not hold a second exclusive block claim across e2fsck: the tool
opens `O_RDWR|O_EXCL` itself and can close and reopen during replay. Continuous
exclusion depends on the independent worker fence, trusted local writer freeze,
inhibited admission and same-inode GUID lease through postchecks. No untrusted
root or alternate ingress is supported.

Only `e2fsck -E journal_only` runs writable by default. The PTY receives no
answers. Keep its master open through child exit (including an inherited copy);
EOF can select the default answer. Investigate a stalled process without closing
its terminal, killing it or retrying. Require
exit zero, expected journal recovery output, fsync, `e2fsck -fn` with all five
passes and clean UUID/superblock, zero journal start and cleared recovery and
orphan flags. No automatic repair or repeat. The durable `attempt` file and `N-intent` in the proof directory precede
original replay. Any discrepancy, stalled child, partial output, missing success,
transport loss or uncertain write means stop, keep admission closed, inspect
processes and locks without intervention, and preserve all images, markers and
proofs. Do not clear a marker, change directory to retry, signal a child, force
an unmount, restore, or progress to another volume.

### One approved production summary exception

The TEST exception is retired. Only for the independently approved production
preimage, after clean isolated proof, review, CI and fresh gates, preserve the
existing private directory, immutable `original.img` and `journal-trial.img`.
Require no intent, attempt or summary trial. Preserve superseded receipts.
Set `original_sha256` to the verified immutable image digest and `summary` in
`joyride-window` to `joyride-free-blocks-1886083-to-1886081-inodes-522710-to-522711`.

The new trial and then original must match the complete read-only checker
report and retained replay bytes except the independently pinned, checksum-
validated primary superblock. Write that superblock exclusively once, changing
only free blocks from 1886083 to 1886081, free inodes from 522710 to 522711
and libext2fs CRC32C. Require exact byte readback, unchanged remaining image,
exact clean checker transcript and clean header. Any deviation stops.
Remove this path after the approved generation is recovered.
