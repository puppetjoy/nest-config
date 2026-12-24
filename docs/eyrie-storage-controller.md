# Kestrel retained volume controller

Installation alone does not authorize allocations, start a timer, register a
CSI driver, export files or grant block access. The supervisor reconciles one
explicit set of claims per invocation. It is not an attachment service.

## Inputs

Use a dedicated root-owned `/etc/eyrie-controller` directory (0700) with
regular files `ca.crt`, `token` and `policy.json` (0600). Replace tokens by
atomic rename. Keep `/var/lib/eyrie-controller` (0700, root) on durable local
storage independent of the cluster. Never share this state between clusters.

The JSON policy contains `host` (TLS name or IPv4 address), `port` (integer),
`cluster_uid` (independently verified kube-system namespace UID), `environment`
(`test` or `production`) and a nonempty array `claims`. Each entry names
`namespace`, `claim`, `uid` (PVC UID), `driver`, `storage_class` and a whole
number `ceiling_mib`. Set `server` only for shared files. Recreating a claim
requires a new admission. Removing an admission does not revoke a grant or
release storage.

For a claim that does not exist yet, set `uid` to `first` and supply
`namespace_uid` and `class_uid` from independent reads. Grant get on the
named namespace as well. Only use this in a namespace where trusted writers
control PVC creation: anyone able to create the named claim can occupy the
slot. No wildcard or PVC list permission is needed. A sweep can start before
creation; missing claims report errors and retry on the next pass.

The first eligible Pending claim reserves its namespace/name, policy and UID
in `claims.db` before allocation. The slot survives a failed allocation and
rejects replacement UIDs and policy changes, even after restart. It cannot
adopt a bound volume or reuse a name from the claims ledger. Investigate a
rejected slot offline; use a new name or an independently validated exact
UID admission. Never reset the ledger to retry or start with an empty one
after recovery. Keep the admissions table with the rest of the database.

Grant read access to kube-system namespace metadata, named claims and storage
classes, and PV listing. Creating PVs requires cluster-wide create permission;
RBAC cannot constrain that verb to a resource name. Do not grant it until
admission enforcement restricts the allowed publications. Expansion also needs
attachment listing, named PV get and patch, and named PVC status patch. No
Secret reads, node writes or delete rights are required.

## Single-writer filesystems

Set `ext4: true` in the local claim admission only for a ReadWriteOnce
Filesystem claim without `server`. Use the same flag on the attachment and
the LIO backstore. The default remains raw Block. A PVC cannot request a
format by changing its volume mode. Do not enable expansion for this class.

The allocator marks a new thick zvol `org.eyrie:format=pending` at creation.
It checks the kernel device mapping, GUID, size, exclusive access, signatures
and every byte before running mkfs. The filesystem UUID is the original PVC
UID. Only a checked filesystem becomes `ext4`. An interrupted initialization
leaves the volume quarantined: inspect it offline, never clear the marker to
retry formatting. Existing volumes are verified, not initialized. Keep the
private filesystem path separate from the raw device publisher.

## Shared files on the trusted wired LAN

Use `files.roost.eyrie` as the StorageClass provisioner and `nfs.csi.k8s.io`
as the admission and PV driver. This leaves allocation to Kestrel and mounts
to the existing node plugin. Using the node driver name on the class would
also send these claims to the cluster’s generic NFS controller. Do not
change existing classes or reinterpret prior bindings.

For new shared claims on the verified wired path to Kestrel set
`wired_integrity: true` in the local JSON admission. This publishes NFSv4.2
with `sec=krb5i` (authenticated and integrity protected, not encrypted).
Verify the wired route, peer, Kerberos identity and matching export policy
before mounting. Never use this setting on other networks. Omission preserves
`sec=krb5p` and the existing ledger identity. Block admissions cannot opt in.

The ledger pins the selection at allocation. Reconciliation and expansion
require the exact published options. Do not flip the flag on a bound volume
or use a fallback mount when Kerberos is unavailable.

## Wired block transport

`eyrie_lio.target(iqn, storage)` binds only Kestrel's wired address
`172.22.4.3:42460`. Use only on the trusted wired network, with the admitted
peer and route verified before starting. Both ends require CRC32C header and
data digests and mutual CHAP with fresh independent secrets per grant.
Digests detect transmission errors, not malicious modification. Neither
CHAP nor CRC32C encrypts the payload. Keep management traffic under TLS,
credentials out of Kubernetes objects and logs, and ZFS encryption enabled.

Use a unique target IQN per allocation. Hold the exclusive backstore lock
across the entire grant. A surviving kernel session outlives a controller
crash. Stop the old controller and block ingress before fencing the recorded
initiator. A policy mismatch, unexpected ACL or unreadable session state
must leave the target disabled. Never adopt the previous grant.

`Writer.fence` checks that the session is gone, then calls `fsync` on the
ZVOL descriptor held since target creation. Only a successful flush permits
ACL removal and generation rotation. On error, withhold the fence receipt
and keep the VolumeAttachment finalizer. Context teardown removes the target;
its absence is not a fence receipt. Reconcile the pinned allocation, data
and current VolumeAttachment before enabling another writer. Never restore
targets automatically at boot.

## Static ext4 session services

`eyrie-publish.service` on one worker and `eyrie-attach.service` on Kestrel
serve one admitted pod and one retained volume at a time. Neither starts at
boot or retries a grant. Installation supplies no admission, credentials or
Go executables. Before starting, verify the Stage1 `node` (ext4 endpoint)
and `registrar` binaries in `/usr/local/lib/eyrie-worker` against the build
receipt. For TEST, stage the qualified ARM64 files as `node` and `registrar`
under `build/eyrie-arm64/` in the Nest Bolt project. Run
`bolt plan run nest::eyrie::test::worker_binaries worker=eagle install=true`
and repeat for Kite with `worker=kite`. Omit `install` for verification only.
The plan checks both pinned hashes before installing either file, refuses
an existing mismatch and never starts registration. If upload fails, inspect
the exact private `.stage.*` directory before cleanup. Keep both original
Stage1 outputs offline for cold bootstrap. A rebuild with different bytes
needs fresh qualification and reviewed pins, not a local checksum override.

Use the host mount namespace for the frontend. Only the broker
unshares mount and network namespaces and creates tmpfs initiator databases.
Do not use a systemd mount sandbox for the entire worker service.

1. Verify the route, both host identities, empty target and session state,
   protected services and the original encrypted ledger mounted directly at
   `/var/lib/eyrie-controller`. Configure the controller as above with just
   the admitted ext4 claim and the **attacher** permissions below, not PV
   creation. Check the pod's node assignment, UID and claim independently.
2. Prepare root-only directories `/run/eyrie-publish` on the worker and
   `/run/eyrie-attach` on Kestrel. In both, `publication.json` contains only
   `node`, `claim_uid`, `pv_uid`, `pod_uid`, decimal string `guid` and integer
   `mib`. Supply the same fresh 32 random bytes as `pair` to both via a
   protected channel. Use regular files with mode 0600, never arguments or
   Kubernetes objects. Both ends consume the file before serving. Never
   replace inputs during a session or reuse a key after an error.
3. On Kestrel write the verified StorageClass UID to `class` without a
   trailing newline. Supply `consumer.json` with the admitted pod name
   (`pod`) and trusted `node_uid`, `csinode_uid` and `driver_uid` strings.
   Grant the attacher get on just that Pod, Node, CSINode and CSIDriver.
   Start both services. Kestrel waits up to 90 seconds for registration
   and the deterministic pending request, then pins its UID. It rejects
   existing finalizers, errors and stale identities, and rechecks the
   Pending pod and registration before reserving a writer. Only one PVC
   reference is supported. No pod listing or worker API token is needed.
   Check attached status, the mounted filesystem and actual application I/O.
