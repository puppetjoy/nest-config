# Star’s private experiment workspace on Owl

Run as the ordinary Owl worker, without sudo. Use synthetic data and trusted
code only. No personal media. The lab is separate from the application and
Hermes environments. It is not a sandbox: code runs with your Unix access.

```sh
set -eu
umask 077
root="$HOME/.local/share/star-pattern-lab"
test ! -L "$root" && test "$(stat -c '%u:%a' "$root")" = "$(id -u):700" || exit 1
job=$(mktemp -d "$root/science.XXXXXXXX")
star-science check > "$job/check.txt"
star-science video -f lavfi -i 'testsrc=size=64x64:rate=4' -frames:v 4 -c:v ffv1 "$job/test.mkv"
```

Expect two triangles with +Z normals and area 12, then four byte-exact
16×16 gray frames. For geometry use `star-science mesh /absolute/trial.cpp`
with optional arguments after the source. It compiles C++20 with Eigen and
runs the result. Pass absolute data paths or pipes: the temporary working
directory and HOME disappear on normal exit. Video passes arguments to
FFmpeg with no overwrite. Use local CPU operations only, one trial at a time.
Each subprocess gets 90 seconds plus 3 seconds kill grace, nice 10 and a
2 GiB soft address-space limit per process, not a job-wide memory quota.

The launcher checks Nest Python 3.14.7, GCC 16.2.1_p20260926, Eigen 3.4.1-r1
and FFmpeg 8.1.2 as applicable. On mismatch requalify the profile in source;
do not install replacement packages into a worker. No Warp, IPC Toolkit or
OpenCV bindings are provided.

For Pattern Kit module budgets, the retained single-core wrapper and automatic
placement of compatible work, see [lab placement](star-placement.md). The
Falcon transport does not accept arbitrary Python, mesh sources or video.

## Retention and cleanup

The persistent directory is mode 0700. Other ordinary users are excluded,
not administrators, backups or profiles sharing the same UID. Record the
job path with the experiment. Keep only needed comparisons until the trial
ends; review weekly. No automatic expiry or quota for science or Blender.
After reviewing the example above, in the same shell use:

```sh
rm -- "$job/check.txt" "$job/test.mkv"
rmdir -- "$job"
```

Remove only your named outputs, never sweep the root. For [GPU jobs](star-gpu.md)
use `star-gpu remove ID` after retrieval; submission or `star-gpu prune` expires
matching records older than seven days. For [Blender](star-blender.md), wait
for the worker to exit before removing your own script and results.

To retire science, manage `/usr/local/bin/star-science` as absent through
Puppet on Owl before dropping the class. Preserve the workspace and data.
