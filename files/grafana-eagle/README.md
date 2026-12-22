# Eagle display

Open https://dash.eyrie/ on Nest for the same wall with manual page selection.
The separate Contour HTTPS route uses GitLab's public Nest Wall client
(authorization code with PKCE, `read_user`, exact https://dash.eyrie/callback).
Only Joy's numeric account ID can start a session. The browser sidecar keeps
opaque sessions in memory for eight hours or until rollout. It serves only
the mounted wall and the fixed loopback feed, never Grafana or PromQL.
Keep one replica and update the GitLab egress rule if Falcon moves.

Only the dedicated Firefox profile on Eagle (`~/.local/share/nest-overview/firefox`, mode 0700) holds the client identity. Use `security.default_personal_cert` = `Select Automatically` in that profile only, with the Eyrie server CA trusted. Launch `https://grafana-eagle.eyrie/d/nest-overview/nest-overview?kiosk&refresh=1m`. Do not use this profile for browsing.

The exact kiosk route serves `wall.html`; shared Grafana still serves the
original dashboards. The page alternates every 30 seconds and retries its
fixed `/wall.json` every 20 seconds. The query sidecar joins the mounted
snapshot with panel 1 from nest-overview (including its producer floor and
freshness rules) and the publisher's two-hour series. No query parameters
are forwarded by this route. Restart `nest-overview.service` in Eagle's user
session to pick up HTML changes; the existing local startup probe stays intact.

On Owl, the Puppet-managed `eagle-wall.timer` runs `eagle_wall.py --publish`
as the digest owner every two minutes. It only writes monitoring/eagle-wall
via server-side apply. The mounted file has no credentials. Without --publish
the script prints a read-only preview. After seven minutes the snapshot is
stale. Update HOSTS and the page roster together on fleet changes; put explicit
outage expiry times (Unix seconds) in PLANNED_UNTIL. Online is TCP reachability,
not Puppet success. The RAM panel shows Linux used / total GiB and trends the ratio of summed
used bytes (MemTotal minus MemAvailable) to summed MemTotal,
leaving gaps on incomplete coverage. Uptime, failed unit count, system manager
state and normalized load come from the same sample. Darwin shows only fresh
facts for dynamic values; dashes mean no current reading, not zero.

Hermes and Local LLM show the latest counter pair under Last 2 min
(90–150 seconds allowing timer jitter), without scaling. Last 24 h uses
`tokens.json` in the same ConfigMap, not the graph or recent display.
Each consecutive delta up to 180 seconds expires 24 hours after its end.
During warm-up or after a missed read, reset or model switch, the affected
panel shows **Last 24 h · Partial**. Totals include only observed deltas on
either side of a break. Zero-duration markers preserve breaks in the ledger;
we never estimate usage across them. A dash means no valid reading; zero
means measured inactivity. Full coverage restores **Last 24 h**.
Hermes counters span models per profile.

The publisher joins production controller UIDs through ReplicaSets to running
pods. It sums each pod/container once, rejecting incomplete group readings.
Metrics API CPU is recent cores over the reported window (at most 90 seconds);
RAM is working set. Worker graphs sum node readings including system overhead;
the individual bars use each node's own allocatable denominator. History is
sampled every two minutes. Missing metrics do not imply zero consumption.

The query sidecar strips the publisher's pod membership before serving JSON.
It sums five-minute cAdvisor counter rates by namespace, pod and cgroup UID:
RX + TX on each sandbox eth0, and reads + writes on each pod slice's block
devices. Disk I/O is attributed block traffic, not logical file writes or
all NFS, ZFS or remote storage traffic. Writes can be sparse. Zero means
fresh counters with no measured activity. Missing pairs, duplicate devices,
stale samples or incomplete groups show a dash, as does network for any
app with host-network pods. Rates use decimal bytes per second.

Versions come from application images, service APIs or
app metadata, not chart numbers. Puppet uses the openvox-server package pin
in the running image's build history. Latest is cyan for routine upgrades,
amber for major and lavender for watch. Dotted underlining indicates stale
data, red a failed check. Hover or use accessible labels for details. Only the wall filters routine
TEST and maintenance rows, not the backup policy or shared dashboards.

On ZFS hosts the `eagle_sample` Puppet tag manages `eagle-sample.timer`.
Every two minutes the sampler reads running GitLab and Runner image tags
from rootful Podman, drops to the Nest user, reads ZFS list/status and load,
and atomically replaces one private JSON file per host in `/nest/home/.eagle-wall`.
No network listener or browser credentials are added. Without `--publish`
it prints the sample. Owl rejects samples older than six minutes. Pool identity
is (host, name); Puppet mounts and the last snapshot retain missing pools as
unknown. On permanent retirement remove the old identity from both inventories.
Keep RUNNERS aligned with the managed services. Mixed and partial runner inventories flag Current in amber.
Capacity turns amber at 80% and red at 90%, independent of ZFS health.
Fleet counts logical processors from facts within a day. Worker trends
compare aggregate use with Node capacity. Storage sums size minus free
and size in bytes once per host and pool, including pools beyond Nest's
visible rows. Eyrie counts shared backing pools, not dedicated space.
Maintain EXPECTED_POOLS on pool changes. Keep BACKING aligned with active
LocalPV roots on current nodes
(Falcon data and nest, Owl owl) and Roost on Kestrel, not released volumes
or orphaned affinities on retired nodes. Update WORKERS with the page roster.
Missing inputs suppress the affected total. The `eagle_wall`
tag updates the publisher on Owl. Deploy only these tags for a display change.

Contour passes TLS through to nginx so a direct Service connection also requires the certificate. Grafana trusts only the loopback proxy, which replaces the identity, strips cookies and allows dashboard queries from the expected origin. The datasource accepts only expressions from the two mounted dashboard ConfigMaps. Review dashboard query changes as changes to this allowlist. Bump `desk/provisioning` when changing inline configuration. Server certificates come from cert-manager.

Check expiry with `certutil -L -d sql:$HOME/.local/share/nest-overview/firefox -n eagle-desk` on Eagle. Rotate before December 2029 or on device replacement. Stop the kiosk, retire the old profile and enclosing nest-overview directory securely, then run `bolt script run files/grafana-eagle/enroll.sh -t eagle` as the normal Bolt operator. Existing enrollment is read-only on rerun. Only the public PEM belongs in client-ca.pem. Merge the new anchor and run `bolt plan run nest::kubernetes::deploy_grafana_eagle`. Verify the rollout, denial without the new identity and live Viewer data before restarting the kiosk. To revoke immediately, withdraw this isolated endpoint; shared Grafana is independent.
