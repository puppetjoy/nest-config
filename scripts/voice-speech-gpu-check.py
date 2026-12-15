#!/usr/bin/env python3
"""Exercise the same private Vulkan roundtrip as the scheduled Nest monitor."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

import yaml


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1] / 'data/kubernetes/app/voice-speech.yaml'
    data = yaml.safe_load(source.read_text())
    script = data['resources']['roundtrip-monitor-script']['data']['monitor.py']
    env = dict(os.environ, EXPECTED_WORDS=data['roundtrip_monitor_expected_words'],
               MAX_RTF=data['roundtrip_monitor_max_rtf'])
    result = subprocess.run([sys.executable, '-c', script], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=400)
    args.output.write_text(result.stdout)
    print(result.stdout, end='')
    return result.returncode


if __name__ == '__main__':
    sys.exit(main())
