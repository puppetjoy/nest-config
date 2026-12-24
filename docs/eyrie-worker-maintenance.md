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
one kite 'systemctl list-jobs; systemd-inhibit --list; systemctl cat reboot.target shutdown.target final.target systemd-reboot.service; crictl ps; crictl pods'
one kite "$(remote watchdog)"
kubectl get node kite -o jsonpath='{.metadata.uid}' > "$D/node.uid"
: "${REHEARSAL:?reviewed comparable shutdown timing JSON required}"
jq -e '.imageID and (.worst_ms>0 and .worst_ms<=15000)' "$REHEARSAL"
sha256sum "$REHEARSAL" "$D/node.uid" >> "$D/seal"
```

Match every claim UID, Bound/Retain PV UID and handle, GUID, size, Pod UID, attachment UID and receipt prefix, session ID/target/state, diskseq, major:minor and exact mount to the sealed controller and host evidence. Two Joyride `FREE` disks with `emergency_ro` (the mount can still say `rw`), only MariaDB `LOGGED_IN` and healthy. Verify session connections and every namespace, no extra attachments or consumers on either node. Verify installed binaries/scripts against reviewed hashes. Eagle is a separate live publisher, not a spare destination: no Roost mounts, sessions or pending requests, identical group identities except node, own unchanged invocation, boot, peer and spent set. Never copy peer material between hosts. Kite and Eagle had seven and two spent markers respectively at inspection; compare actual full lists, not counts. Verify `/run` tmpfs, encrypted persistent store, units enabled as appropriate, `Restart=no`, no other iSCSI startup or automatic deployment. A missing sysfs class or unexpected device needs investigation, not a guessed empty inventory.

**Stop before interruption** if watchdog or shutdown policy is unsafe. Kite previously exposed a 10-minute reboot watchdog. Require zero systemd runtime, reboot and kexec watchdogs, inactive hardware, no independent BMC, hypervisor, fencing, panic or userspace reset timers, no forced action or job timeout on the shutdown path. Inspect dependencies and effective drop-ins as well as the helper's selected units. A typical `reboot.target` with `JobTimeoutAction=reboot-force` fails. Missing properties, unexpected inhibitors or an unqualified platform also fail. This procedure does not change watchdogs, units or firmware. Resolve any such blocker separately **before** parking workloads.

`REHEARSAL` is private measured evidence, **not** an estimate: `imageID` from the same Pod image digest and integer `worst_ms` from independently witnessed normal CRI termination of an isolated equivalent database at least as large, under comparable storage pressure, configuration and signal path. Verify the underlying evidence, normal logs and flush before use. Reserve at least half of the 30 s grace; require no preStop, no dirty buffer pages, no transactions, no other connections and normal fast shutdown mode 1 immediately before scale. No rehearsal, no scale. Neither a zero page count nor a historical clean log alone proves timing.

## Capture the original service exit (before interruption)

Only with authorized kernel tracing available, use an isolated tracefs instance. No global tracer changes. Check the installed scripts, parentage, cgroup, executable names, start times and invocation before and after arming. Supply the four independently identified process leaders below; `daemon` is the direct `iscsid` child controlled by `private_daemon`, not a helper. No PID reuse, extra broker, restart or lost events acceptable. Qualify collection on an isolated equivalent kernel first. An absent trace facility or incompatible format is a stop, not permission to infer success from an empty cgroup.

```bash
inv=$(jq -er --arg approved "${APPROVED_INVOCATION:?exact approved invocation required}" '.worker|select(.==$approved and test("^[a-f0-9]{32}$"))' "$P")
one kite 'systemctl show eyrie-publish -p MainPID -p InvocationID -p ControlGroup; ps -e -o pid,ppid,lstart,comm,cgroup'
: "${publisher:?}" "${wrapper:?}" "${broker:?}" "${daemon:?}"
jq -en --argjson p "$publisher" --argjson u "$wrapper" --argjson b "$broker" --argjson d "$daemon"   '{publisher:$p,unshare:$u,broker:$b,daemon:$d}|select(([.[]]|unique|length)==4 and all(.[];type=="number" and .>1 and floor==.))' > "$D/pids"
filter=$(jq -r '[.[]|"pid == \(.)"]|join(" || ")' "$D/pids")
tr=/sys/kernel/tracing/instances/eyrie-$inv
one kite "test \"\$(systemctl show eyrie-publish -p InvocationID --value)\" = '$inv'; mkdir '$tr'; cd '$tr'
  echo 0 > tracing_on
  echo '($filter) && sig == 9' > events/signal/signal_generate/filter
  echo '$filter' > events/sched/sched_process_exit/filter
  echo 1 > events/signal/signal_generate/enable
  echo 1 > events/sched/sched_process_exit/enable
  echo 1 > tracing_on
  cat tracing_on events/{signal/signal_generate,sched/sched_process_exit}/{filter,enable}
  ps -e -o pid,ppid,lstart,comm,cgroup"
