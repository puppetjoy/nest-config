#!/bin/bash
# Tool-local backport until the frozen Stage1 includes Go >= 1.27.4.
# Gentoo c78844532ae6ab4a6d55c389afbd52939ea85c4e uses the same recipe
# and patches as Nest's 1.27.1. Do not change the frozen repositories.
set -euo pipefail
[[ $(uname -m) == riscv64 && ${GOTOOLCHAIN:?} == local ]]
[[ $(stat -f -c %T /scratch) == tmpfs ]]
launcher=/opt/eyrie-s3/nest-go
"$launcher" version
[[ -d /var/db/pkg/dev-lang/go-1.27.1 ]]
cd /var/db/repos/gentoo/dev-lang/go
sha256sum -c <<'EOF'
ab5ec0df104fe86baffdefe8368ad29135977f850313069bcc97b0733d60d1b8  go-1.27.1.ebuild
e0ae8b845715331fb2a3dd6d36f4cc95707491d5721de59dd78ca882b6b7888e  files/go-1.24-skip-gdb-tests.patch
db4c59c784a55b18991dbdc0b9aafa63c7ec165d844d755daa5f444176113c4a  files/go-1.25-no-dwarf5.patch
2b0c706a285e42e65df5017ac709c30745a95df8d41bb1a382e7c319e2bd4373  files/go-never-download-newer-toolchains.patch
EOF
repo=/scratch/eyrie-go
mkdir "$repo"
mkdir -p "$repo"/{metadata,profiles,dev-lang/go/files} /scratch/{distfiles,portage-tmp}
printf 'eyrie-go\n' > "$repo/profiles/repo_name"
printf 'masters = gentoo\nthin-manifests = true\n' > "$repo/metadata/layout.conf"
cp go-1.27.1.ebuild "$repo/dev-lang/go/go-1.27.5.ebuild"
cp files/{go-1.24-skip-gdb-tests,go-1.25-no-dwarf5,go-never-download-newer-toolchains}.patch "$repo/dev-lang/go/files/"
cat > "$repo/dev-lang/go/Manifest" <<'EOF'
DIST go1.27.5.src.tar.gz 35216288 BLAKE2B 1e025691b3e364ab352d540568b0d3022f32485ec698c239ca3cf343a59b8d2ec01187f89979e8e8840d57277d298a73e5517f47fbb71265e31455e51311d590 SHA512 01f9ab35cf9860028a5f8528823658c7e4905404719e7714ea7e6978748c9817401c1361d3e025e12cc3f07b3cabdedc1910a5cc4a8adc75b3d578eb92dabace
EOF
export DISTDIR=/scratch/distfiles PORTAGE_TMPDIR=/scratch/portage-tmp PORTDIR_OVERLAY="$repo"
cd "$DISTDIR"
curl -fsSL --proto '=https' -O https://go.dev/dl/go1.27.5.src.tar.gz
sha256sum -c <<'EOF'
72b8bac669666b1a72706f0703babf8936f316183afd4cdc479adb2a59b34779  go1.27.5.src.tar.gz
EOF
jobs=$(nproc)
export MAKEOPTS="-j$jobs" GOMAXPROCS=$jobs GOFLAGS="-p=$jobs"
export EMERGE_DEFAULT_OPTS=''
export FEATURES='-buildpkg'
printf 'Building Nest Go from source with %s CPUs\n' "$jobs"
ACCEPT_KEYWORDS='~riscv' emerge --oneshot --nodeps --usepkg=n --getbinpkg=n --verbose '=dev-lang/go-1.27.5::eyrie-go'
[[ -d /var/db/pkg/dev-lang/go-1.27.5 ]]
"$launcher" env GOROOT GOTOOLDIR GOTOOLCHAIN GOVERSION
[[ $("$launcher" env GOVERSION) == go1.27.5* ]]
