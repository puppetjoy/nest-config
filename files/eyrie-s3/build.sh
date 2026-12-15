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

sha=de24ffb097c85e6db7facb198439db38c8952b3a
checkout https://github.com/seaweedfs/seaweedfs.git 4.58 "$sha"
(
  cd 4.58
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

# Keep the IAM control socket and the COSI sidecar local to the store.
cd "$work"
sha=f75d47509dae3e4ed0fd18ce0a60474b78e8d29b
checkout https://github.com/kubernetes-sigs/container-object-storage-interface.git v0.2.2 "$sha"
cd v0.2.2
export GOPROXY=off
build_cosi() {
  local name=$1 modified=$2
  go build -p "$jobs" -mod=vendor -trimpath -ldflags='-s -w' -o "$dest/$name" "./$name/cmd"
  go version -m "$dest/$name" | tee "$work/$name.meta"
  grep -F "vcs.revision=$sha" "$work/$name.meta"
  grep -F "vcs.modified=$modified" "$work/$name.meta"
  sha256sum "$dest/$name"
}
build_cosi sidecar false
# Remove when upstream preserves ready status across optimistic retries.
# Both the exact checkout above and the patched file below are pinned.
git apply --unidiff-zero - <<'PATCH'
--- a/controller/pkg/bucketclaim/bucketclaim.go
+++ b/controller/pkg/bucketclaim/bucketclaim.go
@@ -136 +136 @@
-	if bucketClaim.Status.BucketReady {
+	if bucketClaim.Status.BucketReady && bucketClaim.Status.BucketName != "" && controllerutil.ContainsFinalizer(bucketClaim, util.BucketClaimFinalizer) {
@@ -236 +236,11 @@
-		// Apply the status changes to the latest version
+		if latest.UID != inputBucketClaim.UID || !latest.DeletionTimestamp.IsZero() {
+			return fmt.Errorf("claim replaced or deleting during provisioning")
+		}
+		if latest.Status.BucketName != "" && latest.Status.BucketName != statusBucketName {
+			return fmt.Errorf("claim binding changed during provisioning")
+		}
+		// The sidecar may already have acknowledged this binding while we retried.
+		if latest.Status.BucketName == statusBucketName && (latest.Status.BucketReady || !statusBucketReady) {
+			bucketClaim = latest
+			return nil
+		}
@@ -238 +248 @@
-		latest.Status.BucketReady = statusBucketReady
+		latest.Status.BucketReady = latest.Status.BucketReady || statusBucketReady
@@ -268 +278,6 @@
-		// Add the finalizer to the latest version
+		if latest.UID != inputBucketClaim.UID || !latest.DeletionTimestamp.IsZero() {
+			return fmt.Errorf("claim replaced or deleting before finalization")
+		}
+		if controllerutil.ContainsFinalizer(latest, util.BucketClaimFinalizer) {
+			return nil
+		}
PATCH
sha256sum -c <<'EOF'
2b81c2e733d4ac8d1b690da959e616bb607bafd015721055fb96dcca9e06e432  controller/pkg/bucketclaim/bucketclaim.go
EOF
go test -mod=vendor -p "$jobs" ./controller/pkg/bucketclaim
build_cosi controller true
