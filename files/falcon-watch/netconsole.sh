#!/bin/sh
set -eu
# Do not lower a more verbose operator selection.
read -r level rest < /proc/sys/kernel/printk
if [ "$level" -lt 5 ]; then
    printf '5\n' > /proc/sys/kernel/printk
fi
# Dynamic netconsole is absent on older Falcon kernels. SOL and the
# filtered journal bridge run independently during that coverage gap.
cd /sys/kernel/config/netconsole || exit 0
mkdir -p falcon-watch
cd falcon-watch
if [ "$(cat enabled)" = 0 ]; then
    # Netpoll rejects enslaved ports; bind to the bridge owning local_ip.
    echo br0 > dev_name
    echo 172.22.4.2 > local_ip
    echo 172.22.4.5 > remote_ip
    echo 90:59:af:55:6f:cc > remote_mac
    echo 6666 > remote_port
    echo 1 > enabled
fi
