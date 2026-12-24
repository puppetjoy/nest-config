# Headless Blender on Owl

Use as the unprivileged worker on Owl, with trusted scripts and synthetic data only.
`star-blender check` imports a triangle OBJ, checks topology and area, then
renders and decodes a 64×64 PNG in disposable memory. Expect Blender 4.5 LTS,
3 vertices, 1 face, area 2 and roughly 512 bright pixels. CPU Cycles only;
use Standard (no AgX), disable denoising, and do not assume GPU or video support.

To keep outputs, use a fresh job directory:

```sh
umask 077
root="$HOME/.local/share/star-pattern-lab/blender"
mkdir -p "$root"
job=$(mktemp -d "$root/job.XXXXXXXX")
cp /usr/local/lib/star-blender/check.py "$job/main.py"
star-blender run "$job"
file "$job/fixture.png"
```

Replace `main.py` with your own Blender Python script; write relative to `/job`
(the working directory). Extra arguments follow `--` in `sys.argv`. Only the
job directory is mounted writable from the host. Remove your own job directory
after retrieval; no automatic expiry or disk quota. Mode 0700 protects against
other Unix users, not profiles sharing a UID. One worker at a time, offline,
2 CPUs, nice 15, 3 GiB, 128 tasks, 300 seconds plus kill grace (330 s outer cap).
Inspect `podman stats --no-stream star-blender-worker`; cancel only your own
confirmed job with `podman stop -t 5 star-blender-worker`.

## Operator

Puppet installs the recipe and launcher only. Use rootless Podman as the worker
user with the local Nest Stage1 server image and current Nest Portage trees.
For initial provisioning or an LTS patch refresh, build and check separately:

```sh
export BLENDER_IMAGE=localhost/star-blender:candidate
star-blender build && star-blender check
```

Source build: 12 GiB available at admission, 5 GiB cap, 3 CPUs, one emerge
job, nice 15, idle I/O, 11 hours (12 hours outer cap). No distcc, binpkg or
host package install. Retry the same command to reuse a failed build container
with the same recipe. Inspect its logs first; discard only that stopped builder
if stale after a repository or base change. Never distribute the build image.

After success and authorized activation, preserve any existing `:4.5` image
under `:previous` before tagging the verified image ID `localhost/star-blender:4.5`.
Unset `BLENDER_IMAGE` and repeat `star-blender check` from the worker. To roll
back, retag the previous ID and check again. To retire, remove the link and
recipe files through Puppet before dropping inclusion, then untag unused lab
images. Leave job data alone.
