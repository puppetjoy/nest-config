"""Reduce console input to fixed categories and PCI addresses before transport or storage."""
import re


def classify(line):
    s = line.lower()
    if 'falcon-watch-probe' in s:
        return 'probe', 0, ''
    port = re.search(r'\b[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]\b',s)
    if 'pcie' in s or 'aer:' in s or 'dpc:' in s:
        if re.search(r'non[- ]?fatal|uncorrect|containment',s) and not re.search(r'\(fatal\)|severity=fatal',s):
            level = 2
        elif re.search(r'\bfatal\b|surprise down|link down',s):
            level = 3
        elif 'corrected' in s or 'correctable' in s:
            level = 1
        else:
            return
        return 'pcie',level,port[0] if port else ''
    for category, pattern, level in [('nvme',r'nvme.*(timeout|timed out|reset|down|abort)',2),
                                     ('kernel',r'kernel panic|hard lockup|machine check exception',3),
                                     ('zfs',r'zfs.*(error|suspend)|zio pool=',2),
                                     ('gpu',r'nvrm: xid|fallen off the bus',2),
                                     ('ecc',r'edac.*(ce |ue |error)',2)]:
        if re.search(pattern,s):
            return category,level,''


if __name__ == '__main__':
    import socket
    import sys
    sock = socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    for line in sys.stdin:
        if event := classify(line):
            # Transmit only the normalized event, never a journal line.
            category,level,port = event
            sock.sendto(f'{category} {level} {port}'.encode(),('172.22.4.5',9515))
