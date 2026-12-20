# Standalone Eyrie etcd on Kestrel

## Recurring recovery set

After supervised enrollment, enable `eyrie-recovery.timer` on Kestrel.
Check its next trigger, service result and actual publication every six hours.
The service stages in private tmpfs, checks a stable SQLite backup and ZFS
inventory around the etcd snapshot, and encrypts the archive to Falcon's
pinned public certificate. It keeps one week of `control-*.cms` generations
under `/nest/backup/eyrie-control`, always retaining the newest two. Move
holds outside that naming scheme. Cutover snapshots are separate. No volume
or object contents are included; maintain application backups independently.

For supervised verification on Falcon, compare the complete filename with
Kestrel's journal receipt and check the ciphertext SHA256 suffix. In fresh
root-only tmpfs with core dumps disabled and umask 077, run
`openssl cms -decrypt -binary -inform DER -recip /root/eyrie-recovery/recipient.pem -inkey /root/eyrie-recovery/recipient.key -in "$archive" -out set.tar`.
Discard all output on failure. Require unique regular members exactly matching
`manifest.json` plus the manifest itself and verify every SHA256 before use.
Check `claims.db` read-only with SQLite integrity_check, compare `datasets`
with the fenced inventory, and check the etcd trailer and revision. Treat
all keys as sensitive. Never extract directly onto a host, use stale grants
as fencing evidence, or overwrite a current ledger. Follow the separate
[storage recovery procedure](eyrie-storage-controller.md#recovery). Keep the
recipient private key independently recoverable; never ship it to Kestrel.

## Offline startup

The Puppet class installs the service account, binary checklist and a static unit. It does not download code, create data, enable a service or start it. Keep the unit inactive until an authorized cutover. The [standalone control target](eyrie-control.md#boot-and-recovery) supplies the boot dependency after supervised recovery.

Use the native `nest/tools/eyrie-control` Stage1 image at `sha256:7d58d1acd7738c22ecfd03a0a416314b78e2048aa418531f2997c3d3fcbc8e8d`. Before isolation, stage the six executables from `/opt/eyrie-control/bin` as immutable-to-service, root-owned files at the same path. Verify `sha256sum --strict --check /etc/eyrie-control.sha256` locally, including after offline recovery. Keep a verified offline copy independent of GitLab, Puppet and cluster DNS.

Use dedicated etcd credentials under root-only `/etc/eyrie-etcd`. The server certificate must cover `127.0.0.1` with server authentication. Issue the API and supervised recovery clients with client authentication under `ca.crt`. Use a separate peer issuer `peer-ca.crt` and a peer certificate with the loopback SAN and both usages. Keep signing keys outside the service. Check the exact credentials, chains, expiry and private key permissions before starting.

Restore only a verified, fenced snapshot to a **new** private directory on the approved encrypted local dataset. Use the matched `etcdutl`, name `kestrel`, initial cluster `kestrel=https://127.0.0.1:2380`, initial advertise peer URL `https://127.0.0.1:2380`, an explicit revision bump beyond any observed revision and `--mark-compacted`. Verify the restored database and WAL, owner `eyrie-etcd`, directory mode `0700` and actual mount at `/var/lib/eyrie-etcd` before starting. Never initialize on a missing mount, force a new cluster on live data, or add or remove members during recovery.

Require authenticated endpoint health, a single expected member and leader, no alarms, retained sentinel data, and a committed write before connecting the isolated API. Verify unauthenticated and peer-only client rejection. Before opening the API to workers, verify the preserved cluster identities, encryption configuration, API readiness, egress policy and admission. Keep old writers fenced. Do not infer cutover authorization from a successful recovery drill.
