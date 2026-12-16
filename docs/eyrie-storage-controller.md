# Kestrel retained volume controller

Installation alone does not authorize allocations, start a timer, register a
CSI driver, export files or grant block access. The supervisor reconciles one
explicit set of claims per invocation. It is not an attachment service.

## Inputs

Use a dedicated root-owned `/etc/eyrie-controller` directory (0700) with
regular files `ca.crt`, `token` and `policy.json` (0600). Replace tokens by
atomic rename. Keep `/var/lib/eyrie-controller` (0700, root) on durable local
storage independent of the cluster. Never share this state between clusters.

The JSON policy contains `host` (TLS name or IPv4 address), `port` (integer),
`cluster_uid` (independently verified kube-system namespace UID), `environment`
(`test` or `production`) and a nonempty array `claims`. Each entry names
`namespace`, `claim`, `uid` (PVC UID), `driver`, `storage_class` and a whole
number `ceiling_mib`. Set `server` only for shared files. Recreating a claim
requires a new admission. Removing an admission does not revoke a grant or
release storage.

Grant read access to kube-system namespace metadata, named claims and storage
classes, and PV listing. Creating PVs requires cluster-wide create permission;
RBAC cannot constrain that verb to a resource name. Do not grant it until
admission enforcement restricts the allowed publications. Expansion also needs
attachment listing, named PV get and patch, and named PVC status patch. No
Secret reads, node writes or delete rights are required.

## Recovery

Stop reconciliation and fence surviving target sessions before restoring.
Keep `claims.db` with the matching configuration, ZFS identity inventory and
cluster recovery set. Take SQLite backups with its backup API or while stopped
with no outstanding transaction. Never restore the lock file over a live lock.
Compare the cluster UID, claim and PV UIDs, retained policy, ZFS GUID and size
before resuming. Do not create a replacement for a missing publication. A
verified import requires an independent PV UID and ZFS GUID pair passed to
`reconcile` as `restore`; the unattended supervisor does not infer these from
Kubernetes. Resolve ambiguous creation manually. For pending expansion, retain
the exact requested size and retry against the recorded intent, never shrink.

Each pass returns a JSON result per claim. An error on one claim does not
roll back successful peers. A nonzero exit requires inspecting failed claims
or the global configuration error before interpreting the pass as successful.
