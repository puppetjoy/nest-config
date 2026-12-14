#!/bin/bash
set -eu
jobs=$(nproc)
printf '%s: using %s build jobs\n' "$0" "$jobs"
pkg-config --print-errors --exists 'libdrm >= 2.4.133' 'libdrm_amdgpu >= 2.4.133'
export PATH="$PWD/tools:$PATH"
umask 022
mkdir -p vk
cd vk
if ! test -e ready; then
 tar xf ../vk.tar
 sha512sum -c vk.sha512
 for a in *.tar.gz *.tar.xz; do d=${a%%.tar.*}; mkdir -p "$d"; tar xf "$a" -C "$d" --strip-components=1; done
 touch ready
fi
export PYTHONPATH=$PWD/mako-1.4.3:$PWD/mako-1.4.3/lib:$PWD/ply-3.11
export CMAKE_PREFIX_PATH=$PWD/local
python3 -c 'import mako,ply;print(mako.__version__)'
cmake -G Ninja -S vulkan-headers-*0 -B headers -DCMAKE_INSTALL_PREFIX="$PWD/local" -DVULKAN_HEADERS_ENABLE_TESTS=OFF
ninja -C headers -j"$jobs" install
cmake -G Ninja -S vulkan-loader-*0 -B loader -DCMAKE_INSTALL_PREFIX="$PWD/local" -DCMAKE_BUILD_TYPE=Release -DBUILD_WSI_XCB_SUPPORT=OFF -DBUILD_WSI_XLIB_SUPPORT=OFF -DBUILD_WSI_WAYLAND_SUPPORT=OFF -DBUILD_WSI_DIRECTFB_SUPPORT=OFF -DBUILD_TESTS=OFF
ninja -C loader -j"$jobs" install
meson setup radv mesa-26.2.3 --prefix="$PWD/local" --libdir=lib --buildtype=release -Dplatforms=[] -Dgallium-drivers=[] -Dvulkan-drivers=amd -Dllvm=disabled -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dopengl=false -Dgles1=disabled -Dgles2=disabled -Dbuild-tests=false -Dvideo-codecs=[] -Dvalgrind=disabled -Dlibunwind=disabled -Dxmlconfig=disabled
ninja -C radv -j"$jobs" install
find local -name '*vulkan*so*' -o -name '*icd*.json'
