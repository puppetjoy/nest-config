#!/bin/bash
# Build only. No kubelet access, cluster credentials or registration.
set -euo pipefail
cd "$(dirname "$0")/../.."
image=registry.gitlab.joyfullee.me/nest/stage1/server@sha256:35634ccc5fa71bda58e4f84888d0b048fcef47b437ca72b6d5a6e2e2b2ea6287
check() {
  [[ $(git -C "$1" rev-parse HEAD) == "$2" ]]
  [[ -z $(git -C "$1" status --porcelain --ignored --untracked-files=all) ]]
}
check build/extprov 698c579a80595741f6fbbc8b9db0508817017375
check build/registrar 94d9281501c9a74522d85b08b77e0ded1711889b
mkdir -p build/roost-bin
podman run --rm --network=none --read-only --cap-drop=all --security-opt=no-new-privileges \
  -e GOENV=off -e GOTOOLCHAIN=local -e GOPROXY=off -e CGO_ENABLED=0 -e GOCACHE=/out/cache \
  -v "$PWD/files/build/nest-go:/nest-go:ro" -v "$PWD/scripts/roost-canary:/src:ro" \
  -v "$PWD/build/extprov:/provisioner:ro" -v "$PWD/build/registrar:/registrar:ro" \
  -v "$PWD/build/roost-bin:/out:rw" "$image" /bin/bash -euc '
    export GOMAXPROCS=$(nproc)
    printf "Go package and runtime parallelism: %s\n" "$GOMAXPROCS"
    /nest-go version
    build() {
      GOARCH=$1 /nest-go build -p "$GOMAXPROCS" -buildvcs=false -mod=vendor -trimpath -o "/out/$2" "${@:3}"
      /nest-go version -m "/out/$2"
      sha256sum "/out/$2"
    }
    cd /provisioner
    build amd64 controller /src/controller.go
    build amd64 claim /src/claim.go
    build amd64 client /src/client.go
    build amd64 node-amd64 /src/node.go
    build arm64 node-arm64 /src/node.go
    build arm64 lio-arm64 -ldflags="-s -w" /src/lio.go
    cd /registrar
    build amd64 getinfo /src/getinfo.go
    for arch in amd64 arm64; do
      (cd /provisioner && build "$arch" "ext4-$arch" -ldflags="-s -w" /src/ext4.go)
      build "$arch" "registrar-$arch" -ldflags="-X main.version=v2.18.1" ./cmd/csi-node-driver-registrar
    done'
