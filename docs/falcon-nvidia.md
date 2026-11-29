# Falcon graphics and guest retirement

Falcon uses the RTX 4060 for Xorg and application rendering. The XRender
backend is scoped to picom on Falcon; application GLX still uses NVIDIA. The
verified Xorg layout is DP-0 on the left and DP-4 primary on the right, both
2560×1440. The Intel Arc A750 and Caracara are retired. The Arc PCIe failure
was not traced to a specific initiating component; the replacement is not a
causal repair of the retired device.

Caracara is undefined, not deleted. Its inactive XML is archived on Falcon at
`/root/falcon-nvidia-cutover/caracara.xml`. Retain its Windows zvol, NVRAM and
TPM state; do not commit those assets or redefine or autostart the guest.
The host CPU, hugepage and PCI reservations are no longer needed. Libvirt,
KVM and CI runner dependencies remain in use and are not part of retirement.

## Boot cutover

The known working fallback is Falcon's selected and default 6.18.21 NVIDIA
entry. The existing 6.18.56 NVIDIA trial entry is **not** bootable evidence:
its NVIDIA module is missing. The managed build targets the ordinary Nest
kernel and builds matching NVIDIA modules. Before applying the candidate,
preserve the working entry, every payload it references, its module files and
the matching userspace/boot-environment rollback. Portage can remove the old
module files when reinstalling the driver for another kernel even if the
version does not change. Ensure the automatic Puppet timer cannot replace the
working default before those checks and the normal scoped build are ready.

Use the ordinary `nest::puppet::run` plan with `build=kernel` for the kernel
build. Before a coordinated reboot, verify the exact target kernel and its
NVIDIA module release, ZFS/initramfs, boot-entry options and selection, plus
continued availability of the preserved fallback. Verify actual boot, GPU
binding, NVIDIA GLX, the two outputs and picom after reboot; confirm that CPU,
hugepage and PCI reservations are absent. Preserve service readiness and use
the standard storage-safe maintenance procedure.

Remove retired Arc-only trial payloads only after resolving all boot-entry
references. Preserve archived incident evidence. Plex stays on the official
image with no Arc device request; direct play is independent of transcoding.
Treat Firefox decode and Plex hardware transcode as separate qualification
steps. Neither NVIDIA GLX nor the presence of a codec library proves hardware
video decoding or encoding. Don't relax Firefox's sandbox or give Plex a
privileged container to claim acceleration.
