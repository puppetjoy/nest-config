# Kite retained worker: drained reboot qualification

**Conditional procedure, not clearance to interrupt.** Only the incident owner may execute after independent review, exact-head CI, backup/identity and controller preflight, and the shutdown risks below are resolved. No installed source changes. The worker never fences a target. Keep Kestrel, its original attacher, NFS and Eagle up. No manual logout, unmount, journal write, VA/PVC change, finalizer edit, cold replay, router pause, forced drain or reset. On refusal, missed evidence or ambiguous result, keep the hold, inspect and reconcile; never blindly repeat a step.

## Read-only preparation

Use Bash in the reviewed Nest Config checkout with Bolt modules (or run `bolt` from the prepared canonical project using the absolute reviewed helper path). `P` is the absolute path of the original `.recovery-pins.json`, unchanged, and `D` a new private operator evidence directory outside Git. Never print a receipt or key. Check Bolt identity, sudo transport, the agent's Eyrie context and Kestrel operator all-Pod access first. Keep a single operator lane; hold deployments, restores, manual jobs, autoscalers and other reconcilers that can recreate or redirect clients. Verify controller preflight has independently sealed **these exact bytes** plus both peers and current attachment associations. CLI predicates are separate observations, not atomic authority.

```bash
set -euo pipefail
umask 077
: "${P:?}" "${D:?}"
mkdir -m 700 "$D"
W=$PWD/scripts/roost-canary/worker_maintenance.py
w() { python3 -B "$W" "$@"; }
B=/home/joy/projects/nest/config
b() { local cmd; cmd=$(python3 -c 'import shlex,sys; print(shlex.join(["bash","-euo","pipefail","-c",sys.argv[1]]))' "$2"); (cd "$B" && bolt command run "$cmd" --targets "$1" --run-as root --format json); }
one() { b "$1" "$2" | jq -er --arg h "$1" 'select(.items|length==1)|.items[0]|select(.target==$h and .status=="success" and .value.exit_code==0)|.value.stdout'; }
remote() { python3 -c 'import shlex,sys;print(shlex.join(["python3","-IBc",open(sys.argv[1]).read(),*sys.argv[2:]]))' "$W" "$@"; }
snap() { one "$1" "$(remote snapshot)" > "$D/$1.$2"; }
sha256sum "$P" "$W" > "$D/seal"
old=$(jq -er .kite "$P")
kubectl config current-context
kubectl get nodes -o wide
kubectl get pdb,hpa,cronjob,job,scheduledbackups.postgresql.cnpg.io -A
kubectl get pvc -A -o wide; kubectl get pv -o wide
kubectl get pods -A -o wide --field-selector spec.nodeName=kite
w plan "$P"
for h in kite eagle; do
  snap "$h" before
  w baseline "$P" "$D/$h.before" "$D/$h.before"
  one "$h" 'hostname; systemctl cat eyrie-publish eyrie-block-boot; systemctl show eyrie-publish -p InvocationID -p Restart; lsblk -o NAME,MAJ:MIN,TRAN,SIZE; findmnt -rn -t ext4 -o MAJ:MIN,TARGET,OPTIONS || test "$?" = 1'
done
sha256sum "$D/"*.before >> "$D/seal"
one kite 'systemctl show -p RebootWatchdogUSec -p RuntimeWatchdogUSec; systemctl list-jobs; systemd-inhibit --list; ls -l /dev/watchdog*; crictl ps; crictl pods'
```

Match every claim UID, Bound/Retain PV UID and handle, GUID, size, Pod UID, attachment UID and receipt prefix, session ID/target/state, diskseq, major:minor and exact mount to the sealed controller and host evidence. Two Joyride `FREE` disks with `emergency_ro` (the mount can still say `rw`), only MariaDB `LOGGED_IN` and healthy. Verify session connections and every namespace, no extra attachments or consumers on either node. Verify installed binaries/scripts against reviewed hashes. Eagle is a separate live publisher, not a spare destination: no Roost mounts, sessions or pending requests, identical group identities except node, own unchanged invocation, boot, peer and spent set. Never copy peer material between hosts. Kite and Eagle had seven and two spent markers respectively at inspection; compare actual full lists, not counts. Verify `/run` tmpfs, encrypted persistent store, units enabled as appropriate, `Restart=no`, no other iSCSI startup or automatic deployment. A missing sysfs class or unexpected device needs investigation, not a guessed empty inventory.

