"""Read one fixed block per roost disk; never inspect or emit the data."""

import mmap
import os
import stat
import sys
import threading
import time

DISKS = ("/dev/disk/by-id/wwn-0x5000c500e5d90038",
         "/dev/disk/by-id/wwn-0x5000c500e5d74fc2")
OFFSET = 5024 * 1048576
SIZE = 4096
PERIOD = 0.5


def read_disk(path):
    # Anonymous mappings are page aligned for direct I/O.
    with mmap.mmap(-1, SIZE) as block:
        failed = False
        while True:
            try:
                fd = os.open(path, os.O_RDONLY | os.O_DIRECT)
                try:
                    if not stat.S_ISBLK(os.fstat(fd).st_mode):
                        raise OSError("not a block device")
                    while True:
                        deadline = time.monotonic() + PERIOD
                        if os.preadv(fd, [block], OFFSET) != SIZE:
                            raise OSError("short direct read")
                        failed = False
                        remaining = deadline - time.monotonic()
                        time.sleep(remaining if remaining > 0 else PERIOD)
                finally:
                    os.close(fd)
            except PermissionError as error:
                # A late device may not have been resolved by DeviceAllow at
                # startup. Let systemd rebuild its allowlist after RestartSec.
                print(f"{path}: {error}; restarting after backoff", file=sys.stderr, flush=True)
                os._exit(1)
            except OSError as error:
                if not failed:
                    print(f"{path}: {error}; retrying every minute", file=sys.stderr)
                    failed = True
                time.sleep(60)


if __name__ == "__main__":
    # A slow or missing member must not stall reads from its peer.
    for disk in DISKS:
        threading.Thread(target=read_disk, args=(disk,)).start()
