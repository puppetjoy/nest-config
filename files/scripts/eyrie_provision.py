"""Retain-only block and shared file provisioning, serialized by the allocation owner.

A trusted caller selects the namespace, class and claim UID and supplies
an authenticated API client and a quota-limited allocator. Persist the
allocation before publishing; never recreate a missing published volume.
"""
import re


def require(condition):
    if not condition:
        raise RuntimeError('unexpected provisioning state')


def capacity_mib(mib):
    require(type(mib) is int and mib >= 16)
    for shift, suffix in ((40, 'Ei'), (30, 'Pi'), (20, 'Ti'), (10, 'Gi'), (0, 'Mi')):
        if not mib % (1 << shift):
            return {'storage': f'{mib >> shift}{suffix}'}


def access_policy(storage_class, server, *, ext4=False):
    require(type(ext4) is bool and (not ext4 or server is None))
    if server is None:
        return dict(accessModes=['ReadWriteOnce'], volumeMode='Filesystem' if ext4 else 'Block', storageClassName=storage_class)
    require(re.fullmatch(r'[a-z0-9][a-z0-9.-]*[a-z0-9]', server))
    return dict(accessModes=['ReadWriteMany'], volumeMode='Filesystem', storageClassName=storage_class)


def check_transport(server, wired_integrity):
    require(type(wired_integrity) is bool and (not wired_integrity or server is not None))


def provisioner(driver, server):
    # The shared upstream NFS controller must never race our ZFS allocator.
    if driver == 'nfs.csi.k8s.io':
        require(server is not None)
        return 'files.roost.eyrie'
    return driver


def publication(driver, volume, guid, server, *, wired_integrity=False, ext4=False):
    require(type(ext4) is bool and (not ext4 or server is None))
    check_transport(server, wired_integrity)
    attrs = dict(guid=guid)
    options = {}
    if server is not None:
        attrs.update(server=server, share=f'/{volume}-{guid}')
        security = 'sec=krb5i' if wired_integrity else 'sec=krb5p'
        options['mountOptions'] = ['vers=4.2', security, 'hard', 'nosuid', 'nodev']
    csi: dict = dict(driver=driver, volumeHandle=volume, volumeAttributes=attrs)
    if ext4:
        csi['fsType'] = 'ext4'
    return dict(csi=csi, **options)


def check_publication(spec, source):
    require(spec['csi'] == source['csi'] and spec.get('mountOptions', []) == source.get('mountOptions', []))