4. Keep token rotation working while mounted. Read outages do not release
   a writer. Stop the pod normally and wait for unpublish, logout, deletion
   request, fence and release. Verify both services exited successfully,
   registration disappeared and the ledger, mounts and kernel sessions
   cleared. Remove residual inputs only after reconciliation. Stopping a
   service is not a safe substitute for unmounting a live filesystem.

### Two simultaneous workers

For a two-entry ext4 policy use one root-only `/run/eyrie-attach/pvc-<claim UID>`
directory per entry instead of flat controller inputs. Each has its own
publication, consumer, class and independent credential. Leave the workers'
single-volume layout unchanged. Never reuse a node, pod, claim, PV or GUID.
The attacher locks the cohort, starts only with an empty attachment journal
and clean LIO, then admits in policy order. A slow second registration can
delay processing a deletion by the first. Each deletion waits for its own
ACL to disconnect, not for unrelated targets. The service stays up until
both sessions finish; inspect individual results and reconcile on failure.
There is no automatic replacement or restart. Never stop the service to
remove one target while the other is mounted.

### Deriving credentials at publish time

Instead of copying a fresh `pair` and the pod UID to a worker per session,
provision a dedicated 32-byte random `peer` key on both ends (same file
protections as `pair`, never both files). Scope it to one worker and
volume. Set only the worker's `pod_uid` to `receipt`. Kestrel consumes
`consumer.json` before reserving the writer. Supply the exact pod UUID on
Kestrel or use `pod_uid: template` with a `pod_sha256` in `consumer.json`.
For template mode, compute `pod_digest` from a trusted server-side dry run
of the intended named pod, never from a live candidate. It hashes compact,
sorted ASCII Python JSON of `[identity, spec]`; identity includes namespace,
name, labels, annotations and ownerReferences (null if absent). Pin all
API defaults and admission mutations. Use deterministic pod specs and a
restricted namespace; the digest does not authenticate the creator or pin
external Secret or ConfigMap contents. Kestrel can start before the pods.
It shares a 60-second discovery window across the batch, retrying only
NotFound until first sight of each exact pod name. For an unscheduled pod,
compute the expected digest with the admitted worker in `spec.nodeName`
on a copy of the dry run, not in the submitted pod. The controller waits
for that same UID to bind and rejects a different placement, disappearance
or any other digest change. A different worker needs its own admission;
this does not automatically transfer a grant. Kestrel opens no targets
until all templates match and rechecks
both UID and digest before granting access. A replacement or a changed
spec needs a new admission. No list permission is needed.

For scheduler selection, set `node: scheduler` and `pod_uid: template` in
Kestrel's publication only. Supply `pod`, `driver_uid` and a `workers` map
in the single-use `consumer.json`. Both `eagle` and `kite` must have their
own `node_uid`, `csinode_uid` and projected `pod_sha256`. Use distinct
private `peer.eagle` and `peer.kite` keys instead of `peer` or `pair`.
Only the bound worker's key derives credentials. Consuming the common
admission closes both choices. Remove both keys after the admitted series. Grant
attachment permissions by the exact candidate names. The workers still
need individual registration and only their own key as `peer`. This is
not automatic failover or permission to reuse an admission.

For two eligible volumes with required anti-affinity, prepare each worker
before creating either pod. Under `/run/eyrie-publish` place one worker
publication and its `peer` as usual, and another independent pair of files
under `alternate/` with the same permissions. Both must use `receipt`, name
this worker and have distinct claim, PV and dataset identities. Supply a
separate key for every worker and volume combination. Confirm registration
on both CSINodes before admitting consumers. The router waits for a publish
request, closes the unselected backend and starts one private broker. Two
simultaneous requests fail closed. Bound the registration lifetime externally
and clear both inputs after fencing. Each worker supports one session at a
**time**, not concurrent logins.

By default the worker exits after unpublish. For sequential use, put a
root-only `sessions` file in `/run/eyrie-publish` containing an ASCII count
from 1 to 64 without a newline. Only receipt mode permits this. Keep inputs
fixed and writable by the broker. It creates `used-<attachment UID>` markers
before login; never remove them while the keys remain valid. A clean logout,
empty session inventory and kubelet directory removal allow fresh backends
under the same registration and host lock. Any error stops the series.
A worker waiting for another request still holds its registration; stop it
only after checking the controller fence and idle host. For every round,
Kestrel still requires a new consumer admission and attachment UID after
verified release. Never restart a failed series or reuse keys after losing
its markers.

For coordinated scheduler-mode rounds, supply the same private `sessions`
count in `/run/eyrie-attach` on Kestrel. The controller holds the attacher
lock across rounds and creates `started` exclusively before admission. Keep
all inputs fixed. It rearms only after all grants close successfully, the
ledger and LIO are idle and both the old pods and their attachment objects
have disappeared. Allow 30 seconds for removal and 60 seconds for the next
placement. A missing interval between pods can stop the series. This is a
bounded batch, not automatic recovery. Discard the marker only after fencing
and retiring all associated keys. Without a count the default is one round.

For one or two independently arriving scheduler consumers, add a private
`independent` file containing exactly `1` alongside `sessions` on Kestrel.
For one claim keep its inputs directly in `/run/eyrie-attach`; for two use
one `pvc-<uid>` subdirectory each. To accommodate a parked consumer, set a
private `idle-seconds` beside `independent` (ASCII 180 through 3600, no
newline, default 180). This bounds each wait for a named pod. Once observed,
its UID must stay fixed and scheduling has at most 180 seconds within that
window. A read timeout or connection loss does not reset either deadline.
With TEST token renewal configured, `until-drain` instead of the number
keeps a parked claim available while the API confirms the pod is absent.
Only a confirmed 404 before first observation refreshes the 180-second
read deadline. A pod gets 180 seconds to schedule from first observation.
The session budget, drain marker and restart protection still apply.
Allow for the full series when issuing credentials. No deadline evicts an
active writer or renews credentials.

For repeated TEST starts without a predetermined count, set `sessions` to
exactly `until-drain` on Kestrel and every eligible worker. This requires
independent mode, `idle-seconds` set to `until-drain` and TEST renewal on
Kestrel, and receipt mode on the workers. Each worker now also creates an
exclusive `started` marker before registration. Budget one replay marker
per attachment on its worker and one remembered pod UID per controller
admission. Retire the series before exhausting runtime storage. Park the
consumers, drain Kestrel first, verify release and an empty ledger, then
drain the idle workers. Never restart these units with the same inputs or
remove markers to recover from an error. This mode does not survive reboot.

For independent sessions, `renew.json` in the private attachment runtime
opts into API token renewal. Pin `name` (a dedicated service account), `uid`
(its live UID) and `cluster_uid` (the policy cluster). Those three fields
alone select TEST in `test`. Production requires a fourth field, `namespace`
set to `default`, and exact ext4 admissions using `roost-production-block`
in that namespace. Do not reuse TEST accounts, keys or runtime state.

To serve a paired production share, set `production_file` instead of
`test_file` in `nfs.json`. Supply a separate exact claim in `default` with
`roost-production-files`, `nfs.csi.k8s.io`, `kestrel.nest` and
`wired_integrity: true`. For a set of shares, use `production_files` instead:
a nonempty list of up to 32 such records. Keep only the one or two block
admissions in the block policy. Names and UIDs must be unique across both
sets. Grant named reads for every claim and its PV and class. The server
checks the entire set against the API and allocation ledger before export;
a missing binding prevents startup rather than dropping a share. Changing
the set requires a drained restart, not a live reload.

