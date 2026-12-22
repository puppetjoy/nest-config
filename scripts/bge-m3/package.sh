#!/bin/bash
# Run from the verified cross-build directory.
set -euo pipefail
src=$(dirname "$(realpath "$0")")
sha256sum -c --quiet "$src/vk.sha256"
sha256sum -c <<'EOF'
17ba404a805077d504b2d1267ff22a962ca3ead154a8e4591ee7fd314a193e12  out2/build/bin/llama-server
aa473d51f451a22f0fcf39ba3330c14bed38a385712b1113440f69df4047a173  bge.gguf
EOF
podman build --arch riscv64 --network=none --pull=never --layers=false -f "$src/Containerfile" -t localhost/bge-m3:c920 .
