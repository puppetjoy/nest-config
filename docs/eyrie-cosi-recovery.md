# Kestrel COSI supervisor recovery

Each supervisor launch gets a fresh suffix shared by its driver, controller
and sidecar, even when the S3 container ID and PID have not changed.
Use `eyrie-cosi-<scope>.service` for lifecycle operations. For inspection,
look for `eyrie-cosi-<scope>-<role>-<suffix>`; no Nest Config consumer
requires a fixed role name. The S3 container name stays `eyrie-s3-<scope>`.

A scope lock covers startup through shutdown. Before minting credentials,
the supervisor checks Podman for legacy and suffixed roles. Only exited or
stopped residues are harmless. If startup refuses, check the unit and
Podman names and states for an active owner or unfinished shutdown. Do not
unlink the lock, replace containers or prune residues. Resolve ambiguous
ownership before proceeding. Systemd retries after 30 seconds.

## Authorized rollout

1. Confirm S3 is already healthy and record its container ID and PID.
   Check the managed change for unrelated storage actions. Apply the script
   through the normal Kestrel Puppet/Bolt path only in an approved window.
   The units require the script but do not subscribe to file changes.
2. At the next COSI start, or with separate restart authority, activate
   `eyrie-cosi-test.service` first, then `eyrie-cosi-production.service`.
   Do not restart S3. COSI follows S3 via `PartOf`, not the reverse;
   `Wants` can start an inactive S3 unit, so stop the rollout if S3 is down.
   Bucket and access reconciliation can pause. Existing S3 traffic should
   continue; this change does not recover an unhealthy SeaweedFS process.
3. For each scope verify one running trio with a common suffix, stable unit
   restart count, normal claim reconciliation, unchanged S3 identity and a
   successful read-only S3 health check. Avoid dumping credentials. If a
   check fails, halt progression. Roll back via managed source and an
   authorized COSI-only restart; the old script needs all fixed names free.

Disconnected regression: `python3 -I spec/files/eyrie_cosi_test.py -v`.
