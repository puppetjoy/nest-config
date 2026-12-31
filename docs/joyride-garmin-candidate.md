# Garmin gateway — disconnected candidate

`files/app/joyride/garmin-candidate.yaml` is a KubeCM resource map and two separate web env fragments, outside the lookup hierarchy. No plan, service or vhost loads it. Zero replicas, an unresolved backend digest lookup, no Secret objects and no public relay are intentional. Do not apply it or enable a web fragment. Boundary CI checks structure, not runtime behavior.

## Isolated foundation

`nest::eyrie::deploy_garmin_foundation` is a separate release. It reserves
both static Service addresses, requests certificates and provisions the
ledger before installing any workload. No caller or provider credentials,
public route or listener are installed by this plan. The credential-free
proxy policy is not a hostname filter; the proxy is still required.

On first installation only, require an unused namespace, unused static
addresses and no retained Garmin volume. Record the bound PVC UID, PV
name and CSI handle. Require Retain, ReadWriteOncePod, the encrypted Owl
pool and the original binding before any consumer starts. Never reinstall
or recreate a claim on loss of this binding. Stop all consumers, check the
retained PV and restore the original binding and data offline. Reconcile
against the saved ledger before resuming, including after a rollback.

## Private installation on Owl

The bound claim UID is `e56584b5-8848-42b5-8999-27a2c453c22e`. The PV and CSI handle both equal `pvc-` followed by this UID. Never regenerate credentials or rerun initialization after loss. The plans below are separate from the disconnected example. They install no public relay or member routes.

1. Check the original claim, exclusive access, default deny, absence of any consumers and an empty new dataset. Run `python files/app/joyride/garmin_secrets.py pull` and then `bootstrap` in place of `pull`. Repeat each with `--apply` only on first setup. The pull stage projects the Joyride registry Secret for kubelet alone. Bootstrap creates an encrypted key file alongside the encrypted application pair. Back up both files privately with independent recovery access to the eyaml keys. Never copy decrypted inputs into manifests or diagnostics.
2. Run `bolt plan run nest::eyrie::deploy_garmin_initialize` once. Require a completed Job and the isolated restore confirmation. This checks a new database only, not recovery of real provider state. Stop on any partial initialization. Preserve the volume and investigate offline.
3. Check the `provider` stage, then apply it. Run `bolt plan run nest::eyrie::deploy_garmin_gateway` after rechecking the original binding. Confirm both TLS listeners, negative network controls, provider SNI and certificate trust. The pod checks the volume marker and integrity before starting. Roll the pod on certificate or mounted configuration changes. Do not use this plan to force a restart over pending operations.
4. Keep `member` unapplied until the public relay and logging gates pass. It can only project TEST credentials. A separate TEST web rollout is required.

For an offline backup, drain both listeners and stop the Deployment. With exclusive access copy the entire dataset including the binding, locks and SQLite sidecars to encrypted backup. Restore into an isolated disconnected directory, check integrity and compare all five tables and keys privately. Reconcile provider state and uncertain member operations before exposing either listener. Never replace existing state with an empty ledger.

## Private relay installation

Check that 172.21.0.4 is free in the default MetalLB pool on first install.
Run `bolt plan run nest::eyrie::deploy_garmin_relay` separately. Verify
Local source preservation from Gateway (172.22.0.3), Eyrie trust and
rejection without the Apache client certificate before routing traffic.
Only the public listener and cluster DNS are reachable from the relay.
The relay trusts a dedicated self-signed client leaf, not the Eyrie CA
for client authentication. Its combined client PEM is encrypted in Gateway
host data. Keep the decrypted PEM root-only on Gateway and scoped to the
relay proxy worker. Before expiry (December 2028), roll the relay with
both public leaves, replace the Apache identity, verify, then remove the
old leaf. Roll on server certificate renewals as well. A relay deployment
alone neither updates Apache nor enables TEST.

## Public edge rollout

Deploy relay revision 2 before applying `nest::service::joyride_gateway` on
Gateway. Apache uses the private relay name for both SNI and transport Host
(`ProxyPreserveHost On` changes SNI as well). It validates the literal public
Host before proxying; only the mutually authenticated relay reconstructs
that same constant Host for the gateway. No redirect rewriting on this path.
The unprivileged Apache map receives only a constant and caps the combined
burst across all workers. Both Joyride vhosts log status, bytes and timing
only. Keep the normal application catch-all last.

