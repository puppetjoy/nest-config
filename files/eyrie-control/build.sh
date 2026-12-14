#!/bin/bash
set -euo pipefail
[[ $(uname -m) == riscv64 ]]
export CGO_ENABLED=0 GOTOOLCHAIN=${GOTOOLCHAIN-local} GORISCV64=rva20u64
go() { /opt/eyrie-control/nest-go "$@"; }
go version
jobs=$(nproc)
export GOMAXPROCS=$jobs
printf 'Go build CPUs=%s GOMAXPROCS=%s package jobs=%s\n' "$jobs" "$GOMAXPROCS" "$jobs"
dest=$(cd "$(dirname "$0")" && pwd)/bin
[[ $(stat -f -c %T "${TMPDIR:?}") == tmpfs ]]
work=$(mktemp -d)
trap 'chmod -R u+w "$work"; rm -rf -- "$work"' EXIT
cd "$work"
export GOCACHE=${GOCACHE:-$work/cache} GOPATH=${GOPATH:-$work/go}
mkdir -p "$dest"

checkout() {
  local repo=$1 tag=$2 sha=$3
  git clone --depth=1 --branch "$tag" "$repo" "$tag"
  [[ $(git -C "$tag" rev-parse HEAD) == "$sha" ]]
  [[ -z $(git -C "$tag" status --porcelain) ]]
}

tag=v3.6.6
sha=d2809cf0019f84c221e026bb2ac6486d011b1d91
checkout https://github.com/etcd-io/etcd.git "$tag" "$sha"
for module in server etcdctl etcdutl; do
  name=$module
  if [[ $module == server ]]; then name=etcd; fi
  output=$dest/$name
  echo "Building $output"
  (cd "$tag/$module" && go build -p "$jobs" -mod=readonly -trimpath -installsuffix=cgo \
    -ldflags "-X=go.etcd.io/etcd/api/v3/version.GitSHA=$sha" -o "$output" .)
  go version -m "$output"
  sha256sum "$output"
done
ETCD_UNSUPPORTED_ARCH=riscv64 "$dest/etcd" --version
"$dest/etcdctl" version
"$dest/etcdutl" version

version=v1.34.3
sha=df11db1c0f08fab3c0baee1e5ce6efbf816af7f1
checkout https://github.com/kubernetes/kubernetes.git "$version" "$sha"
cd "$version"
export GOPROXY=off
pkg=k8s.io/component-base/version
flags="-X $pkg.gitVersion=$version -X $pkg.gitCommit=$sha -X $pkg.gitTreeState=clean -X $pkg.gitMajor=1 -X $pkg.gitMinor=34 -X $pkg.buildDate=$(git show -s --format=%ct | xargs -I{} date -u -d @{} +%FT%TZ)"
components=(kube-apiserver kube-controller-manager kube-scheduler)
printf 'Go build CPUs=%s GOMAXPROCS=%s package jobs=%s\n' "$jobs" "$GOMAXPROCS" "$jobs"
go build -p "$jobs" -mod=vendor -trimpath -ldflags "$flags" -o "$dest/" "${components[@]/#/.\/cmd\/}"
for name in "${components[@]}"; do
  go version -m "$dest/$name"
  sha256sum "$dest/$name"
  "$dest/$name" --version | grep -Fx "Kubernetes $version"
done
