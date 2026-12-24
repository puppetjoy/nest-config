#!/bin/bash
set -eo pipefail
journalctl -k -f -n 0 --no-pager -o cat | /usr/bin/python3 /usr/local/lib/falcon-watch/events.py
