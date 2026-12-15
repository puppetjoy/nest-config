# Roost CSI qualification

This is a synthetic qualification harness, not a production storage driver.
There is no deploy hook, embedded credential or formatting command.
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
not automatic reclamation. The canary neither deletes nor formats storage;
allocation does not prove pod access, transport durability or failover.
