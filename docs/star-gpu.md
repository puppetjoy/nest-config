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
a disposable HOME under the current directory, real hardware, and the normal
SSH account and known hosts. Repeat later if admission refuses a busy device.

```sh
/usr/bin/python3 -I /usr/local/share/star-gpu/replay.py /usr/local/bin/star-gpu hip
/usr/bin/python3 -I /usr/local/share/star-gpu/replay.py /usr/local/bin/star-gpu cuda
```

The replay checks 65,536 pairs against CPU values, retrieves the JSON, forces
a wrong architecture with `--expect-arch`, checks contention and cancellation,
checks unit exit and exercises modes, selective expiry and removal. Also check
`stat -c '%U %a' ~/.local/share/star-pattern-lab` after Puppet convergence.

* Default HIP uses Owl's HIPRTC and Radeon 8060S gfx1151. Explicit CUDA sends
  fixed source and numeric data over batch SSH to `joy@falcon.nest` for the
  NVIDIA driver to JIT PTX on the RTX 4060 sm_89. No persistent Falcon install,
  automatic retry on another device, agent forwarding or host-key enrollment.
* 1–65,536 pairs, JSON up to 1 MiB, finite coordinates within ±1e12. Two
  device buffers total at most 1 MiB. Driver context and JIT overhead are
  additional; cgroups do not enforce a VRAM quota. Minimum free device memory
  2 GiB, available system RAM 10 GiB and GPU utilization below 70% at admission
  (RAM and busy checked again before dispatch). These are samples, not reserves.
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

Integrate `nest::star_lab::gpu` on Owl only. To retire it, let jobs finish or
cancel by ID. Use Puppet to ensure the launcher link and three installed files
under `/usr/local/share/star-gpu` are absent before dropping inclusion. Preserve
private data. There is no persistent worker service or driver change to undo.
