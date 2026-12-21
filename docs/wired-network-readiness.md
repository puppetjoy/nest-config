# Wired network readiness

`nest::wired_uplinks` opts a networkd host into a ten-minute startup budget.
List the interfaces that receive LAN addresses, not switch ports or the link
that happened to win the default route on the last boot. All listed links
must have routable IPv4. This is local address readiness, not a DNS, gateway
or GitLab probe. There is no sleep once the checks succeed.

| Scope | Policy and reason |
| --- | --- |
| Builder1, Builder2, Builder3 | Builders cluster selects `br0` from the builder bridge design. Physical Ethernet ports are enslaved; DHCP runs on the bridge. |
| Runner1 | Host data selects `end0`. Replace the Wi-Fi platform's `--any` check, retaining its `/lib` path. A different interface cannot satisfy this wired runner. |
| Eagle, Kite | Reuse the managed external interface list (`end0`). Both are wired Kubernetes workers with Wi-Fi disabled. |
| Falcon | Storage provider with a static Nest bridge and DHCP on a separate upstream bond. Keep the normal multi-link check and optional bridge ports. |
| Kestrel | Nest DHCP and DNS provider with a static LAN bridge and separate DHCP uplink. Its earlier timeout is not evidence of delayed Nest client DHCP. Do not make bootstrap depend on its clients. |
| Owl | Static bridge and default route. No client lease dependency. |
| Gateway | External uplink, not a Nest LAN DHCP client. |
| Osprey | Mobile NetworkManager policy; do not gate offline use on wired connectivity. |

The explicit networkd interface check alone ignores unlisted links. On
hosts previously using the distribution default, follow it with the ordinary
networkd check under one `TimeoutStartSec=600` deadline. Both commands must
succeed. Other Wi-Fi hosts retain `--any`. Manage only Nest's drop-ins;
leave unrelated overrides alone. A daemon reload updates the next start
without restarting networkd or rerunning the boot unit.

## Timeout and recovery

Failure stays visible in `systemd-networkd-wait-online.service`. The target
wants the wait service; a timeout does not stop networkd acquiring a lease.
Use `journalctl -o short-monotonic` within each boot. On October 26 the
builders acquired leases around 394, 409 and 202 seconds and Runner1 around
212 seconds. All four had already timed out and started their Podman runner;
all subsequently mounted `/nest`. Runner journals also show failed polls
followed by jobs. Runners poll independently of the boot unit. `/nest` and
`/falcon` use systemd automounts: access triggers a mount, not a one-time
boot attempt. A caller may still see an error during an outage; retry access
after restoration. No blanket restart or failure suppression is warranted.

Run `bash scripts/test-wired-online.sh` on a Linux host with unprivileged
user namespaces, veth and systemd. It runs the installed wait binary against
private links and simulated networkd state, including a delayed IPv4 lease
with IPv6 already present. The timeout is shortened for the outage case;
the subsequent probe checks recovery, not an automatic unit restart.

Roll out only the `wired_online` Puppet tag, first to one builder. Compare
`systemctl show systemd-networkd-wait-online -p ExecStart -p TimeoutStartUSec`
with the intended configuration and run the read-only probes directly.
Check runner polling or node readiness, NFS access and failed units before
expanding. Do not cycle links or restart active workloads to test startup.
