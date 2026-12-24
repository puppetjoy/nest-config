#!/bin/sh
set -eu
# Hold the lock until the operator exits; stop only our own reader.
exec 9>/run/falcon-console.lock
flock -n 9 || exit 1
systemctl stop falcon-sol.service
trap 'systemctl start falcon-sol.service' EXIT
systemd-run --quiet --pty --wait --collect -p LimitCORE=0 \
    -p LoadCredentialEncrypted=falcon-ipmi -p DynamicUser=yes \
    /usr/bin/python3 /usr/local/lib/falcon-watch/bmc.py operator