Check the tagged Puppet noop and scope first. Validate the installed Apache
config before graceful reload. Test the three public URLs with synthetic
invalid state and unlinked subjects, check negative paths and marker absence
at every hop, and check the ordinary site and private route denials. On
failure keep member credentials off and preserve the ledger and keys.

## TEST member ingress gate

Require the metadata-only TEST Contour JSON format. The default `envoy` format logs the return query. Check the entire logging path after access logs flush. The restricted private access VIP is not the normal browser ingress and must not be widened.

Run `bolt plan run nest::eyrie::deploy_garmin_member` for TEST routing, network policy and public CA trust. Check the selected Envoy clusters for both route patterns and verify the ordinary site before enabling. The managed web template mounts the public CA by subject hash alongside existing roots. Roll web after CA renewal. The immutable member Secret uses `GATEWAY_TOKEN` and `TOKEN_KEY` with the web-only `GARMIN_TEST_` prefix, not the disconnected example's key names.

Run `python -B files/app/joyride/garmin_secrets.py member` and `python -B files/app/joyride/garmin_member.py` for previews. Require the same qualified image on gateway and TEST web, no pending deliveries and successful public and logging checks. Repeat both in order with `--apply`. The one-time projection uses a resource-version test and preserves the delivery controller's live images and bootstrap identity. Do not redeploy an old full TEST image pin. Verify rollout, authenticated private TLS, enabled settings, member access controls, log suppression and production isolation. For rollback, drain and remove the web-only projection before removing routing. Retain keys and state.

The ordinary TEST `/` backend is `internal-web` on 8003, not the draft's `web` on 8000. Keep the caller on `web` only: route the member endpoints there, including the route-specific send endpoint, with a matching Envoy-to-web policy. Preserve the existing owner/ops routes and verify session and CSRF behavior. Do not attach the caller to the shared environment anchor.

## Required before activation

* Bind `garmin_backend_image` to the qualified immutable backend with `core.garmin_edge`. Use a dedicated namespace, registry pull Secret, restricted namespace writers and one retained, prebound CSI filesystem volume with exclusive pod access. Prove UID 10001 write, flock, fsync, backup and isolated recovery of `/data` including SQLite sidecars and locks. Reconcile grants, pending charges and uncertain sends before accepting traffic after creation or restore. Never scale past one pod. The exec probes connect over TCP because kubelet cannot directly reach pod loopback.
* Manage `garmin-provider` from encrypted Owl Hiera only. Use one client pair, distinct random 64-character lowercase hex callers and independent canonical Fernet vault keys. Project only the TEST caller and its independent keyring (comma-separated version:Fernet keys, first writes) as described above. Keep member credentials on `web` only, never a shared env source. Back up keys privately, stage readers before writer rotation and drain for offline vault migration. Keep host-only sessions, DBs, origins and signing keys separate.
* The credential-free nginx stream proxy maps only the two allowed TLS SNI names to fixed DNS targets. Verify FQDN-restricted TLS egress to `diauth.garmin.com` and `apis.garmin.com` only. Standard NetworkPolicy cannot express that requirement; retain the deny until a verified enforcement path exists. Verify DNS policy, no additive bypass and source identity on both ports. Reserve the private and egress Service IPs in the static band first; reject any collision or drift. The gateway has no DNS egress. Verify both alias lookups go through the proxy and that the provider TLS connection remains end to end. Resolve `garmin-gateway.eyrie` on the TEST web pod via hostAliases pointing at the private Service. Extend Python system trust with the managed public Eyrie CA using a hashed CA directory alongside the default CA file. Never disable verification. Production has no allowed peer. No public route or shared ingress to this Service.
* The current Apache catch-all changes Host. Before it, reserve only the three literal public targets in the candidate for a dedicated authenticated transport to `garmin-public` via `garmin-public-relay`. Validate original authority, method, framing and unnormalized request line at the first hop; preserve `joyridedc.com`, raw target and query over verified TLS. Reject alternate encodings, absolute form, duplicate framing and transfer encoding before any normalization. Disable retries, strip cookies and Authorization and rate-limit there too. Never route to TEST. Member return and signed-in endpoints must stay on their original web paths with session protection intact.
* Suppress sensitive access/error logs and tracing across Apache, relays, both member paths including `/api/garmin/return`, and all application processes before traffic. Verify with synthetic markers, including failed requests, redirect Location and Referer. Exercise TLS, raw paths, limits, isolation, rate limits, missing secrets and restart recovery offline before enabling either caller. Roll back by stopping initiation and sends, draining handoffs and retaining ledger, keys and member state. No portal, consent or production changes are part of this candidate.