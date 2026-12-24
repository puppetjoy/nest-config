# Falcon hardware watch

The BeagleBone at falcon-console.nest receives authenticated UDP heartbeats
on 9514 every five seconds. Counters are [corrected, nonfatal, fatal].
Each port maps to a package and downstream BDF/vendor/device pairs. The
Samsung controller (144d:a80c) and RTX 4060 (10de:2882) share socket 0;
the 10 GbE interfaces (8086:1528) are on socket 1. This is not a diagnosis.
NVMe tuples are mean completed read/write ms, outstanding I/O and completions;
a missing mean does not prove low latency. Auxiliary samples carry epoch
seconds. Empty ECC or PSI is unavailable, not zero. Builder counts include
distcc processes. BMC voltages are coarse estimates, not calibrated readings.

## Readback

* Check http://eagle.nest:9516/ (503 on degraded status), or directly
  http://falcon-console.nest:9516/metrics. Grafana: Falcon hardware watch.
  Check sample freshness and `up` before interpreting a flat line. Eagle
  distinguishes observer loss but cannot send on behalf of a dead board.
* On the board as root, inspect `systemctl status falcon-{watch,bmc,sol}`
  and `ls -lt /var/lib/falcon-watch/`. Read private JSONL locally with `jq -c .`.
  Each row is [epoch seconds, source, structured data]. The recorder saves
  up to 150 prior rows, syncs transitions immediately and batches the next
  two minutes (15 seconds or 64 rows). It keeps 20 files, rolling around
  4 MiB each. No raw console text, commands or environment are saved.
* On the board run `sudo /usr/local/sbin/falcon-sol` for interactive access;
  exit with the ipmitool escape `~.` at the beginning of a line. This stops
  only the local reader, not the BMC payload of another session. If the
  wrapper is killed, start `falcon-sol.service` after checking ownership.
  Uncoordinated remote clients cannot ask an occupied SOL channel to yield.
* BMC reads use USER-level LANplus sessions with the host-encrypted
  falcon-ipmi credential. The direct Bot API sender uses falcon-telegram
  (token and destination on separate lines), provisioned in the board's
  encrypted systemd store, never in Git. Reprovision on replacement or
  rotation. Host encryption does not protect against physical disk theft.
* Full SEL means new events can be missed. Root-only raw copies live under
  `/var/lib/falcon-sel-archive/`. Never clear without separate authorization.

## SEL and tachometers

The board polls `sdr type Fan` and follows Get SEL Entry links every 30 s,
up to 16 new entries per pass (12 s work budget plus in-flight queries).
`falcon_bmc_backlog` should drain to zero. A changed erase time, missing
anchor or count regression raises a continuity warning and replays surviving
records, including when full. IDs need not be consecutive. The private
`/var/lib/falcon-watch/hardware.json` holds the last 128 decoded records
(receipt epoch, raw hex, quiet flag, detail), 4096 recent identities, cursor,
fan state and up to 256 queued hardware messages plus an overflow warning.
Delivery retries until acknowledged; a crash after remote delivery but before
local checkpoint can repeat a message. Check `falcon_hardware_pending`,
`falcon_quiet_fan_events`, `falcon_stopped_fans` and `falcon_sel_fresh`.

A0–A7 normally spin. Their known 700 RPM lower critical/non-critical
threshold crossings are evidence only. A8 starts unarmed until observed
spinning. Zero while powered on alerts independently of SEL; only a positive
tach reading with power on reports spin resumed. Missing readings mean
coverage loss, not a stop. SEL deassertion describes the recorded event,
not current health. BMC/recorder updates do not restart the SOL reader.

## Coverage and checks

One corrected event is advisory; bursts or nonfatal errors warn. Fatal
errors are critical even on a live host. After 120 quiet seconds duplicate suppression
expires silently. Only an observed transition can report recovery. Heartbeat warnings after 17 seconds escalate after
40 seconds. Check chassis, gateway, host reachability, serial activity and
boot identity together. Neither failed ping nor serial silence proves a hang.

`python3 -B files/falcon-watch/replay.py` is offline. To verify delivery use
one warning-priority `falcon-watch-probe` kernel marker and check the
source-specific probe timestamps. The warning console floor is 5; higher
verbosity is preserved. UDP 9515 is a normalized journal fallback, not
kernel netconsole. UDP 6666 requires a running dynamic-netconsole kernel,
configfs, bridge `br0` and the board MAC. Netpoll rejects the enslaved
physical port `ens7f0` as a target device. Netconsole is
plaintext on the trusted segment and can include unrelated kernel warnings;
the receiver discards everything but categories and PCI addresses. Neither
UDP console path authenticates origin beyond source filtering. Confirm with
signed counters or SOL. Do not enable debug logging or forward login text.
