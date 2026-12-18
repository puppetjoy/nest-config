# Infrastructure test mirrors: explicit on-demand operation

Infrastructure mirrors in namespace `test` normally remain parked. Joyride TEST
is **not** this lifecycle boundary: its application, access service, delivery,
import, backup and monitoring jobs remain available, using production Ceph.
Namespaces, definitions and persistent volumes are never deleted.

Run from the current Nest config checkout with its normal Bolt inventory,
installed modules, Kubernetes context and credentials:

```sh
bolt plan run nest::eyrie::test::infrastructure action=status
```

`status` reads the recorded phase, not live health. The saved replica counts
and backup settings predate the storage migration. **Do not replay them.**
Bulk start and deployment are retired; the guard rejects callers before
modifying the mirrors. Keep the `infrastructure-test-power-state` ConfigMap
for recovery identity checks. Never replace it with guessed counts.

For an explicitly scoped storage recovery only, first check production health,
consumer identities, isolation and the shared CSI impact below. Do not run
concurrent deployments. `action=inspect-storage` starts only the guarded
monitors, tools, OSDs, managers and MDS. It preserves `noout`, reconciliation
fences, hibernation and suspended schedules. It never starts RGW. End the
inspection with `action=stop` and verify the parked state independently.
An incomplete transition requires diagnosis, not an application wake.

The recovery render omits the TEST dashboard and object-store ingress routes
and the block and filesystem StorageClasses. Do not reinstall these classes to
inspect existing volumes. The CSI quiet check tracks bound PVs by driver even
without a class. Keep the bucket class for retained ObjectBucketClaim lookups;
it is not a destination for new buckets. Do not uninstall the Ceph release or
replay an old Helm revision to reconcile the retained resources.

## Scope and ordering

Parked mirrors: GitLab (webservice, Sidekiq, Gitaly, shell, KAS, registry,
Prometheus and toolbox), its Valkey and PostgreSQL; OpenVox/Puppet server,
PuppetDB, Puppetboard and PostgreSQL; standalone test registry; test Bitwarden
and MariaDB; duplicate test monitoring; and test
Ceph's RGW, managers, MDS, OSDs, monitors, exporters, crash collectors and toolbox.
The PostgreSQL instances use CloudNativePG's supported hibernation annotation.

Retained: Joyride TEST and its schedules, test jump service, test ingress and
certificate services, shared CNPG and Rook operators, production storage,
production applications and production monitoring. Desktop/media services are
outside this operation.

Stop first rejects active GitLab builds/queues, infrastructure Jobs, unknown
PVC consumers, unsuspended infrastructure CronJobs, new HPA ownership and
unhealthy/unreplicated test storage. Infrastructure restore/GC CronJobs must
remain deliberately suspended; this helper never resumes them. It suspends
only matching infrastructure ScheduledBackups and remembers their
original policy. Application writers stop before databases. External CephFS
sessions or RBD watchers prevent storage shutdown; Ceph's verified internal
manager session is permitted and its manager stops before the MDS. Test Ceph
must have every OSD up/in and every PG active+clean. Existing device-performance
warnings are not bypassed integrity checks.

The helper labels only the named test Ceph CRs and daemon workloads with Rook's
`ceph.rook.io/do-not-reconcile` control. It never stops the shared Rook operator.
It remembers whether `noout` was already set and keeps it during recovery. Prometheus CRs are paused before their workloads stop.

### Shared CSI native-client barrier

Unmounting the last TEST volume does not close CSI's cached native Ceph control
clients. Ceph 20.2.1's async messenger can busy-loop on immediate socket errors
when a monitor Service has no endpoints. The Ceph-CSI 3.17.1 release includes RBD
connection-leak fixes and a newer base image, but the inspected Ceph 20.2.4
reconnect implementation still treats `EALREADY` as pending. An image upgrade or
an invented backoff flag is not a demonstrated correction for this scenario.

Before taking monitors offline, `stop` now releases retained TEST control clients:

- Existing external TEST CephFS sessions and RBD watchers must already be gone.
- Production identity, up/in OSDs and clean replicas are checked separately.
  Existing capacity/performance/crash warnings are reported, not erased or
  mistaken for a requirement for literal `HEALTH_OK`.
- A 150-second quiet barrier matches the deployed CSI request deadline. Claim
  binding, requested/capacity size, resize conditions, attachment state and
  mounted-consumer identities must remain stable. Do not run a competing
  deployment or lifecycle operation; this does not lock other Kubernetes users.
- Only a shared node/controller pod with process-owned sockets to TEST monitor
  Service IPs is evicted, one at a time, with its exact UID precondition. Normal
  termination and PodDisruptionBudgets apply. Its existing DaemonSet/ReplicaSet
  creates the replacement; driver definitions and cluster mappings never change.
- Driver process discovery uses the container cgroup, **not PID 1**: RBD node
  plugins use the host PID namespace. Userspace CephFS/FUSE or RBD/NBD clients
  refuse this path; the supported data plane is kernel CephFS/krbd.
- Replacement readiness, absence of retained TEST sockets, unchanged kernel
  mount paths/sources, PVC/PV identities and production replicas are verified
  before advancing. A failure leaves the lifecycle incomplete and does not take
  the monitors offline.

This is a recurring lifecycle cache-release barrier, not a one-time restart or
an upstream messenger fix. Idle drivers without TEST sockets are not recycled.
The driver image currently supplies Python 3 for the read-only process probe;
a missing interpreter or unknown driver shape fails closed. To roll this change
back, revert the barrier in source and redeploy through the normal Puppet code
path. Kernel mounts and stored data require no rollback. The old parking behavior
can reproduce the reconnect spin, so do not use it as a CPU mitigation.


## Entry points

Render individual deployments with `render_to` where supported. The parked
GitLab chart uses Roost and disables upgrade hooks. Legacy registry, OpenVox,
monitoring and TEST Ceph activation remain fenced, including initialization.
Use `nest::puppet::deploy backend=prod` for normal production publication.
Combined backends and dual-registry manifest mirroring refuse before the
first deployment or push. Re-enable each mirror separately only after its
storage, schedules, ingress and external effects have been qualified.

## Memory policy and rollback

Production HDD OSDs have a soft `osd_memory_target` of 6442450944 bytes (6 GiB).
Test HDD OSDs use 4294967296 bytes (4 GiB) and test SSD OSDs 2147483648 bytes
(2 GiB) while awake. KubeCM/Rook `cephConfig` device-class masks own these
settings. These are autotuned cache targets, **not hard cgroup limits** or total
OSD RSS guarantees. Existing overhead/residency can exceed the target. Do not
force restarts or flush caches to make a measurement look smaller. Verify the
running daemon's effective target after source convergence; persistent config
alone does not override every startup default on a newly started daemon.

To undo a memory-policy change, revert the corresponding Hiera entry,
redeploy the existing Ceph KubeCM plan, and verify effective daemon config;
retain measured production/storage headroom rather than blindly restoring the
old node-scale fallback.

Falcon no longer reserves hugepages for Caracara. The retired guest's storage
and private XML remain archived; do not restore or start it as part of this
lifecycle. See [Falcon graphics and guest retirement](falcon-nvidia.md).

GitLab's bundled production Prometheus remains enabled: the shared stack does
not currently scrape GitLab's application targets, so equivalent coverage has
not been demonstrated. Park only its test duplicate with the other mirrors.
