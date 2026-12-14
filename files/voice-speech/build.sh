#!/bin/bash
# Executed by nest::build::tool inside the RISC-V Stage1 container.
set -euo pipefail
jobs=$(nproc)
printf '%s: using %s build jobs\n' "$0" "$jobs"
umask 022
test "$(uname -m)" = riscv64
app=/opt/voice-speech
work=$(mktemp -d /var/tmp/voice-speech.XXXXXXXX)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir -p "$app"/{data,bin,lib}
chmod 0755 "$app/start.sh"
fetch() {
  git init -q "$1"
  git -C "$1" fetch --depth=1 "https://github.com/$2.git" "$3"
  git -C "$1" checkout -q --detach FETCH_HEAD
  test "$(git -C "$1" rev-parse HEAD)" = "$3"
}
fetch whisper ggml-org/whisper.cpp 2eeeba56e9edd762b4b38467bab96c2517163158
fetch audio 0xShug0/audio.cpp 9f1da8d30f7a55fd6e670cee19c5116dd275c260
fetch espeak espeak-ng/espeak-ng 4870adfa25b1a32b4361592f1be8a40337c58d6c
fetch mecab taku910/mecab 61b90ba6e669dc2d7d533d4a80d206f3b31d52b1
for project in whisper audio; do
  git -C "$project" apply "$app/$project.patch"
done
cp "$app/vk.sha512" .
bash "$app/fetch-vk.sh"
bash "$app/build-vk.sh"
cp -L vk/local/lib/libvulkan_radeon.so vk/local/lib*/libvulkan.so.1 "$app/lib/"
sed "s|$work/vk/local/lib/|$app/lib/|" vk/local/share/vulkan/icd.d/radeon_icd.riscv64.json > "$app/radv.json"
grep -F "$app/lib/libvulkan_radeon.so" "$app/radv.json"
export LD_LIBRARY_PATH=$app/lib
# Resolve the installed ICD and its dependencies eagerly without a GPU.
python3 - "$app/radv.json" <<'PY'
import ctypes, json, sys
with open(sys.argv[1]) as manifest:
    driver = json.load(manifest)['ICD']['library_path']
ctypes.CDLL(driver).vk_icdGetInstanceProcAddr
print('Loaded RADV:', driver)
PY
export CMAKE_PREFIX_PATH=$work/vk/local
export CMAKE_POLICY_VERSION_MINIMUM=3.5
common=(-G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF
  -DGGML_NATIVE=OFF -DGGML_RVV=OFF -DGGML_RV_ZFH=OFF -DGGML_RV_ZVFH=OFF
  -DGGML_RV_ZICBOP=OFF -DGGML_RV_ZIHINTPAUSE=OFF -DGGML_BLAS=OFF -DGGML_VULKAN=ON)
cmake -S whisper -B stt "${common[@]}" -DGGML_OPENMP=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_CURL=OFF
ninja -C stt -j"$jobs" whisper-server
cmake -S audio -B tts "${common[@]}" -DAUDIOCPP_MODEL_SET=custom -DAUDIOCPP_MODELS=kokoro_tts \
  -DAUDIOCPP_STATIC_ESPEAK=OFF -DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=OFF -DAUDIOCPP_BUILD_SERVER_FRONTENDS=OFF
ninja -C tts -j"$jobs" audiocpp_server
install stt/bin/whisper-server "$app/bin/wserver"
install tts/bin/audiocpp_server "$app/bin/aserver"
cmake -G Ninja -S espeak -B phonemes -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON \
  -DUSE_LIBSONIC=OFF -DUSE_LIBPCAUDIO=OFF -DUSE_MBROLA=OFF -DBUILD_TESTING=OFF -DESPEAK_BUILD_MANPAGES=OFF
ninja -C phonemes -j"$jobs"
cp -a phonemes/espeak-ng-data "$app/"
cp -L phonemes/src/libespeak-ng/libespeak-ng.so.1 "$app/lib/"
(
  cd mecab/mecab
  autoconf
  # The pinned config.guess predates RISC-V. This builder is native riscv64.
  ./configure --build=riscv64-unknown-linux-gnu --disable-static --with-charset=utf8 CXXFLAGS='-O2 -std=gnu++14'
  make -C src -j"$jobs" libmecab.la
)
cp -L mecab/mecab/src/.libs/libmecab.so.2 "$app/lib/"
bash "$app/build-decoder.sh"
install ffmpeg-src/ffmpeg "$app/bin/ffmpeg"
for program in "$app"/bin/* "$app"/lib/*.so*; do
  ldd "$program" > dependencies
  if grep 'not found' dependencies; then exit 1; fi
done
python3 -m py_compile "$app/normalize.py" "$app/service.py"
curl -fLsS --retry 4 -o turbo.bin https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo.bin
curl -fLsS --retry 4 -o koko.gguf https://huggingface.co/audio-cpp/audio.cpp-gguf/resolve/d10b30545a7488e023baf7e34833c26a431734d7/Kokoro-82M-GGUF/kokoro-82m-multilingual-q8_0.gguf
sha256sum -c "$app/models.sha256"
mv turbo.bin koko.gguf "$app/data/"
glslangValidator --target-env vulkan1.1 -V "$app/check.comp" --vn shader -o check.h
cc -O2 -I. -Ivk/local/include "$app/check.c" "$app/lib/libvulkan.so.1" -o vkcheck
install vkcheck "$app/bin/"
