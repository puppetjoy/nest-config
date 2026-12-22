#!/usr/bin/env bash
# Run in a clean, network-disabled Nest Stage1. Never enable V on SG2042.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
variant=${1:?expected scalar or c920}
archive=$(realpath "${2:?source tarball}")
out=${3:?new output directory}
case $variant in scalar|c920) ;; *) exit 2 ;; esac
sha=f9de435f3b356d0be32198a3db551c100dcf2f6a4c85afb9c0f69a986a422fc0
printf '%s  %s\n' "$sha" "$archive" | sha256sum -c -
mkdir -- "$out"
cd "$out"
mkdir src
tar -xzf "$archive" --strip-components=1 -C src
unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS CMAKE_TOOLCHAIN_FILE
export GIT_CEILING_DIRECTORIES=$PWD
prefix=
extra=()
case ${4:-native} in
    native) [[ $(uname -m) == riscv64 ]] ;;
    cross-check)
        prefix=riscv64-unknown-linux-gnu-
        extra=(-DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=riscv64
               -DCMAKE_SYSROOT="$("${prefix}gcc" -print-sysroot)") ;;
    *) exit 2 ;;
esac
export CC=${prefix}gcc CXX=${prefix}g++
[[ $($CC -dumpmachine) == riscv64-* ]]
flags='-march=rv64gc -mabi=lp64d'
{
    printf '%s %s\n' "$variant" "$sha"
    sha256sum "$here"/{build.sh,check.c,dot.S,q8.patch}
    "$CC" --version
    "$CXX" --version
    "${prefix}as" --version
    cmake --version
    ninja --version
} > inputs.txt
if [[ $variant == c920 ]]; then
    patch -d src -p1 --fuzz=0 < "$here/q8.patch"
    "$CC" -march=rv64gc_xtheadvector -mabi=lp64d -c "$here/dot.S" -o dot.o
    "$CC" -march=rv64gc -mabi=lp64d -O2 "$here/check.c" dot.o -o check-dot
    printf '\ntarget_sources(ggml-cpu PRIVATE "${CMAKE_SOURCE_DIR}/../dot.o")\n' >> src/CMakeLists.txt
fi
cmake -S src -B build -G Ninja "${extra[@]}" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
    -DCMAKE_C_FLAGS="$flags" -DCMAKE_CXX_FLAGS="$flags" \
    -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF -DGGML_CCACHE=OFF \
    -DGGML_RVV=OFF -DGGML_XTHEADVECTOR=OFF -DGGML_RV_ZFH=OFF \
    -DGGML_RV_ZVFH=OFF -DGGML_RV_ZICBOP=OFF -DGGML_RV_ZIHINTPAUSE=OFF \
    -DGGML_VULKAN=OFF -DGGML_BLAS=OFF -DGGML_LLAMAFILE=OFF \
    -DLLAMA_BUILD_IS_DEV=OFF -DLLAMA_BUILD_UI=OFF -DLLAMA_USE_PREBUILT_UI=OFF -DLLAMA_CONNECT=OFF \
    -DLLAMA_OPENSSL=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF
if [[ -n $prefix ]]; then
    obj=ggml/src/CMakeFiles/ggml-cpu.dir/ggml-cpu
    ninja -C build -j1 "$obj/quants.c.o" "$obj/arch/riscv/quants.c.o"
    exit 0
fi
cmake --build build --parallel "${JOBS:-1}" --target llama-server
readelf -A build/bin/llama-server | tee attributes.txt
if grep -Eq '_(v[0-9]|zve|zvl)' attributes.txt; then
    echo 'Unexpected standard vector ISA' >&2
    exit 1
fi
grep -q 'Tag_RISCV_arch:.*rv64i' attributes.txt
if [[ $variant == c920 ]]; then
    grep -q '_xtheadvector' attributes.txt
    nm build/bin/llama-server | grep ' T nest_dot32_done$'
elif grep -q '_xtheadvector' attributes.txt; then
    exit 1
fi
sha256sum build/bin/llama-server >> inputs.txt