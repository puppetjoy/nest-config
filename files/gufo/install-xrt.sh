#!/bin/bash
# Extract only the XRT SDK subset Gufo uses. In particular, never overlay
# Debian's HIP headers, OpenCL stack or driver packages on Gentoo.
set -euo pipefail
version='2.25.0-4~bpo13+1'
prefix=/opt/xilinx/xrt
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

unpack() {
  local package=$1 digest=$2
  shift 2
  curl -fsSL --retry 3 -o "$package.deb" \
    "https://deb.debian.org/debian/pool/main/x/xrt/${package}_${version}_amd64.deb"
  printf '%s  %s.deb\n' "$digest" "$package" | sha256sum -c -
  ar p "$package.deb" data.tar.xz | tar -xJ --no-same-owner "$@" "./usr/share/doc/$package/copyright"
}

lib=./usr/lib/x86_64-linux-gnu/libxrt_coreutil.so
unpack libxrt-dev 8765beec8a8448527b8b842a2a0d8f43f2349e5e8b738194c0909e1b078b5e13 ./usr/include/xrt "$lib"
unpack libxrt2 1d85e8c4f0445392e2a7b03388da95aea3fe89e69d1105a34e656d2f17f442f6 "$lib.2" "$lib.2.25.00"
install -d "$prefix/lib"
cp -a usr/include usr/share "$prefix/"
cp -a "$lib"* "$prefix/lib/"
