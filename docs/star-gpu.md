# Star GPU jobs on Owl

Run as the ordinary worker on Owl, never with sudo. Use only synthetic numeric
fixtures. The supported operation computes `(x-y)^2` in FP64 per pair, useful
for comparing two sampled curves or flattened coordinate arrays. It is not an
arbitrary script runner. The CPU checks every output, never supplies a result
in place of the device. Only Owl and Falcon participate.

```sh
set -e
umask 077
g=/usr/local/bin/star-gpu
id=$(printf '[[3,1],[1.25,2.5]]' | "$g" run)
"$g" status "$id"
"$g" get "$id"                     # squared_residuals [4.0, 1.5625]
"$g" remove "$id"
id=$(printf '[[3,1],[1.25,2.5]]' | "$g" run --backend cuda)
"$g" get "$id"
"$g" remove "$id"
```

`run` prints an ID immediately after reservation, then waits. With a foreground
`run --delay 10` use `star-gpu status ID` and `star-gpu cancel ID` in another
worker terminal once active. Delay is optional, 0–10 seconds inside the limit.
Nonzero exit means no verified result. A stopped service and a failed job both
leave an empty failure marker. A disconnected client can leave an unfinished
record; the unit still expires. A transport error does not prove remote exit.
Check the exact `star-lab-ID.service` on its host before assuming cancellation.

## Verification and limits

From a writable worker directory on Owl, replay both independently. Each uses
a disposable HOME under the current directory, real hardware, and the dedicated
CUDA transport for Falcon (no profile SSH configuration or agent). Only Falcon can refuse a busy device.

```sh
/usr/bin/python3 -I /usr/local/share/star-gpu/replay.py /usr/local/bin/star-gpu hip
/usr/bin/python3 -I /usr/local/share/star-gpu/replay.py /usr/local/bin/star-gpu cuda
```

The replay checks 65,536 pairs against CPU values, retrieves the JSON, forces
a wrong architecture with `--expect-arch`, checks contention and cancellation,
checks unit exit and exercises modes, selective expiry and removal. Also check
`stat -c '%U %a' ~/.local/share/star-pattern-lab` after Puppet convergence.

* Default HIP uses Owl's HIPRTC and Radeon 8060S gfx1151. Explicit CUDA sends
  only validated numeric JSON over batch SSH to `joy@falcon.nest`. The fixed
  program on Falcon uses the NVIDIA driver to JIT PTX on the RTX 4060 sm_89. No
  automatic retry on another device, agent forwarding or host-key enrollment.
* 1–65,536 pairs, JSON up to 1 MiB, finite coordinates within ±1e12. Two
  device buffers total at most 1 MiB. Driver context and JIT overhead are
  additional; cgroups do not enforce a VRAM quota. Minimum free device memory
  2 GiB and available system RAM 10 GiB plus the 512 MiB service budget.
  RAM is rechecked before launch. For automatic selection and safe retry use
  [star-place](star-placement.md) instead of pinning a backend.
  Falcon requires utilization below 70% at admission and again before launch.
  Owl shares its Radeon even at 100% utilization. Submit immediately; do not
  poll or wait for idle. HIP `gpu_busy_pct` is telemetry only (`null` if
  unavailable). These are samples, not reserves.
* One cooperating job per host. User service: 45 s plus 3 s stop grace,
  512 MiB RAM, no swap, 64 tasks, half a CPU, nice 15, I/O weight 10 and the
  device's lowest supported stream priority. No hard GPU scheduling isolation.
* `~/.local/share/star-pattern-lab` and `gpu/` are 0700; job files are 0600.
  These protect against other ordinary UIDs, **not** other profiles sharing
  `joy`, administrators or backups. Keep synthetic comparisons outside `gpu/`
  only when deliberately retaining them; remove those exact files manually
  when the experiment ends. No recursive cleanup of unrelated files. GPU
  records are capped at 64; `star-gpu prune` and each submission remove only
  matching regular job records older than seven days. No timer while idle.

## Transport and rollback

`nest::star_lab::gpu` manages the program on both hosts. Owl uses a dedicated
0400 key from encrypted Hiera, no profile or agent identities, and strict
verification against `/etc/ssh/ssh_known_hosts`. Falcon's dedicated
`authorized_keys2` entry accepts only Owl's IPv4 source, disables forwarding,
PTY and user rc, and forces the installed dispatcher. It accepts only run with
bounded delay and expected architecture, status, cancel and is-active checks
for `cuda-` plus 32 lowercase hex digits. Input is checked again under the
service limits and lock. No SSH command, Python source, paths or service
properties are supplied by the caller. This is a job capability shared by
the Owl UID, not authentication of a particular agent. Do not copy the key.

Apply `star_gpu_transport` on Falcon before Owl. Check that `authorized_keys2`
is unused before first installation. No daemon restart is needed. For rollback,
drain jobs, remove the dedicated authorization first via Puppet, then ensure
`/etc/star-gpu/key` and Falcon's two program files are absent. Revert the
class and host changes through normal review and reapply Owl's previous files.
Leave CUDA disabled for Star until a bounded transport is available; do not
substitute a login key. Preserve results and unrelated SSH files.
