# Backup publication and capacity

## What belongs on Falcon

- Keep a rolling seven days of routine history for irreplaceable state. Count
  from capture, not copy time. Protect the latest verified restore point and
  its verified predecessor where available, even during a prolonged outage.
  A failed, partial or untested replacement cannot displace that floor.
  Preserve the full dependency chain, including shared objects and keys.
- Keep a minimal offline bootstrap kit: recovery instructions, configuration,
  protected credentials and the exact tools or images needed to start recovery
  without the services being restored. Exercise it before retiring its predecessor.
  Rebuild caches, intermediate builds and reproducible artifacts instead of
  backing them up routinely. Stage locally; publish only complete sets here.
- Keep personal and historical archives separate. Age never authorizes removal
  of retired sites, project history, personal exports or media.

### Temporary rollback copies

The operation that creates a copy owns its retirement. Before a Stage 3 reset,
control-plane maintenance or schema upgrade, check for an existing usable
recovery point. If another is necessary, record its exact path, host, owner,
version, capture time, dependencies, holds and review date in the change record.
Keep receipts and unique identities separate from disposable payloads.

Review at successful settlement or seven days after capture, whichever comes
first. Check boot selection and working boot files for host changes, independently
restorable snapshots for etcd, and version-compatible backups and service health
for applications. A live migration, restore, hold, missing key, unknown owner or
sole recovery copy overrides the deadline. Record the exception and next check
with its owner. Revisit outstanding exceptions before creating the next copy.

Under the producer's lock or a confirmed quiet window, recheck references,
readers, writers, file identity and ownership. Remove only the exact superseded
files, never whole backup trees by age. Verify survivors and record removed
paths and allocated blocks separately from net ZFS usage. Recurring producers
must enforce this at publication, not through a shared directory sweeper.

## Monitoring

`nest::kubernetes::deploy_monitoring` installs the Falcon reader, PodMonitor,
PrometheusRule and standalone backup-only Alertmanager. Bump the versioned
route ConfigMap name and its Pod reference together when changing routing.
Keep one `backup-notifier` replica with `Recreate` and clustering disabled.
`monitoring/backup-notifier-state` holds its notification log and silences on
Falcon (`data-crypt`, RWO, mounted at `/state`). Helm keeps this claim on
removal; deleting the PVC can destroy the underlying data. A fresh or stale
log can repeat notifications. Allocation runs independently, hourly after each walk.

The `monitoring` release owns the shared Operator and admission webhooks.
Only matching Prometheus instances in `monitoring` and `test` are in scope;
Alertmanager and Thanos Ruler instances are confined to `monitoring`.
Maintain CRDs from the monitoring chart before version upgrades, never via
TEST hooks. TEST stays paused with Grafana and kube-state-metrics at zero.
Do not start a second operator or sender to recover TEST. Production discovers
monitor objects in `monitoring` and rules there and in `joyride`. It evaluates
both Joyride environments using cluster metrics even with TEST parked.

For recovery, check the claim UID, PV, Falcon placement and mount before
starting the singleton. If restoring state, first stop the sender, preserve
its existing data and restore the matching `nflog` and `silences` together
with UID/GID 65534 on that volume. Do not copy a running writer's files.
Verify `/-/ready`, `/api/v2/silences`, the active alerts, a single ready
Service endpoint and one discovered Alertmanager in Prometheus. Check the
last successful configuration reload, delivery counters and the evaluation
health of `backup-health`, `joyride` and `joyride-test` before and after
replacement. If the volume is unavailable, inspect firing alerts directly;
recreating an empty claim loses suppression state and is not a restore.

No other alert family goes
to the Nest administrator. Check `nest_backup_scan_seconds`, `nest_backup_state`
and the Alertmanager notification error counter before relying on a green view.
The observer reads metadata from the nine existing read-only destination
mounts. Missing mounts prevent startup and trigger observer loss. Receipts and
sizes, including referenced Joyride objects, are not a periodic content scrub.
Restore drills remain necessary.

| Scope | Period | Runtime budget | Publication evidence |
|---|---:|---:|---|
| ai/hermes | 3h | 120m | verified receipt and ZIP |
| ai/honcho | 3h | 30m | metadata and dump |
| default/bitwarden | 3h | 120m | SQL |
| default/gitlab | 3h | 120m | latest link promotion, tar and secrets |
| default/puppet | 3h | 120m | metadata, dump and SSL |
| monitoring/registry-bootstrap | 6h | 180m | current OCI set, required references and fresh checksums |
| joyride/joyride and test/joyride-test | 3h | 60m | receipt plus tar or manifest and object sizes |
| media/media | 24h | 120m | media config tar.zst |
| default and test/gitlab-cnpg | 24h | 180m | owned completed Backup plus Barman recovery window |