Use a short-lived unbound TokenRequest seed for this account, a private writable
configuration directory and one token writer. Grant create only on the named
`serviceaccounts/token` subresource in the selected namespace. This permits continued access
until revoked: remove the binding and account after draining. Never share a
seed with a pod. No permission or runtime pin is installed by Puppet.

With eight minutes left the controller requests fifteen minutes, checks
identity, issuer, audience and lifetime, then authenticates the candidate
against the cluster and each claim before replacing `token`. A failed exchange
stops new admissions without replay or forced detach. Check the account and
API immediately: if the old token expires, restore a verified credential by
atomic replacement for pending releases. Drain and use fresh admissions to
restart. This does not renew worker grants or expand the session budget.
The count now applies per claim, not per worker. Match worker budgets to
possible placements. Only its own successful fence, release and observed
pod and attachment removal allow rearming. Configuration and registration
checks, publication and removal waits remain serialized, so a slow API can
delay the other slot. An admission or release failure stops new grants but
leaves existing writers under supervision. Reconcile before restarting.

For uneven placement, budget each worker for the maximum number of grants
it might receive, not the average. To end a series early, first prevent
replacement pods. Atomically place a private file named `drain` containing
exactly `1` in `/run/eyrie-attach` on the independent controller. Waiting
slots stop taking new work; a publication already underway can still finish.
Keep both workers online until the controller exits successfully and the
ledger, targets, pods and attachments are empty. Then place the same marker
in `/run/eyrie-publish` on each still-registered worker. Verify normal exit,
unregistration and empty session inventories before removing runtime files.
A drain is not a fence, restart authorization or a substitute for checking
all expected receipts. The series limits and admission deadlines still apply.

The worker needs neither Kubernetes credentials nor a new network service.

The broker takes the pod UUID from the validated kubelet path. Both ends
derive a session key from the attachment UID and bind it to the pod, node,
claim, PV, GUID and size. The broker verifies the receipt before login;
a syntactically valid path is not authorization. Use the matching Stage1
ext4 endpoint. An older endpoint will reject this mode.

This does not provide forward secrecy or make old receipts expire. Never
reissue the same attachment. Require an independent fence, clean ledger,
new attachment UID and fresh admission before reuse. Rotate the peer key
on both hosts while offline after any uncertain recovery or restore. Remove
both copies after a bounded trial. Neither unit restarts itself.

## Attachment lifecycle

For a new grant, use the Kubernetes v1.34.3 `getAttachmentName` convention:
`csi-` followed by the lowercase SHA-256 hex digest of the UTF-8 volume
handle, driver name and Kubernetes Node name concatenated without separators.
The kubelet looks up publish context by this name. A different name fails
before adding the finalizer or opening the target. The name is not proof of
ownership: keep the UID and spec checks, including for legacy objects during
fencing and release. The private block endpoint expects only `guid` in PV
volume attributes and no injected pod information (`podInfoOnMount: false`).

Hold the exclusive allocation lock around `Attachment.serve(api, enable,
fence)`, including error recovery. Pin the binding and permitted node from
trusted inventory. Use a separate identity with get on the named PV and PVC,
list on VolumeAttachments, get and patch on the admitted VolumeAttachment
and patch on its status. Do not grant delete or Secret access.

`enable` and `fence` receive the pinned attachment and return its UID only
after verifying the corresponding backend operation. The context yields
after reading back attached status. Return normally only after observing a
delete request for that UID. The controller fences before clearing status
and removing its own finalizer. A failed enable, lost publish response or
exception in the context also triggers fencing, not automatic release.

After a lost response, read back the exact object and backend before retrying.
Do not re-enable an uncertain grant. With a verified fence and deletion
pending, call `release` against the original UID. If protection is missing,
reconcile under the lock rather than recreating the attachment. Process
death can bypass cleanup; the startup fencing rule still applies.

Before accepting host publish requests, create `/dev/eyrie-granted` as a
root-owned directory with mode `0700` visible to both the frontend and the
broker. The frontend validates the directory before requesting a login.
Create only the pinned device alias inside the grant window and remove it
on release. Remove the empty directory after the last worker exits.

Keep the per-volume CSI socket available through teardown, even if login
never started. Kubelet treats an unavailable publish RPC as an uncertain
mount and retries unpublish with backoff. A registered router alone cannot
answer that call. Before acknowledging a never-mounted volume on recovery,
verify the exact terminating pod UID, volume handle and GUID, absence of a
mount and session, and the backend fence. Restore only that pod's endpoint
with publication disabled. Wait for kubelet to remove the pod directory and
clear `volumesInUse`; do not force-delete the pod or strip the finalizer.
When the original attachment is deleting and its ledger row is fenced, use
`resume_release` under the allocation lock. Verify that the ledger row,
attachment and node reference all disappear before admitting another writer.

For LIO, use `eyrie_lio.serve_writer(writer, generation, attachment, api,
initiator, credentials)` within `backstore` and `target`. Supply the admitted
node's IQN and a fresh tuple of initiator username, password, target username
and mutual password. Never derive these from untrusted attachment fields.
The adapter checks the generation, empty portal, volume serial and device
capacity before preparing the API object. It keeps the new grant generation
local and revokes only that generation and initiator on normal exit.

If grant completion is uncertain, the adapter attempts to disable the portal,
marks the writer unusable and withholds release. Confirm isolation and inspect
the recorded ACL under the lock before supervisor fencing. A disabled portal
alone does not prove a successful flush. Never reuse the old credentials.

## Worker device access

On iSCSI clients, `eyrie_worker` installs private Python modules only.
The caller must already own a current single-writer grant and an authenticated
session. Pass the trusted target IQN, decimal ZFS GUID string and byte size to
`eyrie_device.pinned_device`. Use only the returned descriptor within its
context, never a cached `/dev/sdX` path. Access defaults to read-only. With
`writable=True`, a successful context exit includes a flush and identity
recheck. An exception does not imply that no writes reached storage. Fence
the old session and reconcile data before retrying an uncertain operation.

The exclusive open detects conflicting block claims, not every raw file
descriptor. It does not replace target fencing, authorize a filesystem mount
or prove a kernel session is encrypted. Do not pass this descriptor to an
untrusted process or retain duplicates beyond the grant.

For trusted consumers that require a pathname, `eyrie_mapping.mapped_device`
takes those pins and a canonical pod UUID. It grants raw write access.
Run it in a dedicated process with a private mount namespace, no shared
mounts and an empty root-owned working directory (0700). Do not change that
directory or its ancestors while mapped. It binds the pinned descriptor at
the pod UUID and returns the absolute path. Close all consumers before leaving
the context. A busy unmount is a failure, not a reason to detach lazily.
After interruption discard the namespace and fence the grant before reuse.
This private mapping does not publish into kubelet's mount namespace.

`eyrie_mapping.serve_mapping` connects one such grant to a trusted CSI
frontend over dedicated binary pipes. The frontend must validate the volume,
node, target path and capability and serialize calls. After closing unused
pipe ends, send `publish <podUID>` or `unpublish <podUID>` followed by a newline and
wait for `ok` on its own line. No device paths or credentials cross the pipes.
Duplicate publish checks the bound inode; duplicate unpublish requires an
empty directory. Close all consumers before unpublish. EOF unwinds the
mapping, including on frontend death. Treat any missing acknowledgement or
helper failure as uncertain: stop the frontend, discard the namespace and
fence at the target. Local cleanup alone never transfers ownership.

### Private attachment credentials

`eyrie_grant.Grant` takes independent inventory pins on each side: a fresh
single-use session ID, node, both IQNs, volume handle, GUID and byte size.
Supply a fresh authenticated 32-byte pairwise secret in memory. Under the
volume lock, use `issue` with the pinned attachment and pass its passwords
to `serve_writer` with trusted usernames. Deliver only the receipt inside
the published context. On the worker, call `accept` before configuring the
private initiator. Reject any failure before login. Keep credentials out of
logs, arguments and Kubernetes objects. Use a new session and secret after
any interruption; never replay a receipt as evidence of a live lease.

