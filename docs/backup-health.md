# Backup publication and capacity

`nest::kubernetes::deploy_monitoring` installs the Falcon reader, PodMonitor,
PrometheusRule and standalone backup-only Alertmanager. Bump the versioned
route ConfigMap name and its Pod reference together when changing routing.
The replica uses ephemeral deduplication state, so a replacement can repeat
an open notification. Allocation runs independently, hourly after each walk.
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
| default/registry | 6h | 165m | current, completion ID and blob tree |
| joyride/joyride and test/joyride-test | 3h | 60m | receipt plus tar or manifest and object sizes |
| media/media | 24h | 120m | media config tar.zst |
| default and test/gitlab-cnpg | 24h | 180m | owned completed Backup plus Barman recovery window |

Allow 15 minutes for scheduling and observation, plus local clock changes.
Only the deliberately suspended, hibernated TEST GitLab mirror is exempt,
until the review date in `files/backup-health.py`. Renew only after checking
both controls. A suspended child of an enabled schedule is not a hold.
Check owner UID, maintenance, capacity and actual lock owners before clearing
any blocker. Do not resume a stale Job or duplicate a controller catch-up.

Weekly budgets in `POLICY` compare allocated file blocks to their rolling
minimum. They are not pool accounting (especially registry block clones).
Watch available space separately. For Joyride, review hot backlog with the
pinned producer's `docs/backup-production.md` maintenance procedure. Keep
two newest originals per format plus daily, weekly, monthly and held copies.
Prepare cold objects only under the shared lock and with sufficient headroom;
verify reconstruction and isolated recovery before a fresh plan and retirement.
Never expire unknown files, failure evidence, unique payloads or holds by age.
Cold bytes can still grow. Review the Barman window against its 14-day policy.

Run `python3 -B spec/files/test_backup_health.py` for scheduler and destination
controls. For a routing drill use one short-lived, clearly labeled NestBackup
canary with `route=nest-backup`, verify delivery and resolution, and check
relay acceptance. Do not simulate failure by moving backups or stopping jobs.
