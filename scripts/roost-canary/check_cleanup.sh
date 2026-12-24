#!/bin/bash
# Offline only. Never use privileged execution or an existing root.
set -euo pipefail
cd "$(dirname "$0")/../.."
[[ $EUID != 0 ]]
umask 077
lab=$(mktemp -d "$PWD/.cleanup.XXXXXXXX")
trap 'rm -rf -- "$lab"' EXIT
src=$PWD/scripts/roost-canary
installed=bce243d34c2eba1ad7b530fac13c704b27fa6e57
build=${ROOST_BUILD:-$PWD/build}
export GOENV=off GOTOOLCHAIN=local GOPROXY=off GOCACHE=$lab/cache TMPDIR=$lab GOWORK=auto
for pair in extprov:698c579a80595741f6fbbc8b9db0508817017375 registrar:94d9281501c9a74522d85b08b77e0ded1711889b; do
  repo=$build/${pair%:*}
  [[ $(git -C "$repo" rev-parse HEAD) == "${pair#*:}" ]]
  clean=$(git --no-optional-locks -C "$repo" status --porcelain --ignored --untracked-files=all)
  [[ -z $clean ]]
done
cp "${KUBE_TAR:-/nest/portage/distfiles/kubernetes-1.34.3.tar.gz}" "$lab/k.tgz"
(cd "$lab" && sha256sum -c <<< 'd95f59700bf9d059b261ee2e0a34187301c734d596307e8dfe66c4c68c1a565d  k.tgz' && tar xzf k.tgz)
cp "$src/cleanup_probe.go.in" "$lab/kubernetes-1.34.3/pkg/volume/csi/roost_test.go"
(cd "$lab/kubernetes-1.34.3" && go test -p 8 -vet=off -mod=vendor -c -o ../probe ./pkg/volume/csi)
git archive "$installed" files/scripts scripts/roost-canary/ext4.go | tar -xC "$lab"
# Both installed and candidate use this node source.
cmp "$lab/scripts/roost-canary/ext4.go" "$src/ext4.go"
(cd "$build/extprov" && go build -p 8 -buildvcs=false -mod=vendor -o "$lab/node" "$src/ext4.go")
(cd "$build/registrar" && go build -p 8 -buildvcs=false -mod=vendor -o "$lab/registrar" -ldflags='-X main.version=v2.18.1' ./cmd/csi-node-driver-registrar)
python=$(python3 -c 'import os; print(os.readlink("/proc/self/exe"))')
mkdir "$lab/root"
for variant in installed candidate; do
  worker=$lab/files/scripts
  cases=(mixed missing stuck daemon-timeout broker-timeout retry deny)
  if [[ $variant == candidate ]]; then worker=$PWD/files/scripts; cases=(mixed retry deny); fi
  for scenario in "${cases[@]}"; do
    printf '\n%s: %s\n' "$variant" "$scenario"
    unshare --user --map-root-user --mount --propagation private --uts --net --pid --fork --mount-proc \
      bash -euc '
      hostname kite
      cd "$1/root"
      mount -t tmpfs -o size=256M,mode=0700 tmpfs .
      cd "$1/root"
      mkdir usr dev run var proc tmp sys etc
      mkdir -p usr/local/lib usr/lib
      for dir in usr/bin usr/lib64 usr/lib/${4##*/}; do
        mkdir "$dir"
        mount -o bind,ro "/$dir" "$dir"
      done
      mount --bind /proc proc
      touch dev/null run/disposable-roost-root
      mount --bind /dev/null dev/null
      ln -s usr/lib lib; ln -s usr/lib64 lib64; ln -s usr/bin bin
      d=usr/local/lib/eyrie-worker; mkdir "$d"
      cp "$1"/{node,registrar,probe} "$2"/eyrie*.py "$2"/eyrie-publish "$d/"
      cp "$3"/{worker_maintenance,check_worker_maintenance,check_cleanup}.py "$d/"
      exec env -i PATH=/usr/bin:/usr/sbin HOME=/tmp TMPDIR=/tmp chroot . "$4" -IBu /usr/local/lib/eyrie-worker/check_cleanup.py "$5"
      ' lab "$lab" "$worker" "$src" "$python" "$scenario"
  done
done
