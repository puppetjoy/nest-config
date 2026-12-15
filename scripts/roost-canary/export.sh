#!/bin/bash
# Run in the newly staged root-only Bolt session directory, never from a checkout.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME
[[ $EUID == 0 && $(hostname -s) == kestrel && $(pwd -P) =~ ^/var/tmp/roost-[a-f0-9]{32}$ ]]
[[ $(stat -c %u:%a .) == 0:700 && ! -e relay.started && ! -e stop ]]
if [[ $1 == inside ]]; then
  shift
  [[ $$ == 1 && $(readlink /proc/self/ns/net) != $(readlink /proc/self/fd/8) ]]
  [[ -z $(ip -o link show up) && -z $(ip route) && $(findmnt -no PROPAGATION -M /) == private ]]
  ip link set lo up
  mount -t tmpfs -o size=8M,mode=700 tmpfs /run
  exec python3 -Bu exporter.py "$@"
fi
[[ $1 == init || $1 == resume ]]
mode=$1; kind=$2; uid=$3; guid=$4; shift 4
[[ $# == 1 || $# == 2 ]]
exec 9>/run/lock/roost-2460.lock
flock -n 9
health() {
  [[ $(zpool get -Ho value guid roost) == 15134428992196793194 && $(zpool status -x) == 'all pools are healthy' ]]
  [[ $(zpool status -P roost | awk '$2=="ONLINE" && $3==0 && $4==0 && $5==0 {print $1}') == $'roost\nmirror-0\n/dev/disk/by-id/wwn-0x5000c500e5d90038-part1\n/dev/disk/by-id/wwn-0x5000c500e5d74fc2-part1' ]]
  [[ $(zfs get -Hp -o value available roost) -gt $((4<<40)) && $(< /sys/module/zfs/parameters/zfs_nocacheflush) == 0 ]]
  for unit in dnsmasq bird tailscaled apache2 container-voice-speech openvpn-server@nest openvpn-server@nest-tcp; do
    systemctl is-active --quiet "$unit"
  done
  python3 -I allocate.py verify "$kind" "$uid" "$guid"
  [[ $(zfs get -Ho value encryptionroot,encryption,keystatus,sync,sharenfs,sharesmb,devices,exec,setuid "roost/eyrie/test/$kind/pvc-$uid") == $'roost/eyrie\naes-256-gcm\navailable\nstandard\noff\noff\noff\noff\noff' ]]
}
health
sockets=$(ss -H -ant sport = :42460)
[[ -z $sockets ]]
if [[ $kind == files ]]; then
  listeners=$(ss -H -lnt sport = :2049)
  [[ -z $listeners ]]
  if [[ -e /proc/fs/nfsd/threads ]]; then [[ $(< /proc/fs/nfsd/threads) == 0 ]]; fi
  if pgrep -x rpc.mountd >/dev/null; then exit 1; fi
fi
openssl verify -CAfile ca.crt kestrel.crt
export VERIFIED_HANDLE="test:$kind:pvc-$uid:$guid"
exec 8</proc/self/ns/net
deadline=$(python3 -I -c 'import time;print(int(time.clock_gettime(time.CLOCK_BOOTTIME))+1500)')
status=0
timeout -k 5 1550 unshare --mount --net --pid --fork --kill-child --mount-proc --propagation private \
  bash export.sh inside "$mode" "$deadline" "$@" || status=$?
health
listeners=$(ss -H -lnt sport = :42460)
[[ -z $listeners ]]
exit "$status"