def provision(api, allocate, driver, storage_class, namespace, claim, uid, mib, *, wired_integrity=False, server=None, binding=None, ext4=False, class_uid=None, named_only=False):
    """Pass (PV UID, backend GUID) for a bound claim; this disables creation."""
    require(re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', uid))
    require(type(mib) is int and mib >= 16)
    check_transport(server, wired_integrity)
    name = 'pvc-' + uid
    size = mib << 20
    capacity = capacity_mib(mib)
    access = access_policy(storage_class, server, ext4=ext4)
    path = f'/api/v1/namespaces/{namespace}/persistentvolumeclaims/{claim}'
    volumes = '/api/v1/persistentvolumes'
    ref = dict(apiVersion='v1', kind='PersistentVolumeClaim', namespace=namespace, name=claim, uid=uid)

    def inspect():
        sc = api('/apis/storage.k8s.io/v1/storageclasses/' + storage_class)
        if class_uid is not None:
            require(sc['metadata']['uid'] == class_uid and not sc['metadata'].get('deletionTimestamp'))
        require(sc['provisioner'] == provisioner(driver, server) and sc['reclaimPolicy'] == 'Retain')
        require(sc['volumeBindingMode'] == 'Immediate' and not sc.get('parameters') and not sc.get('mountOptions'))
        if ext4:
            require(not sc.get('allowVolumeExpansion'))
        pvc = api(path)
        spec = pvc['spec']
        meta = pvc['metadata']
        require(meta['uid'] == uid and not meta.get('deletionTimestamp'))
        require(all(spec[key] == val for key, val in access.items()))
        require(spec['resources']['requests'] == capacity)
        require(not any(spec.get(key) for key in ('selector', 'dataSource', 'dataSourceRef', 'volumeAttributesClassName')))
        require(meta.get('annotations', {}).get('volume.kubernetes.io/storage-provisioner') == provisioner(driver, server))
        if named_only:
            # Paired export readers can only GET their already recorded PV.
            require(binding is not None and server and driver == 'nfs.csi.k8s.io')
            matches = [api(volumes + '/' + name)]
        else:
            result = api(volumes)
            require(not result['metadata'].get('continue'))
            matches = [pv for pv in result['items'] if pv['metadata']['name'] == name
                       or pv['spec'].get('claimRef', {}).get('uid') == uid
                       or pv['spec'].get('csi', {}).get('volumeHandle') == name]
        require(len(matches) <= 1)
        if binding is not None:
            require(matches and pvc['status']['phase'] == 'Bound' and spec.get('volumeName') == name)
            require(pvc['status']['capacity'] == capacity and matches[0]['status']['phase'] == 'Bound')
            require(binding == (matches[0]['metadata']['uid'], matches[0]['spec']['csi']['volumeAttributes']['guid']))
        if not matches:
            require(pvc['status']['phase'] == 'Pending' and not spec.get('volumeName'))
            require('pv.kubernetes.io/bind-completed' not in meta.get('annotations', {}))
            return None
        pv = matches[0]
        require(not pv['metadata'].get('deletionTimestamp') and pv['metadata']['name'] == name)
        require(pvc['status']['phase'] in ('Pending', 'Bound') and spec.get('volumeName', name) == name)
        require(all(pv['spec'][key] == val for key, val in access.items()))
        require(all(pv['spec']['claimRef'][key] == val for key, val in ref.items()))
        require(pv['spec']['capacity'] == capacity and pv['spec']['persistentVolumeReclaimPolicy'] == 'Retain')
        return pv

    old = inspect()
    expected = old['spec']['csi']['volumeAttributes']['guid'] if old else None
    if old:
        require(isinstance(expected, str) and re.fullmatch('[1-9][0-9]{0,19}', expected))
        check_publication(old['spec'], publication(driver, name, expected, server, wired_integrity=wired_integrity, ext4=ext4))
    receipt = allocate(uid, size, expected)
    guid = receipt['guid']
    require(re.fullmatch('[1-9][0-9]{0,19}', guid) and receipt['quota'] == size)
    require(expected is None or guid == expected)
    if ext4:
        require(receipt.get('ext4_uuid') == uid)
    source = publication(driver, name, guid, server, wired_integrity=wired_integrity, ext4=ext4)
    if old is None:
        require(inspect() is None)
        spec = dict(access, capacity=capacity, persistentVolumeReclaimPolicy='Retain', claimRef=ref, **source)
        old = api(volumes, dict(apiVersion='v1', kind='PersistentVolume', metadata=dict(name=name), spec=spec))
    current = inspect()
    if current is None:
        raise RuntimeError('published volume missing')
    require(current['metadata']['uid'] == old['metadata']['uid'])
    check_publication(current['spec'], source)
    return current


def expand(api, grow, driver, storage_class, namespace, claim, uid, pv_uid, guid, before, after, *, wired_integrity=False, server=None, class_uid=None):
    """Under the controller's exclusive gate, resume a volume expansion.

    The backend independently excludes active leases and kernel holders.
    Retry the same immutable intent after any uncertain write, including
    a lost status response. Never advertise space ahead of the backend.
    """
    small, large = capacity_mib(before), capacity_mib(after)
    require(after > before and re.fullmatch('[1-9][0-9]{0,19}', guid))
    require(re.fullmatch('[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', uid))
    volume = 'pvc-' + uid
    pp = '/api/v1/persistentvolumes/' + volume
    cp = f'/api/v1/namespaces/{namespace}/persistentvolumeclaims/{claim}'
    source = publication(driver, volume, guid, server, wired_integrity=wired_integrity)
    access = access_policy(storage_class, server)

    def state():
        sc = api('/apis/storage.k8s.io/v1/storageclasses/' + storage_class)
        if class_uid is not None:
            require(sc['metadata']['uid'] == class_uid and not sc['metadata'].get('deletionTimestamp'))
        require(sc['provisioner'] == provisioner(driver, server) and sc['reclaimPolicy'] == 'Retain' and sc['allowVolumeExpansion'] is True)
        require(sc['volumeBindingMode'] == 'Immediate' and not sc.get('parameters') and not sc.get('mountOptions'))
        pv, pvc = api(pp), api(cp)
        require(pvc['metadata'].get('annotations', {}).get('volume.kubernetes.io/storage-provisioner') == provisioner(driver, server))
        require(not pv['spec'].get('volumeAttributesClassName') and not pvc['spec'].get('volumeAttributesClassName'))
        for obj, identity in ((pv, pv_uid), (pvc, uid)):
            require(obj['metadata']['uid'] == identity and not obj['metadata'].get('deletionTimestamp'))
            require(obj['status']['phase'] == 'Bound' and obj['spec']['storageClassName'] == storage_class)
            require(all(obj['spec'][k] == v for k, v in access.items()))
        ref = pv['spec']['claimRef']
        require((ref['namespace'], ref['name'], ref['uid']) == (namespace, claim, uid))
        check_publication(pv['spec'], source)
        require(pv['spec']['persistentVolumeReclaimPolicy'] == 'Retain')
        require(pvc['spec']['volumeName'] == volume and pvc['spec']['resources']['requests'] == large)
        require((pv['spec']['capacity'], pvc['status']['capacity']) in ((small, small), (large, small), (large, large)))
        attachments = api('/apis/storage.k8s.io/v1/volumeattachments')
        require(not attachments['metadata'].get('continue'))
        require(not any(a['spec']['source'].get('persistentVolumeName') == volume for a in attachments['items']))
        return pv, pvc

    def pin(obj):
        return {key: obj['metadata'][key] for key in ('uid', 'resourceVersion')}

    state()
    receipt = grow(uid, after << 20, guid)
    require(receipt['guid'] == guid and receipt['quota'] == after << 20)
    pv, pvc = state()
    if pv['spec']['capacity'] == small:
        api(pp, dict(metadata=pin(pv), spec=dict(capacity=large)), patch=True)
        pv, pvc = state()
    require(pv['spec']['capacity'] == large)
    if pvc['status']['capacity'] == small:
        api(cp + '/status', dict(metadata=pin(pvc), status=dict(capacity=large)), patch=True)
    pv, pvc = state()
    require(pv['spec']['capacity'] == pvc['status']['capacity'] == large)
    return pv
