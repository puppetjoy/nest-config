# Pattern Kit synthetic lab placement

Use one owner, one stable logical job key and one foreground launcher per job.
No personal media, worktree transfers, login key, extra host or live app access.
For every compatible job prefer Falcon, including the largest comparisons:

```sh
job=$(printf '[[7,2],[0.5,2],[1,8]]' | star-place example-revision-a pairs) && star-gpu get "$job"
```

Only the fixed numeric squared-residual kernel is portable in the current
[lab](star-gpu.md). A Python module is **not** a CUDA job. Never submit source,
paths or other data through this channel. CUDA admission checks the workstation
at execution (RTX 4060 sm_89, utilization below 70%, 2 GiB free VRAM, RAM,
service controls and exclusive lab slot). Owl RAM is not a CUDA prerequisite.
A confirmed capacity refusal tries Owl immediately, sharing HIP even at 100%.
The original explicit `star-gpu run` backend stays pinned. Keep the 512 MiB
service maximum above the existing 10 GiB system reserve on both devices.

## Single-core CPU modules

The retained pivot instructions required more than 15 GiB free: 15361 MiB
when rounded down. The handoff and outer run.sh repeated this as a local
check even for small tests. It was not a measured allocation or a Native
constant. The inner limit839.sh checks above 11 GiB at entry, then kills
below 12 GiB or above 980 MiB direct child RSS every 50 ms. Use the stricter
12 GiB **host** reserve throughout to protect other workers and Owl's shared
memory, separate from the cost of one process tree. Keep the existing CPU 2
pin, single-thread settings, 57 s timeout, one second grace and RSS guard.

| Class | Sample | Tree cap | Launch MemAvailable |
| --- | --- | ---: | ---: |
| Focused pytest | 87.41 MiB cgroup peak; retained suite 235.61 MiB child RSS | 512 MiB | 12800 MiB |
| Single diagnostic | 96.29 MiB synthetic sparse solve; retained clearance up to 221.86 MiB child RSS | 980 MiB | 13268 MiB |

These are bounded profiles, not predictions for unrelated jobs. Tests allow
more than twice the larger observation. Diagnostics keep the full historic
child ceiling for variation, now also enforced across the tree without swap.
Cgroup charge includes newly charged cache but can exclude shared pages;
it is not summed RSS. The isolated test snapshot had one failed assertion,
so the peak is not a full successful suite qualification. Host availability
fell 829 MiB during that test and 118 MiB during the 100000-row sparse check;
those include unrelated processes, not attributable allocations. Record the
reported peak and low water on each new class. Do not extrapolate to batches,
four-thread jobs or unqualified workloads. Keep their existing protections.

The execution owner should replace the outer check in their retained run.sh
with the following delegation, preserving the original absolute guard path.
Use only after the task's launch instructions have adopted these budgets.

```sh
set -eu
export STAR_LIMIT=/absolute/path/to/.venv/check/limit839.sh
exec bash /usr/local/share/star-gpu/pattern-run.sh "$@"
```

Set `STAR_JOB_KEY` to a unique task, input revision and operation identifier
before invocation. Keep the same key on recovery. Freeze inputs while waiting.
Run one guarded module at a time. Preserve outputs separately: CPU replay
returns the original exit status without repeating stdout or side effects.

## Recovery

Native `kanban_recovery/memory.py` compares the caller's `minimum_mib` with
local MemAvailable, backs off to 900 s and rechecks at claim. That is useful
only for genuinely local not-started work. For placement, run `star-place`
in a tracked background terminal and schedule Native process_wait on its
operation and session IDs. Do not stack a local memory wait on top. The
launcher rechecks eligible destinations after 60 seconds if both refuse.
Only typed pre-launch refusals are retryable. Never infer refusal from an
SSH error, timeout, missing output, nonzero job exit or a disconnected worker.

The private `~/.local/share/star-pattern-lab/placement/KEY` journal is locked
across probes and execution. Reusing a completed key returns the same GPU ID
or CPU status; mismatched requests fail. Keys must distinguish changed source
and environment as well as inputs. Reconcile a reserved attempt against its
unit and retained results before taking any further action. Keep journals for
the full replay window, even after the seven-day GPU record expiry. Remove
only named terminal records once the owner has retired the job. Never remove
a live lock. Deploy `star_gpu_transport` on Falcon before Owl; drain active
jobs before rollback. No change to the forced-command grammar is needed.