The receipt contains the attachment UID and an authentication tag. HKDF
binds both directional CHAP passwords and the tag to all pins and the UID
using separate labels. The target must still fence the prior writer. This
library neither distributes keys nor registers a driver with kubelet.

Pass the raw receipt as `Attachment.receipt` before calling `serve`. The
attacher rejects existing context on a pending request, publishes the hex
receipt in `status.attachmentMetadata` together with `attached: true` and
checks the exact readback. Require that same single entry in the CSI
`PublishContext` and authenticate it against the worker's independent pins.
An attachment without a receipt supplies no context and cannot satisfy this
worker contract. After fencing, detach clears the context when setting
`attached: false`; never depend on receipt deletion for revocation.

Use `serve_grant` in a dedicated worker process with private binary pipes.
Forward the first NodePublish receipt as `authorize <hex>` followed by LF.
A bad tag returns `deny` without invoking login. Three denials, malformed
framing or an I/O failure end the exchange. The login context receives the
verified UID and passwords; it must verify the session and both CRC32C
settings before yielding in the private mapping directory. Only then does
`authorized` permit mapping commands. Pin the same context for retries.
On frontend EOF, unmap before logout. Bound the process lifetime externally
and fence on any uncertain cleanup before granting another writer.

For one private direct connection, use `eyrie_session.session(target, network)`
inside the authenticated login context. Pass the trusted network namespace
file descriptor, not a peer-supplied endpoint. Hold the host lock for the entire operation.
In a private mount namespace, mount fresh root-only tmpfs filesystems at
`/etc/iscsi` and `/var/lib/iscsi` with `nodev,nosuid,noexec`. After receipt
verification call `eyrie_session.configure(grant, passwords)` before starting
the private daemon. It writes the initiator name and mutual CHAP configuration
only on empty, unshared mounts. The context refuses existing sessions, checks the Kestrel portal
and both digests, and logs out after the mapping closes or login fails.
Wait for udev initialization of the specific disk before opening it. The
device node may exist while the kernel is still scanning partitions. A
timeout or changed disk sequence aborts the session rather than retrying
an exclusive open against a potentially reused device name.
Keep the daemon alive until cleanup finishes. Do not share the database with the host.

For concurrent volumes enter `eyrie_daemon.private_daemon(grant, passwords,
network)` once under the same host lock. On that thread, enter and leave a
separate returned `login(grant, passwords)` context per authenticated target.
The worker and initiator must match. Each new node record takes its own
mutual credentials from atomically replaced tmpfs defaults. The complete
session and connection inventory must match across transitions, including
unchanged peer identities. Disk I/O can overlap; close each mapping before
its logout. Unwind all contexts on failure and fence before reuse. This
primitive does not register a plugin or recover orphaned sessions.

Use `eyrie_daemon.private_session(grant, passwords, network)` to wrap both
steps. It rejects the current network namespace and existing connections,
starts a foreground `iscsid` in the pinned network namespace, and stops it
after logout. The private mount namespace isolates the configuration, not
the kernel sessions or the management socket. Before entering, hold the
worker lock and verify that no host daemon or socket activation can compete.
Keep the lock through teardown. On an exception, check the host for residual
mounts, processes, connections and sessions before allowing another login.

### Private CSI node endpoint

`eyrie_frontend.run_worker(binary, grant, secret, network, ready, connected)`
combines the worker lock, CSI process, authenticated session and mapping.
Use a dedicated time-limited process group, a fresh root-owned directory
(mode 0700), private mounts as above and the host's real `/run`. Never unlink
`/run/eyrie-worker.lock` to clear contention. The ready callback receives the
child PID after the local socket opens. The connected callback receives the
attachment UID after login, before the first device mapping. Neither callback
may grant access or replace controller-side fencing.

The matching Go server and test client are in `scripts/roost-canary/lio.go`.
Build with the pinned external-provisioner vendor tree and Nest Stage1 Go.
Verify the binary before passing its path to the worker. Only the private
client uses a `receipt` file; the server authenticates publish context through
its supervisor pipes. For the test client set `pod` to a canonical pod UUID.
The endpoint mirrors Kubernetes v1.34.3 block paths below the private root:
`private/plugins/kubernetes.io/csi/volumeDevices/publish/<PV>/<podUID>`.
The PV name must equal the pinned volume handle. For an isolated kubelet,
enter `eyrie_mapping.publish_directory(volume)` from the root-only working
directory after kubelet creates the hierarchy. It opens each directory
without following links, tightens the empty root-owned publish leaf from
0750 to 0700 and checks its identity and emptiness again after unmapping.
Exit before acknowledging unpublish: kubelet may immediately remove the
leaf. The caller must serialize mapping changes and fence on failure.
This helper neither registers a driver nor grants device access.

The staging path can be
empty or the matching `staging/<PV>` under `volumeDevices`; the endpoint
never accesses it. It refuses a second pod until the first unpublishes.
An unpublish for a different pod cannot tear down the active mapping.
Unpublish removes the mapping, not the session. By default frontend death
unwinds the mapping and session before the supervisor releases the host lock.

For a bounded recovery trial pass `restarted` as a final callback taking the
replacement PID. On clean pipe EOF between commands with an active mapping,
the supervisor checks the mapped inode and requires signal termination. It
can replace the frontend once without dropping the host lock, device pin,
mount or login. It supplies the current pod ID and sends the authenticated
receipt over stdin before readiness. No disk state authorizes recovery.
A partial command, failed reply, second crash or supervisor loss is not
recoverable this way. Fence at the target and reconcile all surviving
consumer paths and sessions before permitting another writer.
For a supervised private trial, use `guarded_worker` in a dedicated,
externally bounded single-threaded process. It becomes a Linux subreaper
and takes the host lock before forking the supervisor. The parent keeps
the same open file description through `waitpid` and yields the raw wait
status under that lock. Reconcile adopted children, open consumers, mounts
and sessions inside the context. The guard does not automate teardown or
survive loss of both processes. It is not a substitute for target fencing.
Treat any unexpected exit as a fault even if cleanup succeeds. No registrar,
production kubelet path or host daemon is installed by this module.

## Private worker device handoff

For signature-free raw volumes use `eyrie_broker.serve_raw` under the host
lock with the original host network descriptor, independently pinned read-only
flag and a trusted device window context manager. It checks the kernel mode,
mounts and signatures before opening that window. Revoke access on every exit
before the host drops the disk pin. Never use this path for filesystem volumes
or to infer that media is safe to format.

Build `scripts/roost-canary/ext4.go` with the canary Stage1 build script.
It contains only the CSI server and router, not a registrar or
client. In a fresh root-only working directory, enter `router(binary, grants)`
with the fixed set of admitted claims before starting their supervisors.
Pass `routed=True` to each ext4 publication. The router owns `node.sock` and
routes to `<volume>.<guid>.sock` only for admitted handles. A backend restart
does not replace the router. Stop all backends before exiting the context.
A missing backend is an error, not evidence of unpublish. The router does
not itself authorize concurrent host logins or share device permissions.

Private mode is the default. For a bounded host canary only, select
`router(..., host=True)` and pass the independently admitted pod UID to
`run_publication(..., routed=True, filesystem='ext4', admitted_pod=uid)`.
Use the real worker name in the grant. The frontend must run in the host
mount namespace; the login daemon still needs its private configuration.
The broker window must supply a root-only device at `/dev/eyrie-granted/<volume>`
inside a root-owned 0700 directory. Neither CSI requests nor attachment
receipts select the kubelet root. Register `block.roost.eyrie` separately
only after admission, and fence the target independently on any failure.

