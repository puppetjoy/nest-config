# Kestrel standalone control services

The units are static. Puppet does not stage keys, install the offline payload, move an address, enable boot or start services. Do not start them against a live cluster without a separately authorized, fenced cutover. Follow [etcd recovery](eyrie-etcd.md) first.

Compare the running control-plane arguments with the units before staging. Preserve the issuer, signing keys, service and pod networks, cluster name, front proxy, bootstrap and authorization settings. Check for encryption providers and additional admission configuration before restore; stop on drift. Keep worker networking off Kestrel. Bind the API to the wired address, not every router interface. Preserve the client endpoint separately; the units do not advertise a VIP or update DNS. Verify reachability, firewall policy, the API certificate SANs for all client names, the wired IP and Kubernetes Service, and the in-cluster Service path before reopening traffic.

## Credential layout

Keep each `/etc/eyrie-<role>` directory root-only. Use the exact `LoadCredential` names. Never copy a shared PKI tree into a service. Check chains, key matches, permissions and remaining validity before each supervised transition.

- `apiserver`: `ca.crt` is the cluster CA. `api` is its serving pair, `kclient` the kubelet client pair, `serving.crt` the independent [kubelet serving CA](eyrie-kubelet-serving.md). `front.crt` trusts the request header proxy and `proxy` is the front-proxy-client pair. `etcd.crt` trusts local etcd and `client` is the API's dedicated etcd client pair. Preserve `sa.key` and `sa.pub`.
- `controller-manager`: cluster CA pair, `front.crt`, `sa.key` and the original controller client identity. Only this component receives the cluster signing key.
- `scheduler`: cluster CA certificate and the original scheduler client identity.

For the latter two, `local.conf` uses `https://172.22.4.3:6443`, relative `ca.crt`, `<role>.crt` and `<role>.key` paths, and the corresponding `system:kube-<role>` client. Do not embed admin credentials. Test both identities with cluster DNS unavailable.

## Readiness

Check the egress policy against live registrations, then verify the private socket, both relays, strict kubelet trust, admission and aggregation. The API uses Service IPs, not changing Pod destinations. Unit ordering is not readiness: require authenticated `/readyz`, advancing controller and scheduler leases, actual reconciliation and scheduling, and no restart loop. Test offline boot and crash recovery with the exact staged binaries and mount layout before adding a boot dependency. Keep the old writers fenced throughout recovery.
