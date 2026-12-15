"""Canary only. Bind a privileged mount request to a previously verified Pod/PV pair."""
import os
import re
import stat
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass

UUID = re.compile('[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')
DRIVER = 'canary.roost.eyrie'
NS = 'roost-canary'
ROOT = '/var/lib/kubelet/pods'

@dataclass(frozen=True)
class Permit:
    worker: str
    pod: str
    uid: str
    claim: str
    kind: str
    guid: str
    provisioner: str

    def __post_init__(self):
        if (not self.provisioner or len(self.provisioner) > 256 or self.worker not in ('eagle', 'kite') or self.kind not in ('files', 'block')
                or self.pod != f'{self.kind}-{self.worker}'
                or not UUID.fullmatch(self.uid) or not UUID.fullmatch(self.claim)
                or not re.fullmatch('[1-9][0-9]{0,19}', self.guid) or int(self.guid) >= 2**64):
            raise ValueError('invalid permit')

    @property
    def handle(self):
        return f'test:{self.kind}:pvc-{self.claim}:{self.guid}'

    @property
    def target(self):
        return f'{ROOT}/{self.uid}/volumes/kubernetes.io~csi/pvc-{self.claim}/mount'

    def check(self, worker, handle, target, context):
        if (worker, handle, target) != (self.worker, self.handle, self.target):
            raise PermissionError('unexpected worker, volume or target')
        expected = {'pod.name': self.pod, 'pod.namespace': NS, 'pod.uid': self.uid,
                    'serviceAccount.name': 'default', 'ephemeral': 'false'}
        attrs = {'csi.storage.k8s.io/' + k: v for k, v in expected.items()}
        attrs['storage.kubernetes.io/csiProvisionerIdentity'] = self.provisioner
        if context != attrs:
            raise PermissionError('unexpected pod identity')

    @contextmanager
    def pin(self, create=False, parent=False):
        # Never traverse a symlink or create a kubelet-owned ancestor. Pin the
        # last directory for mount via /proc/self/fd with pass_fds, no realpath.
        flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY | os.O_CLOEXEC
        with ExitStack() as stack:
            fd = os.open('/', flags)
            stack.callback(os.close, fd)
            for part in self.target.split('/')[1:]:
                if parent and part == 'mount':
                    break
                if create and part == 'mount':
                    try:
                        os.mkdir(part, 0o750, dir_fd=fd)
                    except FileExistsError:
                        pass
                fd = os.open(part, flags, dir_fd=fd)
                stack.callback(os.close, fd)
                info = os.fstat(fd)
                if part != 'mount' and (info.st_uid or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
                    raise PermissionError('untrusted ancestor')
            yield fd