Expose each ext4 device as `/opt/granted/<volume>` in the private namespace;
the single raw-device path below is unchanged. For an admitted ext4 claim,
pair host `eyrie_broker.serve_ext4` with
`eyrie_frontend.run_publication(..., filesystem='ext4')` and a matching
mount-only frontend. Supply the same independently authorized access mode
at both ends. Never select the format from a client request or disk probe.
The host checks the filesystem type and claim UUID under an exclusive pin.
It holds an open descriptor across the mount instead of the exclusive claim
that the kernel needs to mount the disk. The private worker checks the disk
sequence, claim UUID and access mode, mounts with `nodev,nosuid` (also
`noload` for read-only grants), and checks the mount ID across retries and
frontend replacement. It never formats or repairs the disk. Normal release
requires an ordinary unmount, device window revocation and successful host
reacquisition of the same disk exclusively. Failure requires independent
fencing; never use lazy unmount or infer release from a dead frontend.

Use `eyrie_broker.serve` for one connection on a root-only Unix seqpacket
socket, with a fresh grant and secret. Bind the socket only into the trusted
worker, never the application. The host session owns login, exclusive device
validation, the temporary device policy and logout. Pass `release_timeout`
in seconds for the expected grant lifetime, not as an automatic lease expiry.
A timeout, disconnect or exception requires quarantine and target fencing.

Inside `eyrie_broker.acquire`, compare `describe` for the borrowed descriptor
and the separately opened alias using the attachment UUID. This checks the
kernel disk sequence as well as the device number. Never close, duplicate or
use the borrowed pin for payload I/O. Remove all mappings before returning.
The broker acknowledges only after host cleanup. This exchange neither checks
for orphaned consumers nor proves a target fence. No listener is installed.

For an isolated kubelet use `eyrie_broker.publish` with the authenticated
frontend's receipt, size, volume, pod UID and explicit `readonly` policy.
Run in a dedicated private mount namespace with a root-owned device alias at
`/opt/granted/disk` and the private kubelet tree under the working directory.
The host must enforce write protection before login for read-only grants.
The helper checks the kernel flag, pins the alias across the bind and yields
only the publish path. Acknowledge publish inside the context. Return normally
only on matching unpublish after the pod link, global map and loop lock are
gone. The caller checks the loop lock; the helper rejects remaining paths.
Acknowledge unpublish only after normal context exit and host confirmation.

`serve_publication` runs this exchange on the ready frontend's pipes for one
private kubelet with loop0 reserved exclusively. The initial `authorized`
reply allows the frontend to submit the pod UID, not to access the disk.
The broker verifies the receipt before mapping. An identical publish retry
rechecks the mapped inode, disk sequence, size and write protection without
opening another session. On EOF the optional trusted `restart` callback may
replace a dead frontend once. It must reap the old child, check its socket
identity, restore the same pod and receipt via private pipes, and return the
new ready request and reply streams. Never restart the broker from that
receipt or use it to infer that an abandoned session has been fenced.
A mismatched unpublish, remaining loop lock or lost host acknowledgement
prevents the final reply.

Use `eyrie_frontend.run_publication` inside the isolated kubelet namespace
with a pinned executable and an absolute path to the private broker socket.
The host broker must hold the host worker lock outside that namespace.
The optional `restarted` callback enables one replacement after signal death
and receives only its PID. The supervisor keeps the receipt in private pipes
and memory. Verify kubelet teardown and attachment deletion independently;
a local pipe acknowledgement does not prove delivery of the gRPC response.
The caller bounds the entire process and fences on any uncertain exit.

## Attachment journal

For a dynamically allocated block claim, use
`eyrie_controller.serve_attachment(directory, api, environment, storage_class,
ticket, enable, fence)` in place of calling `ticket.serve` directly. Pin the
original cluster, node, claim and current backend independently. Hold the
backend lease through release. The journal only accepts the original binding,
not a retained volume rebound to another PVC. The controller lock serializes
ledger transitions, not application I/O.

Before attempting a grant the controller commits the attachment identity to
`claims.db` without the receipt or passwords. An outstanding row prevents
another grant or expansion. A row with `fenced=0` means unknown, even if the
API says detached. Stop the old controller, isolate the backend and reconcile
it manually. Never clear the row on a timeout or after restoring an old backup.

Only the exact UID returned by the backend fence permits `fenced=1`. If the
status update lost its response, verify the original backend is still fenced,
reacquire its lock and call `resume_release(directory, api, environment,
storage_class, ticket)` with the same pins. No receipt is needed. It checks
the deleting attachment and finalizer again without enabling a target. A
missing object, missing finalizer or changed UID requires manual reconciliation;
none proves a safe handoff. Do not run older controllers against this ledger.

### Cold fence after a Kestrel reboot

New reservations also journal the kernel boot ID in `attachment_boot` in
that same transaction. The witness is removed with the reservation. For an
interrupted production ext4 grant, keep the controller stopped, quiesce the
consumer and verify the old worker has no remaining mount or session. Under
`attacher.lock` on the original live ledger, independently pin the pre-reboot
Kestrel boot ID and original receipt-free ticket. `cold_fence(directory, api,
ticket, previous_boot, eyrie_lio.cold_probe)` checks the changed boot, Bound
Retain pair and exact deleting, protected attachment while holding an
exclusive unmapped backstore. It records only the fence. Verify clean
backend teardown before the separate `resume_release` step above. Neither
step starts automatically. Never use this on restored state or manufacture
a witness for a legacy reservation. Missing evidence requires manual
reconciliation.

## Shared file exports

Use `eyrie_share.export_plan` with a cluster-pinned API, the complete
local NFS admission list and explicit trusted worker IPv4 addresses. All
claims in one server namespace must share an environment, server and
security flavor. The planner checks Bound PVC and PV identities, Retain,
quota and ZFS GUID under the ledger lock; it never allocates a dataset.
The export UUID is stable across restart for that dataset and GUID.

The caller owns the export lock and a dedicated `/run/shares` pseudoroot.
Mount a private tmpfs there (root:root 0755) and mount each verified ZFS
filesystem directly at its planned leaf (65534:65534 0700). Both layers
require nosuid,nodev,noexec. Inside `export_plan`, use `with verified_mounts(shares):`
around installation. This pins the directories and checks the complete tree,
including mount IDs, before and after a successful install. It cannot prevent
privileged remounts: keep exclusive namespace ownership, fence the listener
on a failed postcheck and never share a bare backing directory. Preserve
active mounts on failed planning; reconcile removals only after fencing
clients. Installation of this module starts no server, grants no credentials
and does not write the host export table.

`install_offline` is for cold startup only. The caller must exclusively own
mountd and nfsd, keep both stopped, and supply private tmpfs mounts for
`/run`, `/var/lib/nfs` and the empty `/etc/exports.d`. Bind a root-owned
`/run/exports` file onto `/etc/exports` before calling it. Keep NFS client
recovery state separately persistent; the private export table is disposable.
The installer checks for zero threads and no ports, rebuilds the table under
the controller lock and compares every nfs-utils etab row, including the
per-flavor overrides. A changed nfs-utils serialization requires requalification.
On interruption or mismatch leave the listener down, resolve the cause and
rebuild from the complete admissions and ledger. Never use this to refresh
an active server or infer permission to discard client recovery records.

### NFS client recovery

Run stock `nfsdcld` under `eyrie_tracking.tracking()` in the private server
namespace. Mount rpc_pipefs at `/var/lib/nfs/rpc_pipefs` and bind the dedicated
persistent recovery directory (root, 0700, on a different filesystem from
`/run`) onto `/run/recovery`. Verify its backing storage and identity before
entering the context. Keep the directory exclusive and stable across restarts;
do not put it under the disposable export table or share it between servers.