GitLab's `default/gitlab-backup` has a six-hour Kubernetes deadline to
allow slow uploads. Its normal runtime budget is still two hours. The
wall warns when a run exceeds that budget; `NestBackupSlow` fires after
one minute over budget. The existing blocked check still applies after
another 15 minutes from the budget boundary.

Allow 15 minutes for scheduling and observation, plus local clock changes.
Only the deliberately suspended, hibernated TEST GitLab mirror is exempt,
until the review date in `files/backup-health.py`. Renew only after checking
both controls. A suspended child of an enabled schedule is not a hold.
Check owner UID, maintenance, capacity and actual lock owners before clearing
any blocker. Do not resume a stale Job or duplicate a controller catch-up.

Weekly budgets in `POLICY` compare allocated file blocks to their rolling
minimum. They are not pool accounting.
Watch available space separately. GitLab Barman keeps a seven-day recovery
window, including the preceding base backup needed to reach the cutoff and
its WAL. Alert above ten days, allowing three daily cycles for the preceding
base and cleanup. While TEST is parked, check the hibernation condition, suspended
schedule and saved resume intent rather than the last schedule timestamp.
After a normal wake, verify plugin discovery, archiving and the next scheduled
backup against the TEST ObjectStore before declaring coverage current.

### Joyride expiry (production and TEST)

`monitoring/joyride-expiry` runs on Falcon every three hours at 02:00,
05:00, etc. UTC, outside both capture windows. The observer stays read-only.
Keep seven days from the original UTC capture name, the newest two completed
points across formats and all holds. No conversion. Under each `.backup.lock`,
maintain `holds.json` as a JSON array of exact archive basenames (`[]` for
none). Readers must take the same lock. Missing ledgers stop deletion.

Run `python3 -IB files/joyride-expiry.py` without options for a locked plan.
Only the scheduled writer passes `--apply`. It withdraws receipts before
unlinking originals, cold indexes and exclusively referenced objects. Unmatched
tars, unknown objects, diagnostic files and quarantine are not garbage.
Unmatched indexes, ambiguous references and `.expiring` markers require
reconciliation under lock; do not clear markers or sweep objects blindly.
Check the worker logs and held list if expired receipts persist or the last
successful sweep exceeds four hours. The six-hour alert delay allows the next
sweep to clear a normal cadence overlap. Exercise the policy with
`python3 -B spec/files/test_joyride_expiry.py`.

Run `python3 -B spec/files/test_backup_health.py` for scheduler and destination
controls. For a routing drill use one short-lived, clearly labeled NestBackup
canary with `route=nest-backup`, verify delivery and resolution, and check
relay acceptance. Do not simulate failure by moving backups or stopping jobs.

## Standalone Eyrie registry

There is no full capture or TEST mirror restore. Falcon holds only the
[offline kit](../files/registry-bootstrap.md) in `/nest/backup/registry-bootstrap`.
`monitoring/registry-bootstrap` verifies all checksums every six hours, resolves
mutable tags and stages changed OCI archives on local disk before switching
`current`. Unchanged archives are hard-linked across the switch. Only the
verification stamp changes on an unchanged run. No registry push credentials
are mounted. Treat the kit like private source; copy under shared `.lock`.

`nest_backup_registry_bootstrap` must be 1. Check the CronJob, its latest
logs, `verified` (nine-hour limit), and `sha256sum -c SHA256SUMS` in the
selected directory. A missing controller reference, changed pin, failed
checksum or suspended verifier is not coverage. Update
`files/registry-bootstrap.images` with new host/CI and controller references,
including the GitLab Workhorse version and all required Linux platforms.
Refresh before cutover and drill the new set before retiring old requirements.
Do not run full captures. On damage preserve the current set, repair from
verified media or re-stage separately; don't edit checksums to clear alerts.

## Reading the [backup dashboard](https://grafana.eyrie/d/nest-backup/backup-health)

1. Check observer age, notifier health and sample age first. The exporter
   polls every five minutes, independent of the allocation walk. A stale
   scan invalidates a green status. An unavailable measurement is not zero.
   Falcon hosts the destinations, reader and notification workload. This
   is a single cluster, not HA: loss of Falcon, Prometheus or SMTP can also
   prevent the alert about that loss from arriving. Look directly at
   Prometheus targets, rule health and delivery counters during an incident.