sha256sum "$D/pids" >> "$D/seal"
```

Require the filters and both enables read back exactly and monitoring remain continuous through natural exit. SIGKILL to the unshare wrapper (which has `--kill-child`), broker or daemon is a stop even if disposable frontend cleanup is expected. Class-only `TimeoutExpired` from either Python process is also a stop. Monitor the invocation journal and trace throughout: a daemon timeout can be masked by another exception; an empty journal search alone never suffices. Stop subsequent steps immediately on unexpected exit or signal.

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

Run the full no-scale check now, including a CRI log-path and attempt check. Compare the Pod and StatefulSet owners with the saved originals.

```bash
metrics() {
  kubectl -n default exec bitwarden-mariadb-0 -c mariadb -- sh -ec 'MYSQL_PWD=$(cat "$MARIADB_ROOT_PASSWORD_FILE") mariadb --protocol=socket -uroot -NBe "SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE ID<>CONNECTION_ID(); SELECT COUNT(*) FROM information_schema.INNODB_TRX; SHOW GLOBAL STATUS LIKE \"Innodb_buffer_pool_pages_dirty\"; SELECT @@GLOBAL.innodb_fast_shutdown;"'
}
pre_db() {
  local prefix=$1
  sha256sum -c "$D/seal"
  kubectl -n default get sts bitwarden-mariadb -o json > "$prefix.sts"
  rv=$(jq -er 'select(.spec.replicas==1 and .spec.persistentVolumeClaimRetentionPolicy.whenScaled=="Retain")|.metadata.resourceVersion' "$prefix.sts")
  metrics > "$prefix.metrics"
  kubectl -n default get pod bitwarden-mariadb-0 -o json > "$prefix.pod"
  cid=$(jq -er '.status.containerStatuses[]|select(.name=="mariadb" and .ready)|.containerID|capture("^cri-o://(?<id>[a-f0-9]{64})$").id' "$prefix.pod")
  one kite "$(remote observe-db "$(jq -c . "$P")" "$cid")" > "$prefix.before"
  w prescale "$P" "$prefix.pod" "$prefix.before" "$REHEARSAL" "$prefix.metrics"
  if [[ $prefix == "$D/maria" ]]; then
    cmp <(jq -Sc '{id,metadata,startedAt,boot,file,logPath}' "$D/check.before") <(jq -Sc '{id,metadata,startedAt,boot,file,logPath}' "$prefix.before")
    jq -e --slurpfile old "$D/check.sts" '.metadata.uid==$old[0].metadata.uid and .metadata.generation==$old[0].metadata.generation' "$prefix.sts"
  fi
}
pre_db "$D/check"
```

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

Confirm both originals absent or deleting with containers and sandboxes stopped, no replacements, no other writers, MariaDB still healthy. If CNPG does not initiate deletion, stop. Do not wait for final `Hibernated` yet. Record the exact runtime attempt, host time and CRI log inode/offset **before** scale. No `jq` conversion of nanosecond integers. The post-exit read must complete before GC or rotation. Verify `crictl` exposes these fields and timestamps on the running instance in preparation; never substitute a Pod-wide log or an earlier attempt. Keep evidence private. Compare both preflights and require the same Pod, image, attempt and controller.

```bash
# After both CNPG shutdown requests, immediately before scale:
pre_db "$D/maria"
sha256sum "$D/maria.before" >> "$D/seal"
kubectl -n default scale sts/bitwarden-mariadb --resource-version="$rv" --current-replicas=1 --replicas=0
# Observe CRI exit immediately; use only the same ID. No repeat of scale.
one kite "$(remote observe-db "$(jq -c . "$P")" "$cid" "$(<"$D/maria.before")")" > "$D/maria.after"
sha256sum -c "$D/seal"
w shutdown "$P" "$D/maria.before" "$D/maria.after"
kubectl -n default get sts bitwarden-mariadb -o json | jq -e '.spec.replicas==0'
w drained "$P"
```

Require one observed uninterrupted attempt, ordered complete raw CRI records from the new bytes only, completion by 25 seconds **from observation**, no restart, error, kill or escalation. Check CRI-O and kubelet journals independently. `drained` checks API identity, **not** process exit. For all three require no ready sandbox or active container for any consumer, no newer attempt, and independent host checks. Missing evidence stops the procedure.

## Last gate before a normal reboot

```bash
one kite 'crictl ps -a -o json | jq -c ".containers[]|[.id,.labels[\"io.kubernetes.pod.uid\"],.state]"; crictl pods; systemctl show eyrie-publish -p ActiveState -p Result -p ExecMainCode -p ExecMainStatus -p MainPID; journalctl -b -u eyrie-publish -u kubelet --no-pager -n 100; ps -eLo pid,tid,state,wchan:32,comm; lsns -t mnt; lsns -t mnt --persistent; findmnt -rn -t ext4 -o MAJ:MIN,TARGET,OPTIONS; lsblk -o NAME,MAJ:MIN,TRAN,MOUNTPOINTS; ls -l /sys/class/iscsi*; systemctl list-jobs; cmp /var/lib/eyrie-publish/boot /var/lib/eyrie-publish/disabled'
one kite "cd '$tr'; test \"\$(cat tracing_on)\" = 1; echo 0 > tracing_on
  cat events/{signal/signal_generate,sched/sched_process_exit}/{filter,enable}
  cat per_cpu/cpu*/stats" > "$D/trace.stats"
