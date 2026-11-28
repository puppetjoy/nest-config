# October 2026 GitLab security rollout preflight (historical)

The [original ^2093 preflight](https://gitlab.joyfullee.me/nest/config/-/blob/538a0d2c684ea6c4a57e77cf4fd4b542482d4895/docs/gitlab-security-rollout-2026-10.md)
preserves the October version inventory, source publication, backup evidence,
and proposed upgrade sequence. It is not a current rollout plan, backup
freshness check, or grant of deployment authority.

Use the [GitLab upgrade and recovery boundaries](gitlab-19-4-upgrade-recovery.md)
for current preflight and recovery. Read back each actual server and runner
version, and check current upstream required stops. Verify Hawk separately;
Eyrie health does not establish Hawk's version or recovery readiness. Keep
TEST-only restore, version-matched backup and database migration boundaries.
