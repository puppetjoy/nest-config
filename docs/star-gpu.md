# Star GPU jobs on Owl

Run as the ordinary worker on Owl, never with sudo. Use only synthetic numeric
fixtures. The default operation computes `(x-y)^2` in FP64 per pair, useful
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
PTY and user rc, and forces the installed dispatcher. It accepts only run or fixed-revision solve with
bounded delay and expected architecture, status, cancel and is-active checks
for `cuda-` plus 32 lowercase hex digits. Input is checked again under the
service limits and lock. No SSH command, Python source, paths or service
properties are supplied by the caller. This is a job capability shared by
the Owl UID, not authentication of a particular agent. Do not copy the key.

Apply `star_gpu_transport` on Falcon before Owl. Check that `authorized_keys2`
is unused before first installation. No daemon restart is needed. For rollback,
drain jobs, remove the dedicated authorization first via Puppet, then ensure
`/etc/star-gpu/key` and Falcon's managed GPU files are absent. Revert the
class and host changes through normal review and reapply Owl's previous files.
Leave CUDA disabled for Star until a bounded transport is available; do not
substitute a login key. Preserve results and unrelated SSH files.

## Reviewed synthetic sheet operations

From a writable directory on Owl:

```sh
set -e
d=/usr/local/share/star-gpu
for b in hip cuda; do
  id=$(star-gpu run --backend "$b" --solver sheet2 < "$d/patch.json")
  star-gpu get "$id"
  star-gpu remove "$id"
  /usr/bin/python3 -I "$d/sheet-replay.py" "$b" --copies 128
done
star-science check
```

`patch.json` combines Pattern Kit `tests/test_signed_shell.py::patch` and
`tests/test_rise_balance.py::test_cross_owner_fold_signed_work` in SI units,
with probes for interior, edge, vertex and zero separation. Replay varies
x stretch (including compression below the constitutive continuation), checks
both revisions, failed identity, invalid data, contention, cancellation and
cleanup. For smaller checkpoints use `--copies 1`. Share with builds; never
wait for or change them. Keep each completed batch receipt, reduce copies
under pressure and continue independent work if the admission floor refuses.

Use only synthetic geometry, never scans or personal data. The marker is a
caller assertion, not a provenance detector. UTF-8 JSON up to 1 MiB, exactly:

* `synthetic`: true. `vertices`: 3–8192 XYZ triples in metres.
* `elements`: 1–4096 rows `[indices, rest, point, overlap]`. Three zero-based
  vertex indices, four rest chart edge components `[Bx-Ax, By-Ay, Cx-Ax, Cy-Ay]`,
  one XYZ probe per face and an overlap fraction in [0,1]. Coordinates and
  rest components within ±10 m; `solver.py` rejects degenerate and poorly
  conditioned input. Split larger batches at disconnected components or sum
  boundary forces by global vertex ID. No caller modules, paths or JIT text.
* `values`: flat FP64 probe-minus-closest XYZ per face (m), then **only for
  sheet2** squared distances per face (m²), then assembled XYZ membrane force
  per vertex (N). Atomic scatter can change summation order. Independent
  edge/plane and matrix CPU checks require absolute 1e-9 or relative 1e-8.
  Fixed 0.4 mm latex, shear modulus `3e6/(6-6**-2)` Pa, determinant floor
  0.49 as in `Sheet.membrane_loads`. This is not bending, signed pressure,
  broad phase, continuous collision, barrier Hessians or equilibrium solving.

These are narrow alternatives, not installations of Warp or IPC Toolkit.
They provide compiled device operations and discrete closest points without
an arbitrary kernel API, autodiff or an IPC integrator. Owl's isolated
`star-science check` demonstrates pinned FFmpeg lossless frames, threshold
masks and centroid tracking, not OpenCV optical flow or calibration.

Report `gpu_ms` from stream events after synchronization. `setup_s` includes
admission, context, compilation and allocation; `h2d_s` and `d2h_s` time
blocking copies. `through_get_s` is replay UX latency. Use user + system CPU
seconds for comparisons and budgets: `oracle_cpu_s` is included within
`client_tree_cpu_s` (entry to verification including reaped children); add
`worker_tree_cpu_s` from the separate service cgroup through device cleanup.
These samples exclude final JSON publication and teardown. Charge the full
outer process tree separately for replay overhead, not twice for the client.
Wall limits are safety watchdogs, not computational cutoffs.

For a new revision, add a named entry to `sheet.cu`, CPU contract and replay,
update both fixed allowlists (including Falcon `solve`), and regenerate PTX
on Owl from `files/star_lab/gpu` using Nest Clang 23.1.2:

```sh
clang++ --no-default-config --cuda-device-only --cuda-gpu-arch=sm_89 -nocudainc -nocudalib -O2 -S sheet.cu -o sheet.ptx
```

Review source and generated PTX together through Nest config MR and CI.
Apply the GPU tag on Falcon then Owl and `nest::star_lab::science` on Owl;
replay both installed backends before advertising the revision. A solver ID
is never a Git ref, filename or download instruction.
