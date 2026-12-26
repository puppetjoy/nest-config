#!/bin/bash
# Run from the Mars U-Boot checkout. Only accept pristine or fully patched sources.
set -eu
export PATH=/usr/bin:/bin
patch=${0%.sh}.patch
rsa=lib/rsa/rsa-sign.c
header=include/u-boot/openssl-engine.h

verify() {
    [[ -f $2 && ! -L $2 && ! -x $2 ]] && printf '%s  %s\n' "$1" "$2" | sha256sum --check --status
}

patched() {
    verify 85f97d4f387aad90fbf8f119e510ad1c19978f24eba4ddce5c0cb64547fcc821 "$rsa" &&
        verify 7a8fe3a6ddce950c96060045830ab364c4cfdc431b7172b22bce407ca86971fd "$header"
}

trap 'echo "Unexpected Mars U-Boot revision, source or backport; refusing build" >&2' ERR
[[ $(git rev-parse HEAD) == 9aff880279ea07df07425b95364a674da15205fe ]]
verify e8f0c15c532a7cc784a24be0a4e1db8b5dea256c99f27c0851e0bca91f31b871 "$patch"
# Leave generated build outputs alone, but reject any other tracked changes.
git diff --cached --quiet HEAD
git diff --quiet -- . ":(exclude)$rsa"
if patched; then
    exit 0
fi
if [[ ${1:-} == --check ]]; then
    exit 1
fi
[[ ! -e $header && ! -L $header ]]
git diff --quiet -- "$rsa"
git apply --whitespace=nowarn "$patch"
patched
