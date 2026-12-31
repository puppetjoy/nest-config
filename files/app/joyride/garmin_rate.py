#!/usr/bin/python3 -I
"""Single Apache RewriteMap token bucket. Only a constant key crosses the pipe."""
import sys
import time

remaining = 8.0
previous = time.monotonic()
for line in sys.stdin.buffer:
    now = time.monotonic()
    remaining = min(8.0, remaining + 3 * (now - previous))
    previous = now
    allowed = line == b'edge\n' and remaining >= 1
    if allowed:
        remaining -= 1
    print('allow' if allowed else 'deny', flush=True)
