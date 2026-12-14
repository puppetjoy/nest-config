#!/bin/bash
set -eu
cd /opt/voice-speech
export HOME=/tmp OMP_NUM_THREADS=4 PYTHONDONTWRITEBYTECODE=1
export VK_DRIVER_FILES=$PWD/radv.json LD_LIBRARY_PATH=$PWD/lib
export GGML_VK_DISABLE_HOST_VISIBLE_VIDMEM=1
export AUDIOCPP_ESPEAK_LIBRARY=$PWD/lib/libespeak-ng.so.1 AUDIOCPP_ESPEAK_DATA=$PWD/espeak-ng-data
export AUDIOCPP_MECAB_LIBRARY=$PWD/lib/libmecab.so.2
bin/vkcheck --dispatch
exec /usr/bin/python3 -u service.py
