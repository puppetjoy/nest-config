#!/usr/bin/python3
"""Falcon sampler. Potentially blocking probes never gate the heartbeat."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import threading
import time


def read(path, default=''):
    try:
        return Path(path).read_text().strip()
    except (OSError,UnicodeError):
        return default


def numbers(paths):
    return [int(v) for path in paths if (v := read(path)).isdigit()]


def topology():
    pci = Path('/sys/bus/pci/devices')
    devices = list(pci.iterdir())
    result = {}
    for f in pci.glob('*/aer_rootport_total_err_fatal'):
        p = f.parent
        cpu = re.split('[-,]', read(p/'local_cpulist'))[0]
        package = read(f'/sys/devices/system/cpu/cpu{cpu}/topology/physical_package_id', '?')
        result[p.name] = [package, [d.name+'='+read(d/'vendor')[2:]+':'+read(d/'device')[2:]
                                    for d in devices if p.resolve() in d.resolve().parents][:24]]
    return result


class Sample:
    def __init__(self):
        self.ports = topology()
        self.last = {}
        self.disks = {}

    def collect(self):
        totals, delta, disks = {}, {}, {}
        for port in self.ports:
            values = numbers(f'/sys/bus/pci/devices/{port}/aer_rootport_total_err_{k}'
                             for k in ('cor', 'nonfatal', 'fatal'))
            if len(values) == 3:
                totals[port] = values
                delta[port] = [max(0, a-b) for a, b in zip(values, self.last.get(port, values))]
        self.last = totals
        for f in Path('/sys/block').glob('nvme*/stat'):
            s = list(map(int, read(f).split()))
            if len(s) < 11:
                continue
            name = f.parent.name
            count, ms = s[0]+s[4], s[3]+s[7]
            c, m = self.disks.get(name, (count, ms))
            disks[name] = [round((ms-m)/(count-c), 2) if count > c else None, s[8], count-c]
            self.disks[name] = count, ms
        ecc = Path('/sys/devices/system/edac/mc')
        return dict(ports=self.ports, totals=totals, delta=delta, nvme=disks,
                    available_kb=next((int(l.split()[1]) for l in read('/proc/meminfo').splitlines() if l.startswith('MemAvailable:')),None),
                    load=os.getloadavg()[0], psi=read('/proc/pressure/memory')[:165],
                    ecc=[numbers(ecc.glob('mc*/'+k+'_count')) for k in ('ce','ue')])


def context():
    result = {}
    for h in Path('/sys/class/hwmon').glob('hwmon*'):
        name = read(h/'name')
        if name in ('coretemp', 'nvme'):
            result[h.name+'_'+name] = max(numbers(h.glob('temp*_input')), default=None)
    result['builders'] = sum(read(p) in ('cc1','cc1plus','rustc','distccd','clang','ld.lld')
                             for p in Path('/proc').glob('[0-9]*/comm'))
    return result


def gpu():
    raw = subprocess.check_output(['nvidia-smi','--query-gpu=utilization.gpu,temperature.gpu,power.draw',
                                   '--format=csv,noheader,nounits'], timeout=3, stderr=subprocess.DEVNULL)
    return [float(n) for n in re.findall(rb'[0-9.]+', raw)[:3]]


def pools():
    raw = subprocess.check_output(['zpool','status','-p'], timeout=5, stderr=subprocess.DEVNULL).decode()
    rows = re.findall(r'^\s*([\w.-]+)\s+(ONLINE|DEGRADED|FAULTED|UNAVAIL|OFFLINE)\s+(\d+)\s+(\d+)\s+(\d+)',raw,re.M)[:40]
    return [[name if name in ('falcon','data','nest') else f'vdev-{i}',*fields]
            for i,(name,*fields) in enumerate(rows)]


def main():
    key = (Path(os.environ['CREDENTIALS_DIRECTORY'])/'key').read_bytes()
    udp = socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    boot = read('/proc/sys/kernel/random/boot_id')
    sample = Sample()
    cache = {}

    def worker(probe, seconds):
        while True:
            try:
                cache[probe.__name__] = [int(time.time()), probe()]
            except Exception:
                pass
            time.sleep(seconds)

    for probe, seconds in [(context,10),(gpu,30),(pools,30)]:
        threading.Thread(target=worker,args=(probe,seconds),daemon=True).start()
    while True:
        start = time.monotonic()
        data = json.dumps(dict(boot=boot, ts=time.time_ns(), aux=cache.copy(), **sample.collect()),
                          separators=(',',':')).encode()
        try:
            udp.sendto(hmac.digest(key,data,hashlib.sha256)+data,('172.22.4.5',9514))
        except OSError:
            pass
        time.sleep(max(0,5+start-time.monotonic()))


if __name__ == '__main__':
    main()