## Cordon and evacuate unrelated workloads first

Before cordoning, prove spare capacity and replacement placement (including DaemonSet networking, ingress, DNS, metrics, Calico, cert-manager, OpenEBS and MetalLB). Check singleton availability requirements; if necessary and safe provide a healthy supported redundant replica first, otherwise stop. In particular `default/jump` mounts `/nest` and host SSH keys: verify equivalent backing/identity, no active users or transfers and out-of-band Bolt reachability before evicting it. Wait for GitLab and other active Jobs to finish normally. Inspect terminal Pods, logs and local data; leave terminal records alone. Never evict bare or static Pods or discard local data. Inspect each `emptyDir` and hostPath, including metrics-server tmp and OpenEBS socket-dir; require disposable scratch or verified preservation. A name alone is not proof.

```bash
kubectl cordon kite
kubectl get node kite -o json | jq -e '.spec.unschedulable==true'
w plan "$P"
# Pick ONE reviewed unrelated row from plan, never a DB, client being parked, Job or DaemonSet.
evict_one() {
  local ns=$1 pod=$2 uid=$3 rv=$4
  kubectl -n "$ns" get pod "$pod" -o json | jq -e --arg u "$uid" --arg r "$rv" '
    .metadata.uid==$u and .metadata.resourceVersion==$r and .spec.nodeName=="kite" and
    .metadata.deletionTimestamp==null and any(.metadata.ownerReferences[]; .controller and .kind=="ReplicaSet")'
  jq -n --arg n "$pod" --arg ns "$ns" --arg u "$uid" --arg r "$rv" '
    {apiVersion:"policy/v1",kind:"Eviction",metadata:{name:$n,namespace:$ns},deleteOptions:{preconditions:{uid:$u,resourceVersion:$r}}}' |
    kubectl create --raw "/api/v1/namespaces/$ns/pods/$pod/eviction" -f -
  kubectl -n "$ns" wait --for=delete "pod/$pod" --timeout=180s
}
# evict_one "$ns" "$pod" "$uid" "$rv"
# kubectl -n "$ns" rollout status "deployment/$owner" --timeout=180s
```

Use the verified ReplicaSet's Deployment for `$owner`. Recheck replacement identity, readiness, endpoints, PDB and `w plan` between evictions. A conflict requires fresh review; a 429 is a stop, not permission for DELETE. No bulk `kubectl drain` or age filter: neither can distinguish a stale CSI teardown from a live consumer. Only verified system DaemonSets with no pinned claims may stay active. Leave their services intact.

## Park consumers; preserve exact prior state

