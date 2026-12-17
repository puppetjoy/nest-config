"""Kubernetes side of a serialized, Retain-only Eyrie block attacher.

The caller pins the PV, claim and allowed node from trusted inventory and
holds the backend lock across reconciliation. Status is not a grant. On
restart fence orphan grants before serving requests; never infer detachment
from an API error or a missing object. Only the backend may attest a fence.
"""
import hashlib
from contextlib import contextmanager
from dataclasses import dataclass


class ReconcileError(RuntimeError):
    """Stop this attempt and reconcile against the locked backend."""


def check_state(condition):
    if not condition:
        raise ReconcileError('attachment state changed')


@dataclass(frozen=True)
class Attachment:
    name: str
    uid: str
    node: str
    driver: str
    volume: str
    pv_uid: str
    namespace: str
    claim: str
    claim_uid: str
    finalizer: str
    guid: str
    capacity: str
    receipt: bytes | None = None
    ext4: bool = False

    collection = '/apis/storage.k8s.io/v1/volumeattachments'

    @property
    def path(self):
        return self.collection + '/' + self.name

    def _bound(self, api):
        pv = api('/api/v1/persistentvolumes/' + self.volume)
        pvc = api(f'/api/v1/namespaces/{self.namespace}/persistentvolumeclaims/{self.claim}')
        for obj, uid in ((pv, self.pv_uid), (pvc, self.claim_uid)):
            check_state(obj['metadata']['uid'] == uid and not obj['metadata'].get('deletionTimestamp'))
            check_state(obj['status']['phase'] == 'Bound')
            check_state(obj['spec']['accessModes'] in (['ReadWriteOnce'], ['ReadWriteOncePod']))
        spec = pv['spec']
        ref = spec['claimRef']
        check_state((ref['namespace'], ref['name'], ref['uid']) == (self.namespace, self.claim, self.claim_uid))
        check_state(pvc['spec']['volumeName'] == self.volume and spec['persistentVolumeReclaimPolicy'] == 'Retain')
        check_state(type(self.ext4) is bool and not spec.get('mountOptions'))
        source: dict = dict(driver=self.driver, volumeHandle=self.volume, volumeAttributes=dict(guid=self.guid))
        if self.ext4:
            source['fsType'] = 'ext4'
        check_state(spec['csi'] == source)
        check_state(spec['accessModes'] == pvc['spec']['accessModes'])
        check_state(spec.get('storageClassName', '') == pvc['spec'].get('storageClassName', ''))
        check_state(spec['capacity'] == pvc['spec']['resources']['requests'])
        check_state(not spec.get('volumeAttributesClassName') and not pvc['spec'].get('volumeAttributesClassName'))
        check_state(spec['volumeMode'] == pvc['spec']['volumeMode'] == ('Filesystem' if self.ext4 else 'Block'))
        check_state(spec['capacity'] == pvc['status']['capacity'] == {'storage': self.capacity})

    def _inspect(self, api, deleting, attached):
        if not deleting:
            self._bound(api)
            result = api(self.collection)
            check_state(not result['metadata'].get('continue'))
            related = [item['metadata']['uid'] for item in result['items']
                       if item['spec']['source'].get('persistentVolumeName') == self.volume]
            check_state(related == [self.uid])
        obj = api(self.path)
        check_state(obj['spec'] == dict(nodeName=self.node, attacher=self.driver,
                                        source=dict(persistentVolumeName=self.volume)))
        meta = obj['metadata']
        check_state(meta['uid'] == self.uid and meta['name'] == self.name)
        check_state(bool(meta.get('deletionTimestamp')) == deleting)
        check_state(obj.get('status', {}).get('attached', False) is attached)
        if not deleting:
            expected = self._context() if attached else {}
            check_state(obj.get('status', {}).get('attachmentMetadata', {}) == expected)
        return dict(uid=self.uid, resourceVersion=meta['resourceVersion']), meta.get('finalizers', [])

    def _context(self):
        if self.receipt is None:
            return {}
        check_state(type(self.receipt) is bytes and len(self.receipt) == 68)
        check_state(self.receipt[:36] == self.uid.encode('ascii'))
        return {'receipt': self.receipt.hex()}

    def prepare(self, api):
        # Kubernetes csi.getAttachmentName uses the handle, driver and Node name.
        # Only gate new grants: a legacy attachment must still be fenceable.
        identity = (self.volume + self.driver + self.node).encode('utf-8')
        check_state(self.name == 'csi-' + hashlib.sha256(identity).hexdigest())
        self._context()
        meta, finalizers = self._inspect(api, False, False)
        if self.finalizer not in finalizers:
            api(self.path, dict(metadata=dict(meta, finalizers=finalizers + [self.finalizer])), patch=True)
        self._protected(api, False, False)

    def _protected(self, api, deleting, attached):
        meta, finalizers = self._inspect(api, deleting, attached)
        check_state(self.finalizer in finalizers)
        return meta, finalizers

    def publish(self, api, grant_uid):
        """Call only after grant readback. Fence on any ambiguous result."""
        check_state(grant_uid == self.uid)
        meta, _ = self._protected(api, False, False)
        api(self.path + '/status', dict(metadata=meta, status=dict(attached=True, attachmentMetadata=self._context())), patch=True)
        self._protected(api, False, True)

    def release(self, api, fenced_uid):
        """Permit an unrelated pending request, but never release its fence."""
        check_state(fenced_uid == self.uid)
        attached = api(self.path).get('status', {}).get('attached', False)
        if attached:
            meta, _ = self._protected(api, True, True)
            api(self.path + '/status', dict(metadata=meta, status=dict(attached=False, attachmentMetadata=None)), patch=True)
        meta, finalizers = self._protected(api, True, False)
        remaining = [item for item in finalizers if item != self.finalizer]
        api(self.path, dict(metadata=dict(meta, finalizers=remaining)), patch=True)

    @contextmanager
    def serve(self, api, enable, fence):
        """Serialize one grant under the caller's exclusive allocation lock.

        Both callbacks must attest this exact UID. Fence even on uncertain
        enable or publish. On any error retain protection for reconciliation;
        do not retry enable. Normal return requires a deletion request.
        """
        self.prepare(api)
        try:
            self.publish(api, enable(self))
            yield
            self._protected(api, True, True)
        finally:
            receipt = fence(self)
            check_state(receipt == self.uid)
        self.release(api, receipt)
