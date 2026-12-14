"""Publish a board snapshot while participating in Native maintenance admission."""
from pathlib import Path
import runpy
import sys

from hermes_cli.maintenance_admission import work


def main() -> int:
    publisher = Path(sys.argv[1]).resolve(strict=True)
    if sys.argv[2:3] == ['--watch']:
        source, destination = map(Path, sys.argv[3:])
        # The watcher acquires a fresh lease per batch, never across idle waits.
        runpy.run_path(str(publisher))['watch'](source, destination, admission=work)
        return 0
    with work() as lease:
        if lease is None:
            print('Snapshot deferred: Native maintenance admission is closed', file=sys.stderr)
            return 0
        # Run in this process: no child can outlive the lease if systemd stops us.
        sys.argv = [str(publisher), *sys.argv[2:]]
        runpy.run_path(str(publisher), run_name='__main__')
    return 0


if __name__ == '__main__':
    sys.exit(main())