For a brand-new server only, hold exclusive ownership with the service
stopped. After verifying the new, empty recovery directory and its pinned
inode, use this offline bootstrap in a root Bolt script. It does not start
a listener. Confirm that the same database reopens before enabling service.
Never run this on a replacement for a server with existing clients; restore
its records instead.

```bash
unshare --mount --net --pid --fork --kill-child --mount-proc --propagation private /bin/bash -eu -s -- "/var/lib/eyrie-controller/recovery" <<'INIT'
umask 077
mount -t tmpfs -o size=8M tmpfs /var/lib/nfs
mkdir /var/lib/nfs/rpc_pipefs
mount -t rpc_pipefs rpc_pipefs /var/lib/nfs/rpc_pipefs
mount -t nfsd nfsd /proc/fs/nfsd
mount -t tmpfs -o mode=700,size=2M tmpfs /run
mkdir /run/recovery
mount --bind "$1" /run/recovery
python3 -IB - <<'PY'
import sys
sys.path.insert(0, '/usr/local/lib/eyrie-storage')
from eyrie_tracking import tracking, DATABASE
with tracking(initialize=True):
    original = DATABASE.stat()
with tracking():
    if DATABASE.stat().st_ino != original.st_ino:
        raise RuntimeError('tracker replaced')
print('offline-tracker-reopened')
PY
INIT
```

Only the first startup of a new server may pass `initialize=True`, with an
empty directory. Never infer first boot from missing state. On restart the
helper requires the existing private database, checks SQLite integrity and
the nfs-utils version 4 recovery tables, and waits for the foreground daemon
to open that database and watch the kernel's nfsd pipe directory. Requalify
changes to nfs-utils, the schema or kernel watch format before rollout.

Enable nfsd only after both export installation and tracker readiness. Monitor
the yielded process along with foreground mountd and GSS using `supervise`.
It checks helper names and namespaces and opens pidfds before calling the
synchronous listener startup function. Keep exclusive ownership; do not reap
or replace the processes underneath it. A helper exit returns its name after
stopping nfsd and checking that the port list is empty. Treat that as a
failure, not an orderly stop. The same shutdown runs on a stop event or
startup exception. If the supervisor itself dies, the outer service manager
must terminate any outstanding startup command and call `fence_listener`
under the same exclusive ownership before releasing mounts or restarting.
It accepts an already stopped server or stops one matching TCP listener.
If the endpoint differs, retain the mounts and investigate rather than
stopping an unidentified server. Preserve the whole recovery directory
including any journal on failure. Do not bypass a failed check by clearing
state, shortening grace or falling back to the host tracking database.

`eyrie_nfs.generation` wraps that sequence for a single verified export set.
The caller owns the server lock, private mount tree, GSS configuration and
recovery bind mount. Enter only with nfsd offline. The child runs as PID 1
under util-linux `unshare` with a private proc mount and the same network.
It signals readiness through a pipe after checking the listener address,
port, thread count and helper processes. This does not establish that a
client can authenticate; check with a real mount after the grace period.

Monitor the yielded process continuously. Leave the context immediately on
exit, including during startup of other services. A normal context exit
forwards TERM, waits for namespace teardown and verifies listener shutdown.
An unexpected exit raises after cleanup; do not start a replacement until
cleanup succeeds.

### Static Kestrel service

Puppet installs `eyrie-nfs.service` without starting or enabling it. Reserve
nfsd exclusively for this service before activation. Keep the distribution
server and any other listener managers off. The service arms a private
runtime marker only on an idle server. After cgroup teardown `ExecStopPost`
checks the invocation and endpoint before fencing `172.22.4.3:2049`. A
failed stop needs operator inspection before any new start. The host nfsd
mount can keep the kernel listener alive after all userspace processes die.

Alongside the controller inputs, supply private root-owned `idmapd.conf`,
`krb5.conf`, `nfs.keytab` and `nfs.json` (0600). The JSON object contains
`workers` (explicit wired IPv4 addresses), `principal` (`nfs/<server>@REALM`),
`recovery_guid` (decimal string for the encrypted roost dataset containing
`/var/lib/eyrie-controller/recovery`) and `recovery_inode` (integer for that
0700 directory). Pin the directory after independent verification.

For paired TEST operation only, stage both worker keytabs before opening the
ledger. With the block admission prepared and all services stopped, run
`nest::eyrie::test::nfs_server action=stage` with the same series, ledger
UID and GUID, file claim name, PVC, PV and class UIDs and size ceiling in
MiB. This adds `test_file` to `nfs.json`, not to the block admission list.
The NFS server uses the same API token, cluster pin and ledger. The plan
checks the export without serving it and bind-mounts the KDC directory.
Do not start services until the staged inputs and endpoints are verified.
Drain and unmount all clients before stopping the server. After stopping
NFS, nfsd mount, KDC and the block controller, use `action=retire` with
the identical arguments before finishing the controller. Inspect partial
staging rather than replaying it.

The NFS unit only reopens existing tracker state. It never initializes a missing database
or changes dataset ownership. Before publication, the allocator privately
mounts a freshly created file dataset, checks its identity and empty root,
then sets 65534:65534 and mode 0700. A repeated create mounts read-only and
refuses ownership drift, including interrupted initialization. Inspect such
allocations offline; never infer freshness from an empty directory. Verify
that the service key, worker mappings and tickets agree.

Each start checks the cluster identity and complete set of admitted file
claims before replacing `/run` in the private mount namespace. It installs
one verified export table and notifies systemd after listener startup. It
does not follow policy edits live. Coordinate a new generation for changes;
verify client authentication, data and lock recovery separately. No API
polling or cluster DNS is needed to sustain an existing generation.

### Dedicated NFS ticket server

`eyrie-kdc.service` is static and independent of Kubernetes. Installation
provides only the unit and two public configuration profiles, not a database,
keys, worker configuration or a running listener. Never change system-wide
Kerberos defaults. Use `KRB5_CONFIG=/usr/local/lib/eyrie-storage/krb5.conf`
and `KRB5_KDC_PROFILE=/usr/local/lib/eyrie-storage/kdc.conf` for local
administration on Kestrel. Puppet installs a separate public client profile
at `/etc/eyrie-worker/krb5.conf`. The realm is `NFS.EYRIE`; disable discovery
and use the exact server name in the PV, keytab, name resolution and GSS
configuration. Verify the worker name selected by gssd on each host.

Before first initialization verify a fresh dedicated root-only mount at
`/var/lib/eyrie-controller/kdc`, its expected ZFS GUID, encryption and key
availability. For recovery, restore the database and stash together instead
of creating a new realm. Keep an encrypted off-host recovery copy. Use
`kdb5_util create -s` only on first initialization with a random master key
supplied privately, an empty `acl` and no remote administration daemon.
With `kadmin.local` create distinct `nfs/<fqdn>` principals using `-randkey
+requires_preauth -allow_forwardable -allow_proxiable -allow_renewable`.
Export each with `ktadd -norandkey` to its own root-only keytab. Verify
that each worker can acquire a service ticket but not act as the server.

The KDC binds only TCP `172.22.4.3:10088`. Its systemd network policy admits
Eagle and Kite only. Verify actual denial from another address as well as
successful issuance after restart; systemd may ignore network policy when
kernel cgroup filtering is missing. Do not activate without working filters.
The two-hour ticket lifetime bounds the tolerance for a KDC outage; check
remaining ticket lifetime rather than assuming a full two hours remain.

### Worker NFS credentials

