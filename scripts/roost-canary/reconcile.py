"""Post-boot teardown only. Never mount, unmount, reconnect or grant a lease."""
import fcntl
import json
import os
from pathlib import Path
import re
import select
import stat

import lifecycle
from bind_canary import observed
from publish_guard import Permit
from supervisor import Supervisor, worker_namespace
from worker import idle, output, require


class Absent:
    serve_one = Supervisor.serve_one

    def __init__(self, permit, namespace):
        self.p = permit
        self.namespace = namespace
        self.confirmed = False

    def check(self):
        require(os.path.samestat(os.stat('/proc/self/ns/mnt'), os.fstat(self.namespace)))
        require(not observed(self.p.target))
        try:
            with self.p.pin() as fd:
                require(not os.listdir(fd))
        except FileNotFoundError:
            pass

    def dispatch(self, item):
        require(item == dict(Handle=self.p.handle, Target=self.p.target, Attributes=None, Action='unpublish'))
        self.check()
        self.confirmed = True
        print('confirmed absent', flush=True)


def serve(broker, node, registrar, deadline):
    broker.check()
    with lifecycle.plugin(broker.p.worker, deadline, node, registrar) as (sock, server, agent):
        sock.settimeout(5)
        with sock.makefile('rb', buffering=0) as stream:
            while lifecycle.now() < deadline:
                require(server.poll() is None and agent.poll() is None)
                if broker.confirmed and not os.path.lexists(Path(broker.p.target).parent):
                    broker.check()
                    return
                if select.select([sock], [], [], 1)[0]:
                    require(broker.serve_one(stream, sock))
            raise TimeoutError('teardown incomplete')


if __name__ == '__main__':
    os.umask(0o077)
    require(os.geteuid() == 0 and re.fullmatch('/var/tmp/roost-[a-f0-9]{32}', os.getcwd()))
    require(os.stat('.').st_uid == 0 and stat.S_IMODE(os.stat('.').st_mode) == 0o700)
    permit = Permit(**json.loads(Path('permit.json').read_text()))
    with open('/run/lock/roost-2460.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        idle()
        namespace = worker_namespace(permit.worker, int(output('pgrep', '-x', 'kubelet')))
        try:
            serve(Absent(permit, namespace), './node', './registrar', lifecycle.now() + 300)
        finally:
            os.close(namespace)
        idle()
    print('teardown complete')