2. Compare scheduler success with destination age and the freshness budget.
   A recent success with no valid publication is **missing**, not healthy.
   For **missing_schedule**, compare the managed schedule with the API.
   **observation_failed** means unknown: check list permissions, API access,
   cron format and filesystem errors. **maintenance** requires both controls
   and a future review date. **blocked** includes orphaned active references.
   Check running Jobs, deadlines and locks; never start a second writer.
3. Failure counts saturate at two. The reader tracks distinct failed run
   starts under each schedule UID. Prometheus retains observations across
   reader replacements by producer, comparing the prior distinct failure
   with the latest successful completion. History is bounded by seven days
   and actual TSDB retention; runs pruned between polls may be invisible.
   Recheck history if recreating a schedule under the same name. A later
   success clears the failure signal, not the destination requirement.
4. Counts are archive, manifest or marker candidates, not verified restores.
   Fixed-name destinations have no historical series. A Barman window is
   not a restore receipt either. No uniform current drill evidence is
   available here. Consult the producer's independently verified drill.
5. Compare Prometheus discovered endpoints (exactly one), errors and drops
   with notifier readiness, reload success, email attempts and failures.
   Inspect relay acceptance separately. After repair check the original
   alert resolves, including grouped resolution delivery. Do not restart
   the ephemeral sender to clear an alert.

## Reusing the pattern

* Define expected producers and evidence contracts in `POLICY`. Add the
  narrow read-only mount and update the table together. The observer flags
  unlisted `*-backup` CronJobs and CNPG ScheduledBackups without exposing
  arbitrary labels. It compares supported daily or evenly spaced hourly
  schedules and Job deadlines with policy. Missing expected objects still
  have a row; allocation coverage uses per-producer expectations, not totals.
* Export bounded names, units and observation times, never paths, secrets,
  arbitrary exception text or run IDs. Use a PodMonitor with named ports for
  directly selected pods, or a ServiceMonitor for an existing labeled Service.
  Keep selectors local, match the release label and permit only the intended
  scraper. Scraping the notifier does not require widening its network policy.
* Aggregate away pod identity in PrometheusRule before alerting. Use warning
  for sustained producer or capacity issues, critical for broken notification
  transport. Explain the first check and link a runbook and dashboard.
  Keep the default receiver silent. Only production `NestBackup.*` with
  `route=nest-backup` goes to email, grouped by route with a one-minute wait,
  ten-minute group interval, daily repeat and resolutions. Production still
  observes the managed TEST backups. Never give trial rules this route or
  production discovery labels. Use a distinct trial dashboard selector and UID:
  existing Grafana sidecars can search across namespaces.
* Provision `files/backup-health.json` through the labeled ConfigMap and
  existing Prometheus datasource. Render the pinned release via the deploy
  plan's `render_to` path, compare installed resources, run `promtool check
  rules` on the rendered rule spec, and save that spec as `rules.yaml` next
  to a copy of `spec/files/backup-health-rules.yaml` for `promtool test rules`.
  After rollout check actual targets, all panel queries, rendering and alert
  continuity. Roll back the scoped source through the same managed release.

## Check shared monitoring after recovery

Keep the chart's optional Alertmanager disabled. The persistent
`backup-notifier` Deployment is the sender; a missing Alertmanager custom
resource is expected. Check its single ready EndpointSlice address against
`data.activeAlertmanagers` from Prometheus `/api/v1/alertmanagers`. Ignore
rejected discovery candidates in `droppedAlertmanagers` for that count.

From the notifier, query `http://kube-prometheus-stack-prometheus:9090`
with `wget -qO-` and the following paths:

* `/api/v1/targets`: check the scrape pool names for unexpected TEST
  monitors. Cluster metrics can include TEST workloads by design.
* `/api/v1/rules`: check evaluation health and firing alerts in `nest.backup`,
  `joyride` and `joyride-test`. Compare firing alerts with the notifier's
  `/api/v2/alerts` on `http://localhost:9093` after the next evaluation.
* `/api/v1/alertmanagers`: if the active address is missing or duplicated,
  check the Service selector and Prometheus alerting endpoints before
  changing any replicas.

Check the notifier's `/metrics` for a successful reload and changes in
email attempts and failures. A successful attempt is not inbox confirmation.
For a sender replacement, preserve the state described above, check relay
acceptance and resolution, and investigate unexpected repeats before
retiring the previous recovery copy.