The worker keytab alone handles root and machine upcalls, not application
UIDs. For each explicitly admitted nonroot UID, `eyrie-nfs-tickets` publishes
only a ticket to the configured NFS service. Pass the worker principal,
server principal and decimal UIDs as separate arguments. Both principals
must belong to the same dedicated realm. Keep `nfs.keytab` in the private
systemd credentials directory. Never copy it or the ticket caches into pods.

Run the helper and foreground `rpc.gssd` in the **same** private mount
namespace with a fresh root-owned 0755 tmpfs on `/tmp`. Separate systemd
pre-start commands do not share that mount. The non-secret Kerberos config
must remain readable after gssd drops privileges. Use the default FILE
cache name `/tmp/krb5cc_<uid>`: scanning an alternate directory can reject
a service-only cache as missing a TGT. Refresh before expiration; replacing
a cache does not revoke active GSS contexts. Keep the previous ticket on
issuance failure and alert before expiry. Never fall back to AUTH_SYS.

`eyrie-nfs-client.service` is static. Installation supplies the public profile
only (0644 in a root-owned 0711 directory). Before activation verify no other
gssd or system keytab is in use; do not stop a competing service to make room.
Stage `nfs.keytab` and `nfs.env` (WORKER_PRINCIPAL, SERVER_PRINCIPAL,
space-separated WORKLOAD_UIDS) as root-owned 0600 files in a private 0700
`/run/eyrie-nfs-client` on tmpfs. The production pairing serves Bitwarden
(UID 1001) and Joyride (UID 10001, including its TEST instance). Verify both
private caches after staging and boot recovery before admitting workloads.
For TEST, run `nest::eyrie::test::nfs_client` with `action=stage`, `worker`,
a fresh 32-character lowercase hex `series` and the offline controller dataset's
`state_uid` and decimal `state_guid` before bringing up Kestrel. The worker
unwraps only its own keytab for the UID 1001 workload. Bolt handles the
public key and sealed response, never the plaintext. After draining mounts
and stopping the client, use `action=retire` with the identical parameters.
Neither action starts services. On interruption inspect the receipt and
pending directory before retrying; the ephemeral wrapping key expires after
15 minutes. Keep `default_ccache_name = FILE:/tmp/krb5cc_%{uid}` in the public profile.
Verify a nonroot open and synced
write: a successful root mount and fresh tickets alone can mask `EKEYEXPIRED`
when gssd cannot read the profile or locate the workload cache.
Allow at least two refresh intervals per ticket (default refresh 30 minutes).
Check actual GSS upcalls before scheduling: active means the supervisor
started, not that the KDC issued tickets or the mount succeeded.

These are worker identities, not per-user authorization. The server maps
all approved access to the share owner. Enforce pod isolation by controlling
which shares are mounted, including access by privileged workloads. Check
actual application UIDs and avoid recursive fsGroup ownership changes.

### Production worker NFS boot

On Eagle and Kite, `eyrie-nfs-boot` restores a retained private keytab
from encrypted `/var/lib` into empty tmpfs at boot. Only successful
restoration starts the static client. Without enrollment the worker
keeps the explicit staging workflow. No ticket caches, block peers,
attachment receipts or server credentials are persisted by this unit.

After verifying the production mount and live client, use Bolt as root
on the corresponding worker to run `/usr/local/lib/eyrie-worker/eyrie-nfs-boot`
with `preview SERIES STATE_UID STATE_GUID CLIENT_INVOCATION`. Use the
production ledger identity and that worker's NFS invocation, not its
block invocation. Repeat with `retain` once and read back with `verify`.
After boot, verify against the new invocation and check ticket issuance
and the actual workload mount. Never overwrite partial state. Before
rotation or retirement, fence mounts and stop the client, verify both
copies against the production receipt, then move the saved directory
out of the boot path under root-only encrypted custody before retiring
runtime inputs. Check inactive boot environments before restoring one.

## Production attachment permissions

Use `nest::eyrie::production::permissions` with a fresh series and the
independently verified production claim and PV identities. The arguments
match the TEST permissions plan below, but the account lives in `default`,
the cluster roles use a separate `roost-production-attach-` prefix and
only `roost-production-block` and `roost-production-files` are accepted.
The read-only preview permits the named Pod to exist on unrelated storage.
Neither claim may be mounted. Park the Pod before granting or retiring
access and retain all returned object UIDs for retirement. The plan does
not issue credentials or start services. Use a separate production ledger,
worker keys and account token; set `namespace` to `default` in `renew.json`.

Production `prepare` can omit both `ca` and `token` from the private
bundle. Kestrel then uses the existing local operator, like COSI, to
request a 15-minute token for the series account with a UID precondition.
Pin the account UID in `stage.renew`. The helper checks the endpoint, CA,
cluster and account, then tests the credential over TLS on tmpfs. Neither
operator access nor a long-lived bearer token enters the service. This
requires the operator home and API to be available. On failure inspect
state before retrying; this does not authorize replay of a consumed series
or opening a ledger with outstanding attachments.

For a paired production series use `nest::eyrie::production::` with the
same `nfs_client`, `prepare`, `stage`, `pair`, `nfs_server`, `series`,
`nfs_service` and `finish` arguments and sequencing described below.
Use `permissions`, not the TEST access shortcut. Stage both client keytabs
before opening the ledger. Pin the independent encrypted state dataset in
`roost/eyrie/production/block`, not the database zvol. Set the renewal name
to `roost-production-attach-<series>` and bind it to the account UID.
The production marker is `production-series`. The wrapped peer packet
and keytab receipt bind the environment. Do not mix environments or reuse
an unfinished series. The hosts share a single CSI endpoint and NFS realm:
fully drain and retire one series before staging another. These plans
start explicitly, not at boot; retain the ledger and cold recovery inputs.

### Opt-in production block worker recovery

On Eagle and Kite only, after fresh production pairing and **before**
starting the series, use root Bolt to run
`/usr/local/lib/eyrie-worker/eyrie-block-boot retain <series>`.
Never enroll a running or previously started series. This requires encrypted
`/var/lib`. The retained peer identifies one claim, not an active login.
The broker persists each consumed attachment UUID before login. Never
roll back the worker dataset or switch boot environments with enrolled
keys. After any loss of replay history, fence the old series and re-pair.

A different boot ID and empty runtime are required for restoration. Only a
dead registrar socket with both original names is eligible for cleanup.
Check the new publisher invocation and CSI registration. This does not
recover Kestrel's ledger, clear an attachment or prove a writer is fenced.
Drain disables recovery before signaling the publisher. After confirmed
clean drain, verify the disabled marker against the series and move the
entire `/var/lib/eyrie-publish` directory outside the boot path under
root-only encrypted custody before finish. Never reactivate that directory.

## Controlling one staged TEST block series

After verifying the parked consumer, cluster, worker identities and retained
PV binding, render `bolt plan run nest::eyrie::test::access series=<id>
claim_uid=<PVC UID> claim=<PVC name> pod=<pod name>`. The result is a JSON
string containing a Kubernetes List, not a grant. Verify the volume name is
`pvc-<PVC UID>`. Check the two attachment names against that volume, driver
and workers. The controller needs a cluster-wide attachment list to detect
conflicts but can patch only those two names. Use only in a trusted TEST
namespace where other writers cannot run pods as this service account.