Save UID, generation, replicas and suspension for these objects. Review last runs, outstanding transactions and destination dependencies first. Do not roll out a new release. Check for added controllers, clients outside these namespaces, backup Jobs, HPAs and PDBs matching clients or MariaDB; stop on drift. Scale is application shutdown, not a substitute for a denied eviction. The two primary PDBs allow zero evictions; use only [CNPG 1.30 declarative hibernation](https://cloudnative-pg.io/docs/1.30/declarative_hibernation/) under the approved application stop. Never change PDBs.

```bash
kubectl get deploy,sts,cronjob -A -o json | jq '[.items[]|{kind,ns:.metadata.namespace,name:.metadata.name,uid:.metadata.uid,generation:.metadata.generation,replicas:.spec.replicas,suspend:.spec.suspend}]' > "$D/desired"
suspend() {
  local ns=$1; shift
  for job; do
    kubectl -n "$ns" patch cronjob "$job" --type=merge -p "$(kubectl -n "$ns" get cronjob "$job" -o json | jq -ec 'select(.spec.suspend==false)|{metadata:{resourceVersion:.metadata.resourceVersion},spec:{suspend:true}}')"
    kubectl -n "$ns" get cronjob "$job" -o json | jq -e '.spec.suspend==true'
  done
}
suspend joyride joyride-backup joyride-monitor
suspend test joyride-test-artifact-import joyride-test-backup joyride-test-delivery joyride-test-monitor
suspend monitoring joyride-expiry
suspend default bitwarden-backup
kubectl get jobs,pods -A -o wide
# Wait for matching Jobs to finish; ensure no new Jobs or unsuspended schedules.
park() {
  local ns=$1; shift
  for app; do
    kubectl -n "$ns" scale "deployment/$app" --current-replicas=1 --replicas=0
    kubectl -n "$ns" get deploy "$app" -o json | jq -e '.spec.replicas==0'
  done
}
park test joyride-test-access joyride-test-stripe-listener joyride-test-trusted-test joyride-test-internal-web joyride-test-ops joyride-test joyride-test-worker
park joyride joyride-production-access joyride-trusted-production joyride-internal-web joyride-ops joyride joyride-worker
park default bitwarden-vaultwarden
kubectl get pods,endpointslices -A -o wide
kubectl -n default get sts bitwarden-mariadb -o json | jq -e '.spec.replicas==1 and .spec.persistentVolumeClaimRetentionPolicy.whenScaled=="Retain" and (.spec.volumeClaimTemplates|not) and any(.spec.template.spec.volumes[];.persistentVolumeClaim.claimName=="bitwarden-roost-db")'
kubectl -n default exec bitwarden-mariadb-0 -c mariadb -- sh -ec 'MYSQL_PWD=$(cat "$MARIADB_ROOT_PASSWORD_FILE") mariadb --protocol=socket -uroot -NBe "SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE ID<>CONNECTION_ID(); SELECT COUNT(*) FROM information_schema.INNODB_TRX; SHOW GLOBAL STATUS LIKE \"Innodb_buffer_pool_pages_dirty\";"'
w plan "$P"
```

Require all client Pods gone, no endpoint, queue or background client, stable zero other connections/transactions, healthy storage and a verified clean shutdown margin within the existing 30-second grace. If not established stop before scale. `w plan` must now print no rows. Do not touch the already parked test Bitwarden installation. Verify no publishing request in flight: every route already occupied by its exact old Pod, no other grant, no replacement, no new VA, sealed controller admission closed to new work. Obtain fresh matching snapshots and recheck controller preflight before proceeding.

## Inhibit before the first database termination

Use the native markers, not `systemctl mask` (local unit files in `/etc`), not `systemctl stop`. The retained disabled marker prevents boot restoration; `retained()` also refuses it. The live drain marker withdraws new broker listeners, **not** already admitted unpublishes. Never treat it as a barrier for a request already forwarded. This step is not reversible by deleting markers on the old boot.

```bash
sha256sum -c "$D/seal"
for h in kite eagle; do snap "$h" check; w baseline "$P" "$D/$h.before" "$D/$h.check"; done
one kite "set -eu; set -C; umask 077; cd /var/lib/eyrie-publish; test \"\$(cat boot)\" = '$old'; test \"\$(cat /proc/sys/kernel/random/boot_id)\" = '$old'; test \"\$(systemctl show -p InvocationID --value eyrie-publish)\" = '$(jq -er .worker "$P")'; printf %s '$old' > disabled; sync -f .; printf 1 > /run/eyrie-publish/drain; cmp boot disabled; stat -c '%n %a %s' disabled /run/eyrie-publish/drain"
one kite 'ss -xap;  systemctl show eyrie-publish -p ActiveState -p InvocationID; journalctl -b -u eyrie-publish -n 20 --no-pager'
```

Require zero queued clients on each `grant-pvc-*.sock`, no pending requests or alias changes, same controller and publisher and three old routes still serving. The occupied sockets can still show LISTEN: `serve_ext4_series` unregisters them from its selector on accept and does not register them again while draining. Verify one established connection per original grant and no idle slot; `ss` alone is not proof of the selector state. No timeout-based assumed quiescence. Stop on partial writes. Keep both markers through reboot.

```bash
hibernate() {
  kubectl -n "$1" annotate clusters.postgresql.cnpg.io "$2" cnpg.io/hibernation=on
  kubectl -n "$1" get clusters.postgresql.cnpg.io "$2" -o json | jq -e '.metadata.annotations["cnpg.io/hibernation"]=="on"'
}
hibernate test joyride-test-cnpg
hibernate joyride joyride-cnpg
kubectl get pods -A --field-selector spec.nodeName=kite -o wide
one kite 'crictl ps; crictl pods; findmnt -rn -t ext4 -o MAJ:MIN,TARGET,OPTIONS; systemctl status eyrie-publish --no-pager'
```

Confirm both originals absent or deleting with containers and sandboxes stopped, no replacements, no other writers, MariaDB still healthy. If CNPG does not initiate deletion, stop. Do not wait for final `Hibernated` yet. Record MariaDB's exact runtime ID, check Pod UID and restart count, start a log follower **before** scale in a separate operator terminal (`D` as above), verify stream established and keep CRI exit evidence before garbage collection.

```bash
kubectl -n default logs -f bitwarden-mariadb-0 -c mariadb --since=1s --timestamps > "$D/maria.log"
```

```bash
cid=$(kubectl -n default get pod bitwarden-mariadb-0 -o json | jq -er --slurpfile p "$P" 'select(.metadata.uid==($p[0].claims[]|select(.state=="LOGGED_IN").pod))|.status.containerStatuses[]|select(.name=="mariadb" and .ready)|.containerID|capture("^cri-o://(?<id>[a-f0-9]{64})$").id')
one kite "crictl inspect $cid | jq '.status|{id,labels,metadata,state,startedAt}'"
kubectl -n default scale sts/bitwarden-mariadb --current-replicas=1 --replicas=0
# As soon as it exits, before CRI GC:
one kite "crictl inspect $cid | jq -e '.status|{id,labels,metadata,state,exitCode,reason,startedAt,finishedAt}'" > "$D/maria.status"
w shutdown "$P" "$cid" "$D/maria.status" "$D/maria.log"
w drained "$P"
```

Require same attempt and timestamps, normal shutdown, InnoDB and server completion, no errors, clean exit 0, no restart or escalation. `drained` checks API identity, **not** process exit. For all three, require runtime proof, no ready sandbox or active container for any consumer and independent host checks. Missing evidence stops the procedure.

## Last gate before a normal reboot

```bash
one kite 'crictl ps -a -o json | jq -c ".containers[]|[.id,.labels[\"io.kubernetes.pod.uid\"],.state]"; crictl pods; systemctl show eyrie-publish -p ActiveState -p Result -p ExecMainCode -p ExecMainStatus -p MainPID; journalctl -b -u eyrie-publish -u kubelet --no-pager -n 100; ps -eLo pid,tid,state,wchan:32,comm; lsns -t mnt; lsns -t mnt --persistent; findmnt -rn -t ext4 -o MAJ:MIN,TARGET,OPTIONS; lsblk -o NAME,MAJ:MIN,TRAN,MOUNTPOINTS; ls -l /sys/class/iscsi*; systemctl list-jobs; cmp /var/lib/eyrie-publish/boot /var/lib/eyrie-publish/disabled'
one kite 'for d in /proc/[0-9]*/task/[0-9]*; do if test -d "$d"; then awk '\''$3=="8:0" || $3=="8:16" || $3=="8:32" {print FILENAME,$0}'\'' "$d/mountinfo"; fi; done; lsof -nP /dev/sda /dev/sdb /dev/sdc; true'
w drained "$P"
sha256sum -c "$D/seal"
```

Match device numbers afresh. Require successful stable inventories, no pinned or task-only namespace holding the mounts, no users including detached files, aliases, mappings, blocked I/O, outstanding writes, nonempty block `inflight`, unexpected sessions or remaining worker processes/cgroup. The example `lsof` is supplemental, not proof: check regular-file devices, fdinfo, cwd/root/exe/maps, namespace handles and every task; uncertain access, disappearing entries without a stable rescan or unknown namespace is a stop. Verify MariaDB filesystem unmounted normally and durably flushed, no kernel I/O errors for it. Require service **already naturally exited**, no kill, timeout or stale registrar links. `eyrie_broker._ext4` attempts ordinary unmount before final disk validation; disconnected peers may then fail `inventory()` and prevent ACK/logout. An explained failed exit is not a fence. Old kernel iSCSI objects may remain only with exactly sealed identities, no users and no outstanding I/O; keep MariaDB target available until disconnect. There is no requirement that CSI acknowledged unpublish or that the deleting Pod objects have disappeared.

**Unproven transition:** if any backend hangs in disk verification, kubelet never requests unpublish, or the service stays active, there is no qualified forced fallback. `eyrie-publish` waits for outstanding cycles and has internal child kill paths; its unit uses `KillMode=mixed`, `SendSIGKILL=yes`, `TimeoutStopSec=60s`. Normal frontend disposal itself uses `child.kill()` for disposable Go helpers. If even that existing implementation detail is disallowed, this path is not eligible. Kite exposed a watchdog and `RebootWatchdogUSec=10min`. Normal `systemctl reboot` is not a guarantee against watchdog escalation or stalled kernel teardown. Require independent qualification of ordinary shutdown without forced intervention, including watchdog/reset policy, network continuity through flush and no shutdown inhibitors, before **any** interruption. No watchdog reconfiguration here. Offline tests do not prove this hardware transition.

```bash
# Only after all gates, once. A lost transport response is NOT a retry instruction.
one kite 'systemctl --check-inhibitors=yes reboot'
```

## New boot, cleanup without publication, controller handoff

```bash
sha256sum -c "$D/seal"
for h in kite eagle; do snap "$h" held; w held "$P" "$D/$h.before" "$D/$h.held"; done
fresh=$(jq -er .boot "$D/kite.held")
kubectl get node kite -o json | jq -e --arg b "$fresh" '.spec.unschedulable and .status.nodeInfo.bootID==$b and any(.status.conditions[];.type=="Ready" and .status=="True")'
one kite 'journalctl -b -u eyrie-block-boot -u eyrie-publish -u kubelet --no-pager -n 100; crictl ps; crictl pods; lsns -t mnt; lsblk -o NAME,MAJ:MIN,TRAN,MOUNTPOINTS; systemctl show eyrie-block-boot -p ConditionResult -p ActiveState; ls -la /var/lib/kubelet/plugins_registry'
w drained "$P"
```

Require new boot corroborated directly, previous shutdown journal clean, no iSCSI device, mount in any namespace, session, alias, consumer, broker, registrar or runtime admission, unchanged disabled/boot/peer/history. Confirm same on Eagle except its unchanged live idle worker. Check old Pod directories, volume metadata and kubelet logs; do **not** remove them. Kubernetes v1.34.3 `csi_plugin.go:ConstructVolumeSpec` can reconstruct from `vol_data.json` even with no mount; `csi_mounter.go:TearDownAt` requires a CSI client before `removeMountDir`. If old CSI directories remain, verify each against sealed UID, handle and driver, no symlink, no mounted or nonempty target, no other stale Roost metadata. Only then use this bounded window, once, with the native publisher still inhibited. Require original plugin directory and registration link absent and `/run/eyrie-csi` absent. No competing reconciler.

```bash
one kite "$(remote cleanup-only "$(jq -c . "$P")" "$(jq -c . "$D/kite.before")" "$fresh")"
```

This temporary process takes the worker lock and uses the installed registrar and fresh grouped node processes only. `ext4.go:action` returns success for unpublish when no Pod is mapped; only the old Pod path is admitted per volume. Writable publishes fail validation; even a valid read-only request can receive only `deny` then EOF. No broker, resume state, credentials handed to children or login. Kubelet removes its own empty paths. Stop on unexpected request, registration failure or timeout; verify no leftover process, socket, registration or path. No retry by removing metadata or starting the real publisher. Offline pipe tests are **not** a real kubelet/registrar rehearsal.

```bash
kubectl -n test wait --for=condition=cnpg.io/hibernation=True cluster.postgresql.cnpg.io/joyride-test-cnpg --timeout=180s
kubectl -n joyride wait --for=condition=cnpg.io/hibernation=True cluster.postgresql.cnpg.io/joyride-cnpg --timeout=180s
w clean "$P"
kubectl get node kite -o json | jq -e --arg b "$fresh" '.spec.unschedulable and .status.nodeInfo.bootID==$b and ((.status.volumesInUse//[])|length==0)'
kubectl get volumeattachments -o custom-columns=NAME:.metadata.name,UID:.metadata.uid,NODE:.spec.nodeName,DELETING:.metadata.deletionTimestamp,ATTACHED:.status.attached
for h in kite eagle; do snap "$h" handoff; w held "$P" "$D/$h.before" "$D/$h.handoff"; cmp "$D/$h.held" "$D/$h.handoff"; done
sha256sum -c "$D/seal"
```

Hand off the unchanged sealed pins **plus** separate `fresh`, both before/held/handoff snapshots, MariaDB exit and flush evidence, empty API/CRI and namespace checks, PDB/evacuation record and old VAs deleting (or exact independently witnessed completed normal release). `volumesAttached` may remain until fencing; never clear it manually. Require original Kestrel boot and invocation, no target sessions or writers, unchanged Eagle and peers, and **original attacher** normal MariaDB disconnect, flush, fence, release and VA disappearance before failed-series recovery. Coordinate observation while cleanup runs so a fast release is not missed. A stalled VA, changed controller or lost release proof is a stop. No cold fencing of current MariaDB. Keep clients parked and Kite inhibited throughout independent controller and offline storage verification.

## Separate release only

After controller clearance, both old Joyride reservations fenced and released, old VAs gone, fresh matched admission and the **TEST-only** image, rehearsal and journal gates, recheck `clean`, `held`, all pins, peer hashes, spent sets, fresh boot and no in-flight request. Keep all clients parked. Use the original restore once; no `retain`, no editing `boot`, no copying old `/run`. The helper advances saved boot before publishing live inputs; ambiguous or partial completion must not be replayed.

```bash
sha256sum -c "$D/seal"
w clean "$P"
for h in kite eagle; do snap "$h" release; cmp "$D/$h.handoff" "$D/$h.release"; done
one kite "set -eu; cd /var/lib/eyrie-publish; test \"\$(cat /proc/sys/kernel/random/boot_id)\" = '$fresh'; test \"\$(cat boot)\" = '$old'; cmp boot disabled; test ! -e /run/eyrie-publish; test ! -e /run/eyrie-csi; unlink disabled; sync -f .; systemctl start eyrie-block-boot.service"
one kite 'systemctl show eyrie-block-boot -p Result; systemctl show eyrie-publish -p ActiveState -p InvocationID; journalctl -b -u eyrie-publish -n 20 --no-pager'
for h in kite eagle; do snap "$h" restored; w restored "$P" "$D/$h.before" "$D/$h.restored"; done
kubectl get csinode kite -o json | jq -e 'any(.spec.drivers[];.name=="block.roost.eyrie" and .nodeID=="kite" and .allocatable.count==3)'
```

Verify `OnSuccess` registered all three identities, new invocation, same fresh boot, idle, no attempted publication and unchanged history. The original `consume()` opens each retained `used-UID` exclusively before login; even a rejected replay can fail the series, so never probe live. No automatic uncordon, rehydration, scale-up or schedule resumption. Parent separately authorizes TEST first (`kubectl -n test annotate cluster.postgresql.cnpg.io joyride-test-cnpg --overwrite cnpg.io/hibernation=off`), validates new Pod/VA, database durability, application and worker before any production release. Restore only individually cleared desired state; review missed CronJob runs before unsuspending. Keep production untouched and hibernated with no VA through TEST verification. Its later journal window requires the controller procedure’s production-specific GUID lock and fresh independent exclusion; no global attacher lock with TEST active. MariaDB and Vaultwarden need independent release.
