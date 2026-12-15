#!/bin/bash
set -euo pipefail
[[ $(uname -m) == riscv64 ]]
export CGO_ENABLED=0 GOTOOLCHAIN=${GOTOOLCHAIN-local} GORISCV64=rva20u64
go() { /opt/eyrie-s3/nest-go "$@"; }
export GOENV=off GOWORK=off
go version
jobs=$(nproc)
export GOMAXPROCS=$jobs
printf 'Go build CPUs=%s GOMAXPROCS=%s package jobs=%s\n' "$jobs" "$GOMAXPROCS" "$jobs"
dest=$(cd "$(dirname "$0")" && pwd)/bin
[[ $(stat -f -c %T "${TMPDIR:?}") == tmpfs ]]
work=$(mktemp -d)
trap 'chmod -R u+w "$work"; rm -rf -- "$work"' EXIT
cd "$work"
export GOCACHE=$work/cache GOPATH=$work/go
mkdir -p "$dest"

checkout() {
  local repo=$1 tag=$2 sha=$3
  git clone --depth=1 --branch "$tag" "$repo" "$tag"
  [[ $(git -C "$tag" rev-parse HEAD) == "$sha" ]]
  [[ -z $(git -C "$tag" status --porcelain) ]]
}

build() {
  local name=$1 package=$2 sha=$3
  shift 3
  go build -p "$jobs" -mod=readonly -trimpath -ldflags='-s -w' "$@" -o "$dest/$name" "$package"
  go mod verify
  git diff --exit-code -- go.mod go.sum
  go version -m "$dest/$name" | tee "$work/$name.meta"
  grep -F "vcs.revision=$sha" "$work/$name.meta"
  grep -F 'vcs.modified=false' "$work/$name.meta"
  sha256sum "$dest/$name"
}

sha=a98c9e27185cf1003eca095761a39973c60734db
checkout https://github.com/seaweedfs/seaweedfs.git 4.55 "$sha"
(
  cd 4.55
  # Legacy Bolt lacks riscv64 constants. Keep the adaptation outside the
  # verified module cache, and remove it when the dependency is replaced.
  go mod download github.com/boltdb/bolt@v1.3.1
  mkdir /scratch/bolt
  cp -R "$GOPATH/pkg/mod/github.com/boltdb/bolt@v1.3.1/." /scratch/bolt/
  chmod u+w /scratch/bolt
  printf '%s\n' 'module github.com/boltdb/bolt' > /scratch/bolt/go.mod
  cat > /scratch/bolt/bolt_riscv64.go <<'GO'
package bolt
const maxMapSize = 0xFFFFFFFFFFFF
const maxAllocSize = 0x7FFFFFFF
var brokenUnaligned = true
GO
  cp go.mod "$work/weed.mod"
  cp go.sum "$work/weed.sum"
  go mod edit -modfile="$work/weed.mod" -replace=github.com/boltdb/bolt@v1.3.1=/scratch/bolt
  build weed ./weed "$sha" -modfile="$work/weed.mod"
  "$dest/weed" version
)

sha=0ed46dfcf2dd04c954a073d37aad4ccb2d3680c1
checkout https://github.com/seaweedfs/seaweedfs-cosi-driver.git v0.5.0 "$sha"
cd v0.5.0
build driver ./cmd/seaweedfs-cosi-driver "$sha"
