#!/usr/bin/python3 -IB
"""Local Eagle metrics. Only rootful container metadata needs privilege."""
import json
import os
from pathlib import Path
import pwd
import re
import socket
import subprocess
import sys
import tempfile
import time


def read(*args):
    return subprocess.check_output(args, text=True, timeout=15)


def versions():
    result = {}
    for name in ('gitlab', 'gitlab-runner'):
        if not Path(f'/etc/systemd/system/container-{name}.service').exists():
            continue
        try:
            image = read('/usr/bin/podman', 'ps', '--filter', f'name=^{name}$', '--format', '{{.Image}}')
            match = re.search(r':(?:alpine-v)?(\d+\.\d+\.\d+)(?:-ce\.\d+)?$', image.strip())
            if match:
                result[name] = match[1]
        except (OSError, subprocess.SubprocessError):
            continue
    return result


def io_errors(device):
    return any(int(device.get(key, 0)) for key in ('read_errors', 'write_errors', 'checksum_errors')) or any(
        io_errors(child) for child in device.get('vdevs', {}).values())


def pools():
    status = json.loads(read('/usr/sbin/zpool', 'status', '-jp'))['pools']
    result = {}
    for line in read('/usr/sbin/zpool', 'list', '-Hp', '-o', 'name,cap,free,size,health').splitlines():
        name, used, free, size, state = line.split('\t')
        info = status.get(name, {})
        scan = info.get('scan_stats', {})
        active = scan.get('state') == 'SCANNING'
        result[name] = dict(state=state if info.get('state') == state else 'UNKNOWN',
                            used=int(used) if used.isdigit() else None,
                            free=int(free) if free.isdigit() else None,
                            size=int(size) if size.isdigit() else None,
                            errors=int(info.get('error_count', 0)), io=io_errors(info),
                            scan=scan.get('function') if active else None)
    return result


def vitals():
    result: dict = {'uptime': int(float(Path('/proc/uptime').read_text().split()[0]))}
    mem = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
           if line.startswith(('MemTotal:', 'MemAvailable:'))}
    if mem.get('MemTotal') and 'MemAvailable' in mem:
        result['total'] = mem['MemTotal'] * 1024
        result['used'] = result['total'] - mem['MemAvailable'] * 1024
        result['ram'] = round(100 * (1 - mem['MemAvailable'] / mem['MemTotal']), 1)
    try:
        fields = dict(line.split('=', 1) for line in read('/usr/bin/systemctl', 'show', '-p', 'SystemState', '-p', 'NFailedUnits').splitlines())
        result.update(system=fields['SystemState'], failed=int(fields['NFailedUnits']))
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        pass
    return result


def cpu_usage():
    # Exclude guest and guest_nice (already charged to user and nice).
    def counters():
        with open('/proc/stat') as stream:
            ticks = list(map(int, stream.readline().split()[1:9]))
        return sum(ticks), ticks[3] + ticks[4]
    count = os.sysconf('SC_NPROCESSORS_ONLN')
    total, idle = counters()
    time.sleep(2)
    end, free = counters()
    if end > total and 0 <= free - idle <= end - total and count == os.sysconf('SC_NPROCESSORS_ONLN'):
        return [count * (1 - (free - idle) / (end - total)), count]


if __name__ == '__main__':
    apps = versions() if os.getuid() == 0 else {}
    if os.getuid() == 0:
        user = pwd.getpwnam(sys.argv[1])
        os.setgroups([])
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)
    sample = dict(cpuUsage=cpu_usage(), time=int(time.time()), apps=apps, load=round(100 * os.getloadavg()[1] / os.sysconf('SC_NPROCESSORS_ONLN'), 1), pools=pools(), **vitals())
    if '--publish' not in sys.argv:
        print(json.dumps(sample))
    else:
        directory = Path('/nest/home/.eagle-wall')
        directory.mkdir(mode=0o700, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', dir=directory, delete_on_close=False) as output:
            json.dump(sample, output)
            output.close()
            os.replace(output.name, directory / (socket.gethostname().split('.')[0] + '.json'))