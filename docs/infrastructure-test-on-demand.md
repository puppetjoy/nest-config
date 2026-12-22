# Infrastructure TEST

Read current replicas, database hibernation and schedule suspension with:

```sh
bolt plan run nest::eyrie::test::infrastructure action=status
```

This reads Kubernetes, not the old power-state ConfigMap. A requested replica
count is not a readiness check. Check both the hibernation condition and the
reported operator phase before a scoped database start.

Joyride TEST, ingress, certificates and jump operate independently of the
parked mirrors. Jump pulls the Nest server image from registry.eyrie so it
can start while registry-test.eyrie is offline.

There is no bulk wake, shutdown or storage inspection action. The guard
rejects aggregate deployments. Use only a service-specific deployment after
checking Roost and OpenEBS claims, scoped bucket credentials, writer isolation and the
rendered schedule state. Do not replay the old ledger or enable legacy
restore jobs. Use the [GitLab recovery procedure](gitlab-registry-recovery.md)
for isolated restore checks. Keep retired media offline.