one kite "cat '$tr/trace'" > "$D/trace"
one kite "journalctl -b --no-pager -o cat _SYSTEMD_INVOCATION_ID=$inv" > "$D/invocation"
w exits "$D/pids" "$D/trace" "$D/invocation" "$D/trace.stats"
# Require unchanged filters, no dropped/overwritten/lost events on any CPU,
# no competing trace reader and one natural exit per pinned process. Then:
one kite "rmdir '$tr'"
# Use only independently reverified whole-disk names, in sealed claim order.
: "${maria_disk:?}" "${test_disk:?}" "${production_disk:?}"
one kite "$(remote no-users "$maria_disk" "$test_disk" "$production_disk")"
w drained "$P"
sha256sum -c "$D/seal"
```

Match device numbers afresh. Require successful stable inventories, no pinned or task-only namespace holding the mounts, no users including detached files, aliases, mappings, blocked I/O, outstanding writes, nonempty block `inflight`, unexpected sessions or remaining worker processes/cgroup. The task census is supplemental, not proof: independently check regular-file devices, fdinfo, cwd/root/exe/maps, namespace handles and every task; uncertain access, disappearing entries without a stable rescan or unknown namespace is a stop. Verify MariaDB filesystem unmounted normally and durably flushed, no kernel I/O errors for it. Require service **already naturally exited**, no kill, timeout or stale registrar links. `eyrie_broker._ext4` attempts ordinary unmount before final disk validation; disconnected peers may then fail `inventory()` and prevent ACK/logout. An explained failed exit is not a fence. Old kernel iSCSI objects may remain only with exactly sealed identities, no users and no outstanding I/O; keep MariaDB target available until disconnect. There is no requirement that CSI acknowledged unpublish or that the deleting Pod objects have disappeared.

**Unproven transition:** if any backend hangs in disk verification, kubelet never requests unpublish, or the service stays active, there is no qualified forced fallback. `eyrie-publish` waits for outstanding cycles and has internal child kill paths; its unit uses `KillMode=mixed`, `SendSIGKILL=yes`, `TimeoutStopSec=60s`. Normal frontend disposal itself uses `child.kill()` for disposable Go helpers. Only automatic disposable helper cleanup and the risk during ordinary unpublish of the exact pinned invocation are in scope. Actual broker or daemon timeout escalation is not. Kite exposed a watchdog and `RebootWatchdogUSec=10min`. Normal `systemctl reboot` is not a guarantee against watchdog escalation or stalled kernel teardown. Require independent qualification of ordinary shutdown without forced intervention, including watchdog/reset policy, network continuity through flush and no shutdown inhibitors, before **any** interruption. No watchdog reconfiguration here. Offline tests do not prove this hardware transition.

```bash
# Only after all gates, once. A lost transport response is NOT a retry instruction.
one kite "$(remote watchdog) && systemctl --check-inhibitors=yes reboot"
```

## New boot, cleanup without publication, controller handoff

```bash
sha256sum -c "$D/seal"
for h in kite eagle; do snap "$h" held; done
fresh=$(jq -er .boot "$D/kite.held")
for h in kite eagle; do w held "$P" "$D/$h.before" "$D/$h.held" "$fresh"; done
sha256sum "$D/"*.held >> "$D/seal"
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
for h in kite eagle; do snap "$h" handoff; w held "$P" "$D/$h.before" "$D/$h.handoff" "$fresh"; cmp "$D/$h.held" "$D/$h.handoff"; done
sha256sum -c "$D/seal"
```

Hand off the unchanged sealed pins **plus** separate `fresh`, both before/held/handoff snapshots, MariaDB exit and flush evidence, empty API/CRI and namespace checks, PDB/evacuation record and old VAs deleting (or exact independently witnessed completed normal release). `volumesAttached` may remain until fencing; never clear it manually. Require original Kestrel boot and invocation, no target sessions or writers, unchanged Eagle and peers, and **original attacher** normal MariaDB disconnect, flush, fence, release and VA disappearance before failed-series recovery. Coordinate observation while cleanup runs so a fast release is not missed. A stalled VA, changed controller or lost release proof is a stop. No cold fencing of current MariaDB. Keep clients parked and Kite inhibited throughout independent controller and offline storage verification.

## Separate release only

After controller clearance, both old Joyride reservations fenced and released, old VAs gone, fresh matched admission and the **TEST-only** image, rehearsal and journal gates, recheck `clean`, `held`, all pins, peer hashes, spent sets, fresh boot and no in-flight request. Keep all clients parked. Never remove `disabled` manually or call `retain` or the boot unit. `activate` uses the installed boot helper's private writes, validation and stale registrar check under the library and worker locks. It stages fresh inputs, fsyncs `disabled.pending` **before** changing saved boot, and keeps `disabled` through saved boot sync, registrar check and runtime rename. Only then does it withdraw `disabled` for the explicit publisher start. Native boot validation rejects the extra pending file on any subsequent boot even though this boot's `retained()` allows start. `commit` alone restores future automatic boot admission after independent readback. An interruption can leave a running publisher: maintain the external no-client/no-VA hold, inspect both markers, `boot`, `.new` files, registrar and invocation. Do not replay, remove markers or infer failure from lost transport.

```bash
sha256sum -c "$D/seal"
fresh=$(jq -er .boot "$D/kite.held")
controller=$(jq -er '.controller|select(test("^[0-9a-f]{32}$"))' "$P")
release_gate() {
  sha256sum -c "$D/seal"
  test "$(one kestrel "cat /run/eyrie-attach.maintenance-$controller/fresh")" = "$fresh"
  test "$(one kite 'cat /proc/sys/kernel/random/boot_id')" = "$fresh"
  test "$(kubectl get node kite -o jsonpath='{.metadata.uid}')" = "$(<"$D/node.uid")"
  w node "$fresh"
  w clean "$P"
  kubectl get volumeattachments -o json | jq -e 'all(.items[];.spec.attacher!="block.roost.eyrie")'
  snap eagle check
  cmp "$D/eagle.before" "$D/eagle.check"
}
for h in kite eagle; do snap "$h" release; cmp "$D/$h.handoff" "$D/$h.release"; done
release_gate
one kite "$(remote activate "$(jq -c . "$P")" "$(jq -c . "$D/kite.before")" "$fresh")"
release_gate
snap kite active
w active "$P" "$D/kite.before" "$D/kite.active" "$fresh"
new=$(jq -er '.invocation|select(test("^[0-9a-f]{32}$"))' "$D/kite.active")
one kite "journalctl -b --no-pager -o cat _SYSTEMD_INVOCATION_ID=$new; ss -xap"
kubectl get csinode kite -o json | jq -e 'any(.spec.drivers[];.name=="block.roost.eyrie" and .nodeID=="kite" and .allocatable.count==3)'
# Require fresh Registered line listing exactly the three pinned volumes,
# live registration, no outstanding grant or consumer and unchanged histories.
release_gate
one kite "$(remote commit "$(jq -c . "$P")" "$(jq -c . "$D/kite.before")" "$fresh" "$new")"
release_gate
for h in kite eagle; do snap "$h" restored; w restored "$P" "$D/$h.before" "$D/$h.restored" "$fresh"; done
test "$(jq -er .invocation "$D/kite.restored")" = "$new"
```

Verify the explicit publisher start registered all three identities, new invocation, same fresh boot, idle, no attempted publication and unchanged history. The original `consume()` opens each retained `used-UID` exclusively before login; even a rejected replay can fail the series, so never probe live. No automatic uncordon, rehydration, scale-up or schedule resumption. Parent separately authorizes TEST first (`kubectl -n test annotate cluster.postgresql.cnpg.io joyride-test-cnpg --overwrite cnpg.io/hibernation=off`), validates new Pod/VA, database durability, application and worker before any production release. Restore only individually cleared desired state; review missed CronJob runs before unsuspending. Keep production untouched and hibernated with no VA through TEST verification. Its later journal window requires the controller procedure’s production-specific GUID lock and fresh independent exclusion; no global attacher lock with TEST active. MariaDB and Vaultwarden need independent release.