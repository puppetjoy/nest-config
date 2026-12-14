#!/bin/bash
# Build only the local audio decoder. No file or network protocols in the worker.
set -euo pipefail
jobs=$(nproc)
printf '%s: using %s build jobs\n' "$0" "$jobs"
git clone --depth 1 --branch n8.1.4 https://github.com/FFmpeg/FFmpeg ffmpeg-src
cd ffmpeg-src
test "$(git rev-parse HEAD)" = b591b1fc0f69af869a2462963b96ef8aeeb456b6
./configure --disable-asm --disable-autodetect \
  --disable-everything --disable-network --disable-doc --disable-ffplay --disable-ffprobe \
  --enable-protocol=pipe --enable-demuxer=wav,ogg,mp3,flac,mov,aac,matroska \
  --enable-parser=opus,vorbis,flac,mpegaudio,aac \
  --enable-decoder=opus,vorbis,mp3,mp3float,flac,aac,pcm_s16le,pcm_f32le,pcm_s24le,pcm_s32le,pcm_u8 \
  --enable-filter=aresample,aformat,anull,atrim --enable-encoder=pcm_s16le --enable-muxer=pcm_s16le
make -j"$jobs" ffmpeg