Use `bolt plan run nest::eyrie::test::permissions` with the same inputs
plus `cluster_uid` (kube-system UID) and `pv_uid` from independent pins.
For a paired NFS export include `file_claim`, `file_uid` and `file_pv_uid`
in every operation. These add GET only on the named TEST claim, its PV and
`roost-test-files`. Both bindings must be retained and unused. The block
attachment names and write permissions do not change. Use the same series
only for this pair; the grant neither starts services nor exports storage.
Keep the workload parked and serialize with service start and drain. The
plan checks the retained binding and refuses consumers, registered block
workers or outstanding attachments. The default is a strict server preview.
With `action=grant` it creates rather than applies, checks each UID and
permission on readback and checks TokenRequest authorization for the
series account versus default. Save the comma-separated receipt unchanged;
the first UID identifies the service account. No token is issued here.
Pin that account name and UID in `renew` and use a short-lived token in the
private bundle. After all services finish, use the same inputs with
`action=retire` and `receipt=<saved value>`. All identities must match
before the plan removes bindings, roles and account in that order with
UID preconditions. Reconcile partial changes before any further action.

`bolt plan run nest::eyrie::test::series host=eagle` checks an inactive
unit with no runtime inputs. Repeat for Kite and Kestrel. For one parked
TEST claim, verify installed hashes, policy, mount identities and an empty
attachment ledger. Use `nest::eyrie::test::prepare` with `series`, `digest`
(SHA256 of the exact upload), `state_uid` and `state_guid` (independent
pins for the 128 MiB ledger). First upload one root-only mode 0600 JSON
file to `/run/roost-input-<series>` on Kestrel through Bolt. Include
`state_uid`, `state_guid` as strings, `policy` for one TEST block claim,
`stage` as below without `cfg`, `ca` as PEM and `token` as a short-lived
bearer string. Never put the bundle in source, arguments or logs. The plan
consumes it, verifies the idle target, mounts the ledger and binds private
runtime config. Expect `ledger-empty`. On failure inspect the exact upload,
mounts and config before cleanup; do not rerun over partial state.

The plan writes `stage.json` on the private tmpfs config mount
(root, mode 0600) with the `publication`, `consumer` and `renew` objects
above, `class` (StorageClass UID), `cfg` (the original `/run/roost-config.`
directory with its eight-character suffix) and `series` (32 fresh lowercase
hex digits). Keep the token separate. Run
`bolt plan run nest::eyrie::test::stage series=<id>` to check the retained
binding, worker identities, absent consumer and unregistered driver against
the API and ledger before creating runtime inputs. The final `test-series`
marker identifies staging, not a grant. Inspect partial state on failure;
never overwrite it. Remove `stage.json` with the private config after drain.

Run `bolt plan run nest::eyrie::test::pair worker=eagle series=<id>` and
repeat for Kite while all units are inactive. Kestrel generates a distinct
peer key for each worker. Bolt carries the worker public key and the
RSA-OAEP sealed publication, series and peer key, never the plaintext
secret. The worker discards its private key after staging; an expiry timer
also removes that series' private key after 15 minutes. On partial failure
inspect both hosts before cleanup. Never reuse a series or overwrite peer
keys. Pairing does not register the workers or start the controller.

Use `action=start series=<id>` per worker. Save the returned invocation
IDs and verify both CSINode registrations before starting Kestrel the same
way. The plan returns after the service consumes its startup marker; this
is not application readiness. Use `action=status series=<id>` to recover
an active invocation after a lost reply. Never retry startup on consumed
inputs. Each service runs independently of Bolt.

Once parked and rearmed, use `action=drain series=<id> invocation=<id>`
on Kestrel with its own invocation ID. Check the empty ledger, target and
attachment removal before doing the same on each idle worker. The plan
never kills a writer. On error preserve state and reconcile. A successful
exit records `drained-invocation` alongside the consumed start marker.

After verifying release, run `bolt plan run nest::eyrie::test::finish
host=kestrel series=<id> invocation=<id> state_uid=<ledger PVC UID>
state_guid=<ledger dataset GUID>` using independent ledger pins, not the
published zvol identity. This checks for an empty ledger and target,
removes the private inputs and unmounts the config and ledger. It does
not delete either dataset. Drain each idle worker and run the same finish
plan with that worker’s host and invocation, omitting the ledger pins.
Verify deregistration and retire temporary access by UID. A missing
receipt, partial cleanup or unexpected file requires inspection rather
than replay. No part of this procedure enables boot-time activation.

### Paired TEST service checks

With workload admission closed, start both staged block workers, verify
both CSI registrations, then start the block controller. Use
`nest::eyrie::test::nfs_service action=start` on Kestrel first, then each
worker, supplying `host`, `series`, `state_uid` and `state_guid`. Save the
returned invocation per host (KDC and NFS together on Kestrel). Check
`action=status` with each invocation before admitting the workloads.

After application readiness, run the same plan on its scheduled worker
with `action=mount`, the worker `invocation`, `pod_uid`, file PVC UID
`file_uid` and independently recorded dataset GUID `file_guid`. This
checks the kubelet mount and wired transport without reading file contents.
Verify application health and database integrity separately. Park the app
before the database. Confirm all mounts and clients are gone and the block
attachment has been fenced. Use `action=stop` with the saved invocations
on both workers before Kestrel. Only then drain the block controller,
retire the NFS server inputs and finish block cleanup. Retire each worker
keytab after worker cleanup. On partial failure reconcile individual units;
never restart a series or withdraw service from a hard mount to retry.

## Recovery

A cold start with the original production ledger is distinct from a restore.
Only a freshly staged independent series with `cold-start` set to the current
kernel boot ID can resume an outstanding writer. The attacher requires empty
LIO, a different recorded boot, an unfenced reservation, the same node and
claim, a live protected attachment and the receipt independently derived from
its UID, the original pod UID and the retained peer key. It reserves the node
before scheduling other slots. Under the exclusive verified backstore lock it
commits the new boot ID before enabling access. It does not change attachment
status or release the finalizer to make recovery possible. A replacement pod,
missing witness, ambiguous grant or deletion needs separate reconciliation;
never synthesize a witness, remove a finalizer or replay a consumed series.
This path is not for restoring snapshots or moving a writer to another node.

A rejected cold slot keeps its reservation. Before consumption of its
admission, that refusal stops fresh grants and rearming but does not skip
checks for other original writers. A missing original pod is a refusal,
not an invitation to wait for a replacement. Once admission consumption
begins, any failure stops all further starts, as does renewal failure.
Published writers remain supervised. Inspect `Slot failed` for the claim,
exception type, attacher function and line against the installed revision;
`cold preflight` means the slot had not begun consumption. Never restart a
failed series to retry a slot.

The worker stages `node.session.timeo.replacement_timeout = 1200` for new
private iSCSI node records. During transport recovery I/O may stall for
20 minutes before errors reach the filesystem. This is not a deadline for
all I/O, a fence, or a guarantee of recovery. Initial login still uses a
5-second timeout. Installing files does not change running Python processes,
existing node records or sessions. Verify `recovery_tmo` in sysfs for each
new session matched by target IQN after a coordinated, clean worker turnover.
Do not log out live clients to apply this setting. Kestrel needs the new
attacher on its next eligible start, not a restart of an active series.

Run `python3 -IB scripts/roost-canary/check_cold_attach.py -v` for offline
ledger, admission and private configuration checks.

Stop reconciliation and fence surviving target sessions before restoring.
Keep `claims.db` with the matching configuration, ZFS identity inventory and
cluster recovery set. Take SQLite backups with its backup API or while stopped
with no outstanding transaction. Never restore the lock file over a live lock.
Compare the cluster UID, claim and PV UIDs, retained policy, ZFS GUID and size
before resuming. Do not create a replacement for a missing publication. A
verified import requires an independent PV UID and ZFS GUID pair passed to
`reconcile` as `restore`; the unattended supervisor does not infer these from
Kubernetes. Resolve ambiguous creation manually. For pending expansion, retain
the exact requested size and retry against the recorded intent, never shrink.

Each pass returns a JSON result per claim. An error on one claim does not
roll back successful peers. A nonzero exit requires inspecting failed claims
or the global configuration error before interpreting the pass as successful.
