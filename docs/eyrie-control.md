# Kestrel standalone control services

The units are static. Puppet does not stage keys, install the offline payload, move an address, enable boot or start services. Do not start them against a live cluster without a separately authorized, fenced cutover. Follow [etcd recovery](eyrie-etcd.md) first.

Compare the running control-plane arguments with the units before staging. Preserve the issuer, signing keys, service and pod networks, cluster name, front proxy, bootstrap and authorization settings. Check for encryption providers and additional admission configuration before restore; stop on drift. Keep worker networking off Kestrel. Bind the API to the wired address, not every router interface. Preserve the client endpoint separately; the units do not advertise a VIP or update DNS. Verify reachability, firewall policy, the API certificate SANs for all client names, the wired IP and Kubernetes Service, and the in-cluster Service path before reopening traffic.

## Boot and recovery

Puppet stages `eyrie-control.target` disabled on a new host. The target
pulls in the five static services through their existing startup ordering.
It is not a readiness signal or a fence. Stopping the target alone does
not stop its services.

During recovery, keep automatic startup disabled. Check the offline
payload and encrypted mount, restore into empty storage with the old
writers fenced, then verify etcd, egress and the API separately before
starting the controller manager and scheduler. Only after the live checks
below pass, enable `eyrie-control.target` for subsequent boots and verify
the dependency from `multi-user.target`. Do not enable the individual
services. On an ordinary restart use the existing database, not a new
snapshot restore.

## API endpoint transition

Keep `control-plane.eyrie:6443` as the bootstrap and kubelet endpoint. The proposed address is Kestrel's wired `172.22.4.3`, not a new BGP advertisement. Treat changing the `control-plane.eyrie` host record in `data/common.yaml` as a separate cutover. Preserve the earlier `kestrel.nest` record for reverse DNS. Do not alter MetalLB peering to move the API.

1. Before the window, check literal `172.21.255.255` consumers, external kubeconfigs, cached resolutions and client egress policies. DNS TTL alone does not move existing connections. Verify host and Pod reachability, including source NAT, without exposing the API on external interfaces. Do not publish the new answer while the old control plane can still write.
2. After fencing and restore, verify the wired address directly using the cluster CA and `control-plane.eyrie` TLS name. Confirm the original `default/kubernetes` Service still has `10.96.0.1:443`. Inspect both Endpoints and **all** matching EndpointSlices: require only `172.22.4.3:6443`, Ready, with no departing backends. Repeat after a reconciliation interval. Do not infer this from `/readyz` or hand-edit the controller's records.
3. Publish through managed DNS. Verify the answer from both LAN resolvers and the PTR for Kestrel. Check kubelet lease renewal, kube-proxy updates and authenticated Service access from each worker before relying on Calico or cluster DNS. Confirm fresh Pod networking, admission and aggregation. If clients retain stale state, diagnose their actual route and connection before restarting anything. Keep the old writers fenced. Retire the VIP and obsolete peers only after checking client migration and unaffected MetalLB routes.

## Credential layout

Keep each `/etc/eyrie-<role>` directory root-only. Use the exact `LoadCredential` names. Never copy a shared PKI tree into a service. Check chains, key matches, permissions and remaining validity before each supervised transition.

- `apiserver`: `ca.crt` is the cluster CA. `api` is its serving pair, `kclient` the kubelet client pair, `serving.crt` the independent [kubelet serving CA](eyrie-kubelet-serving.md). `front.crt` trusts the request header proxy and `proxy` is the front-proxy-client pair. `etcd.crt` trusts local etcd and `client` is the API's dedicated etcd client pair. Preserve `sa.key` and `sa.pub`.
- `controller-manager`: cluster CA pair, `front.crt`, `sa.key` and the original controller client identity. Only this component receives the cluster signing key.
- `scheduler`: cluster CA certificate and the original scheduler client identity.

For the latter two, `local.conf` uses `https://172.22.4.3:6443`, relative `ca.crt`, `<role>.crt` and `<role>.key` paths, and the corresponding `system:kube-<role>` client. Do not embed admin credentials. Test both identities with cluster DNS unavailable.

## Offline preflight

Generate each `local.conf` with `eyrie-control-check controller-manager` or `eyrie-control-check scheduler` on standard output, staging under umask 077. Keep only the unit's named credentials in each private directory. Use dedicated self-signed roots, separate peer and client trust, and one certificate per file. The API's etcd client subject is `CN=kube-apiserver-etcd-client`. The kubelet client uses `CN=kube-apiserver-kubelet-client,O=kubeadm:cluster-admins` in RFC 2253 order. Confirm these profiles and authorization against the source before staging. Never replace an existing trust root just to pass a check.

Run `eyrie-control-check` as root without arguments before supervised startup. It checks the local binary manifest, role files, key pairs, client subjects, serving names, issuer separation and a one-day minimum certificate lifetime. Compare the manifest, issuer fingerprints and ServiceAccount signing identity against independently retained records: local consistency cannot prove historical identity. Verify the encrypted mount, snapshot and relay separately. Stop on mismatch. This command neither starts services nor enables boot.

The API, controller manager and scheduler each require the ordered `eyrie-control-check.service` oneshot. A failed assertion or check blocks startup. The oneshot does not stay active: a later start transaction rechecks the payload. The mount, nonempty database and WAL assertions guard against a missing restore, not a different dataset mounted at the same path. Verify the actual encrypted dataset identity before activation. The etcd unit retains its own storage assertions so a Kubernetes credential fault cannot prevent supervised database recovery. The relay has separate credentials. This is a startup gate, not ongoing monitoring or a coordinated shutdown mechanism.

## Readiness

Check the egress policy against live registrations, then verify the private socket, both relays, strict kubelet trust, admission and aggregation. The API uses Service IPs, not changing Pod destinations. Unit ordering is not readiness: require authenticated `/readyz`, advancing controller and scheduler leases, actual reconciliation and scheduling, and no restart loop. Test offline boot and crash recovery with the exact staged binaries and mount layout before adding a boot dependency. Keep the old writers fenced throughout recovery.
