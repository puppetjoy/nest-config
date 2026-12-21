#!/bin/bash
# Run with bash. Only touch links and networkd state in new namespaces.
set -eu
exec unshare -Urnm --fork bash -eu <<'ISOLATED'
mount -t tmpfs tmpfs /run
mkdir -p /run/systemd/netif/links
ip link add name end0 type veth peer name switch0
ip link set end0 up
index=$(ip -o link show end0 | cut -d: -f1)
file=/run/systemd/netif/links/$index
# Publish networkd's link-state inputs atomically; no host DHCP server.
state() {
  printf 'ADMIN_STATE=configured\nOPER_STATE=%s\nIPV4_ADDRESS_STATE=%s\nREQUIRED_FOR_ONLINE=yes\n' "$1" "$2" > "$file.new"
  mv "$file.new" "$file"
}
lease() {
  ip addr add 192.0.2.5/24 dev end0
  state routable routable
}
probe() {
  /usr/lib/systemd/systemd-networkd-wait-online --interface=end0:routable --ipv4 --timeout="$1"
}
pending() {
  sleep 0.4
  kill -0 "$pid"
}
state no-carrier off
probe 4 & pid=$!
pending
ip link set switch0 up
lease
wait "$pid"
echo 'delayed carrier passed'
probe 1
echo 'normal passed'
ip addr del 192.0.2.5/24 dev end0
ip -6 addr add 2001:db8::5/64 dev end0 nodad
state routable off
probe 4 & pid=$!
pending
lease
wait "$pid"
echo 'delayed DHCP state with IPv6 passed'
ip addr del 192.0.2.5/24 dev end0
ip link set switch0 down
state no-carrier off
if probe 1; then exit 1; else [[ $? == 1 ]]; fi
ip link set switch0 up
lease
probe 1
echo 'visible timeout and subsequent recovery passed'
ISOLATED
