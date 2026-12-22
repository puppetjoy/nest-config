#!/bin/bash
set -eu
cd "$(dirname "$0")"
test -s vk.sha256
exec nice -n 15 podman run --rm --pull=never --network=none --read-only --read-only-tmpfs=false --tmpfs /tmp:size=512m --cap-drop=all --cpus=3 --memory=6g --memory-swap=6g --pids-limit=256 --timeout=14400 -v /usr:/usr:ro -v "$PWD:/work:rw" -w /work -e LD_LIBRARY_PATH=/usr/lib/gcc/x86_64-pc-linux-gnu/16 -e JOBS=3 --entrypoint /bin/bash 04d210e185c82c7e74a8e60e40dfd82574ed4401dd7595723640bd6f1000fc3d "$@"