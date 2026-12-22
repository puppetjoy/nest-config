# GitLab Registry on Kestrel

The GitLab chart uses `gitlab-registry` in `roost-s3-test` (namespace
`test`) or `roost-s3-production` (`default`). Never substitute the standalone
[Distribution claim](eyrie-registry-recovery.md). Restore the matching
registry database, objects, filer policy, IAM and COSI state together with
writers and garbage collection fenced. Keep the old endpoint offline. Do
not recreate a claim or initialize an empty bucket to resolve a mismatch.

## Reconcile the write contract

Hold exclusive ownership of bucket policy changes throughout: S3 policy PUT
replaces the entire document and has no compare-and-swap here. From the
published Nest project with Eyrie inventory and the authorized kubeconfig:

```sh
bolt plan run nest::eyrie::gitlab::registry_policy scope=test
# Only for an explicitly missing policy on the recovered binding:
bolt plan run nest::eyrie::gitlab::registry_policy scope=test restore=true
bolt plan run nest::eyrie::gitlab::registry_policy scope=test
```

The plan compares the claim, granted account, BucketInfo and chart storage
Secret, then checks the pinned UID-derived principal and physical bucket on
Kestrel. The admin key stays there. A different policy, new identity or
ambiguous read requires reconciliation, not replacement. The check reports
`missing policy` or `verified private GitLab Registry policy`; a successful
check invocation alone is not readiness. Recheck after any interrupted PUT.

The chart's S3 driver sends `x-amz-acl: private` on upload marker PUT and
multipart initiation. `scripts/gitlab_registry_policy.py` adds only
`PutObjectAcl` and `CreateMultipartUpload` for that ACL and that account
under `docker/registry/v2/*`. The ordinary COSI permissions remain in force.
Do not broaden the grant to lockfiles, the whole bucket or other ACLs.

Using the application binding and pinned TLS, compare a unique private PUT
and GET, delete it and confirm absence. Initiate and abort a private multipart
upload by its exact ID. Require AccessDenied for private PUT and initiation
outside the prefix. Verify authenticated push and byte-checked pull of an
isolated image, then remove its manifest and verify absence. Never delete
shared blobs or run bucket-wide cleanup. Repeat the sequence with
`scope=production` only after TEST storage passes. Verify normal registry
reads before releasing writers. During a live repair do not restart GitLab
or activate the parked GitLab mirror to change an S3 policy.

## TEST metadata recovery without waking the mirror

Keep `test/gitlab-cnpg` hibernated and its ScheduledBackup suspended outside
an on-demand window. Check the `cnpg.io/hibernation` condition and actual
pod count, not the cached primary name. The ObjectStore's `7d` recovery
window is a retention policy, not proof of continuous WAL or fresh backups
while parked. Never prune the last usable base or its WAL by hand.

Fetch a complete base and contiguous archived WAL from the TEST Roost
binding with its pinned CA. Replay a disposable copy on the same PostgreSQL
major version with no network, archiving, application credentials or live
volumes. Check the system identifier and pause beyond the base end LSN.
Read both GitLab and registry databases, validate schema and relationships,
and parse full logical dumps. Match registry references against the TEST
bucket before enabling writes. A storage-driver round trip under a unique
prefix does not qualify GitLab authentication or the metadata database.

For a retention-only change, render `nest::eyrie::gitlab::deploy` with
`namespace=test resources=true gitlab=false render_to=<private-path>`.
Compare all documents privately with the installed `gitlab-resources`
manifest. Only `ObjectStore/gitlab-cnpg-backups.spec.retentionPolicy`
should differ. Apply the same plan without `render_to` and verify policy,
hibernation and schedule suspension. Do not start the application chart.

## Returning GitLab Registry to normal maintenance

The normal chart enables database-backed online GC and expires unfinished
uploads after 168 hours. During recovery explicitly disable both in the
namespace overlay and fence writers before restoring metadata or objects.
Keep these safeguards until the following checks pass, TEST first:

- Compare live and dormant workload specs, Helm manifests and hooks across
  retained revisions with repository-scoped tags and digests. Do not use
  pod status aliases as desired references. Keep `retain-<64 hex digits>`
  tags on digest pins and exclude them from project cleanup policies.
- Verify manifest bytes, child references, configuration and layer links,
  GC tracking rows and S3 blob hashes. Review both GC queues, including
  tagged entries. A queue entry is a request to check reachability, not
  proof that an object can be deleted. Preserve independent recovery of
  unreferenced data and incomplete multipart uploads before expiry.
- Render the application chart privately with `resources=false gitlab=true
  hooks=false`. Compare installed intent and live pod templates. A Registry
  checksum change can also replace the regular Registry migration Job;
  disabling hooks does not suppress it. In parked TEST require suspended
  migrations and zero replicas. In production check migration completion,
  readiness, authenticated reads and collector errors after the rollout.

If verification fails, restore the fences through the same managed chart
and reconcile from backup. Disabling GC does not restore deleted objects.
Never use standalone Distribution garbage collection on this bucket.

## Standalone TEST publication window

Coordinate one window owner. Verify both installed deployments are parked,
no competing writers or active collection jobs exist, and the installed
registry and auth configuration, ingress, trust and image versions match
the intended TEST release. Record the initial replicas and job suspension.

```sh
bolt plan run nest::eyrie::registry::test_window action=open
# After the publication consumer confirms completion and writers drain:
bolt plan run nest::eyrie::registry::test_window action=close
```

This operates on the installed `test` deployments only. Opening checks the
standalone binding and suspended collection schedule before starting auth
then registry. Verify a TLS challenge, authenticated round trip and cleanup
at `registry-test.eyrie` before handoff. On partial startup inspect the two
deployments and close the window if not handed off. Confirm zero replicas,
no serving endpoints and unchanged schedules after closure. Neither action
starts GitLab, migrations, restores or the rest of infrastructure TEST.
