# Roost CSI qualification

This is a synthetic qualification harness, not a production storage driver.
There is no deploy hook or embedded credential. Only the exporter can initialize
a new synthetic raw file on an empty, verified test dataset.
The optional reconciler uses the operator’s kubectl and Bolt access. Do not install the test clients on workers. Remove the
canary harness once the replacement driver passes live qualification.

Run from the module root as an unprivileged user on an AMD64 Nest builder
with rootless Podman, a recent Linux kernel supporting unique mount IDs,
Python 3.12 or later and unprivileged user and mount namespaces:

```sh
mkdir -p build
git clone --depth 1 -b v6.4.1 https://github.com/kubernetes-csi/external-provisioner.git build/extprov
git clone --depth 1 -b v2.18.1 https://github.com/kubernetes-csi/node-driver-registrar.git build/registrar
bash scripts/roost-canary/build.sh
python3 -B scripts/roost-canary/check_controller.py
python3 -B scripts/roost-canary/check_relay.py
python3 -B scripts/roost-canary/check_exporter.py
for test in serial transfer registration lifecycle; do
  unshare -Urmi --propagation private python3 -B "scripts/roost-canary/check_$test.py" || exit 1
done
```

The build checks both commits and uses their vendored modules offline. Only
the node and registrar have ARM64 outputs. The tests use a disposable tmpfs
root with a separate transport mount namespace and a registration client in
place of kubelet. The tmpfs exception is confined to the tests.

`lifecycle.session` accepts one trusted permit, a previously pinned kubelet
mount namespace, private receipt directory, monotonic boot-time expiry and an
inherited sequenced-packet socket. The transport must independently authenticate
the peer and dataset, enforce exporter fencing, deliver a fresh export marker
and stay alive until detach. Never derive a permit from the publication RPC.
The node only accepts filesystem mode and writable mounts. A busy target must
be unpublished before normal shutdown. A failed detach requires reconciliation
against the receipt, not forced unmount or reuse of the device. A deadline
limits publication, not access to a mount already in use; the exporter must
enforce a separate hard deadline. These tests do not qualify live fencing.

## Transport boundary

`relay.py DEADLINE PERMIT_JSON...` is a stream adapter, not an exporter.
Run only under a bounded private PID, mount and loopback network namespace
with the original network namespace on descriptor 8. The deadline is an
integer CLOCK_BOOTTIME second on the local machine. The launcher must cap
the entire process tree independently, including TLS shutdown and exporter
lifetime. Use a new root-only directory, random 32-byte `epoch` in hex,
`ca.crt` and per-host `<hostname>.crt` and `<hostname>.key` for each run.
Issue only single DNS SAN `<hostname>.lab` certificates for the approved
participants. Do not copy private keys between machines. Never restart the
relay in an existing epoch. The marker is a volume identity check, not a
substitute for the worker certificate.

The server binds only 172.22.4.3:42460. File sessions can reconnect from
both authorized workers. Block sessions consume a single grant before
opening the private Unix socket, including on connection failure. Hold an
exclusive exporter lock on the verified image, stop the exporter and verify
its exit, device detach and mount cleanup before issuing another grant.
The loopback test exercises real TLS against a test echo backend; it does
not establish device fencing or run the privileged launcher.

## Bounded allocation

`classes.json` defines a restricted namespace, a non-attaching driver and
non-default Retain classes. `claims.json` requests one 32 MiB volume per class.
Neither is automatically applied. Only use these with approval for live
synthetic registration, after worker and pool checks. Check for collisions
before creating anything. Never replace existing resources. Use strict API
dry runs and verify the created objects, including namespace and claim UIDs.

`provision.py NAMESPACE_UID FILES_UID BLOCK_UID` is a one-pass controller
run from the project root before starting any consumers. It does not install
a persistent service account or grant a sidecar cluster-wide write access.
It pins claim identity, calls CSI CreateVolume and dispatches only matching
requests through Bolt to the installed Kestrel allocator. The extra quota
covers overhead. Keep this the sole allocation lane while the cap applies.
The controller independently verifies each GUID before requesting a prebound
PV and waits for both sides of the binding. The API server's normal binding
controller updates status. The offline check uses a fixture instead of Bolt.

Preserve receipts. After an interruption reconcile the PV and ZFS identities
before retrying. Never re-create a missing dataset for a previously bound
claim. A partially bound PV, deleted claim or lost receipt requires inspection,
not automatic reclamation. The allocator neither deletes nor formats storage;
allocation does not prove pod access, transport durability or failover.

## Synthetic session only

Use fresh, verified root-owned copies in `/var/tmp/roost-<32 lowercase hex>`
(mode 0700) via inventory Bolt. Never carry a session directory forward.
Check the live namespace, PV, PVC, Pod and node UIDs, source hashes, both
workers’ device and registration state, pool and service health and remaining
budget before starting. Only use independently verified permits. Run one
volume at a time. No automatic lease transfer, replay or fallback on error.
Pin each worker’s locally verified Stage1 digest with `imagePullPolicy: Never`.
Do not pull or unpack images as part of a session.

After a worker reboot, kubelet may still need NodeUnpublishVolume for a
terminating pod even though its mount is gone. Verify boot change, exact
terminating pod UID, claim, prior permit, absence of mounts and sandbox,
exporter shutdown and idle devices. Reconcile only verified dead socket
inodes from the old session. Stage `reconcile.py` with the worker modules,
node, registrar and original permit in a fresh directory, without keys.
Run `python3 -Bu reconcile.py` there under a bounded transient unit. It
rejects all publishes and acknowledges only the exact absent target. Check
pod removal, socket cleanup and CSINode deregistration before any new grant.

* Kestrel: `bash export.sh MODE KIND CLAIM_UID GUID PERMIT_JSON...`.
  `init` requires an empty dataset. Only `block` creates and formats a new
  32 MiB regular file with exclusive create. `resume` requires the original
  image or directory. Every epoch adds a new marker; old markers remain.
  Never use init to recover a failed launch. Inspect the retained data first.
* Each permitted worker: stage the ARM64 binaries as `node` and `registrar`,
  supply only its own `permit.json`, open the host network namespace on FD 8
  and run `timeout -k 5 1250 python3 -Bu worker.py` in a clean environment.
  Run only after the server relay is listening. Registration exposure is not
  acceptance: verify CSINode and the actual pod. Use UID 65534 and write only
  beneath `data/`. Soft NFS mounts bound errors for synthetic I/O only.
* After the pod is removed and kubelet unpublishes, create `stop` in the
  matching worker directory. Verify clean exit, mount, device and CSINode
  cleanup on every participant before creating `stop` on Kestrel. Verify
  the exporter has exited, the lock is free and the dataset is unmounted.
  Unexpected exit, timeout or incomplete cleanup invalidates the session;
  inspect all participants before any new grant. Retain the synthetic data.

The unprivileged exporter test needs QEMU and e2fsprogs. It uses a temporary
local image and Unix socket. It does not run the privileged NFS or NBD
worker, exercise ZFS or qualify live failure cleanup.
