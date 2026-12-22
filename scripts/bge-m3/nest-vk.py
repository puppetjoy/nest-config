#!/usr/bin/python3
"""Owl Python 3.14. Check the Nest cache; --stage NEWDIR also streams LLVM and writes a private SDK."""
import argparse, hashlib, json, shutil, tarfile
from pathlib import Path
PINS = {
  "dev-libs/elfutils/elfutils-0.196-r1-1.gpkg.tar": [
    "543b8459e5853f4535909c9f93d6e1ee8e4a592e",
    "da198d91ae1d42d3e9617d5c3f052788984ce8a5018e99088737dae8eed842bae8802cf98660acf26728837b56ceb7a71a1ccfd7f32d8cc071ac29bd85f7b9f3",
    {
      "/usr/lib64/libelf-0.196.so": "libelf.so.1"
    }
  ],
  "dev-libs/expat/expat-2.8.5-1.gpkg.tar": [
    "b29ec9ad518bf47664c540d8614f98240bb31987",
    "639aba088262bffe05ed948894ec66cd7e3047de878c80bd53aea5b4c9f0ec48b2756bb25793f312265b9e4e766e5e860848f90b46e07c212408dc1c7d467e5e",
    {
      "/usr/lib64/libexpat.so.1.12.5": "libexpat.so.1"
    }
  ],
  "x11-libs/libX11/libX11-1.8.13-1.gpkg.tar": [
    "cc0926d8ef585427314fe60710c07c3aa32adc0e",
    "6413de88ba1142cc555107bd65763b216f8113be66c65401e3c7f3e2f92ee15ce233c5c9437c43a23a8ad53695049c01bab22be44553fcb49700304ef8ed07d7",
    {
      "/usr/lib64/libX11-xcb.so.1.0.0": "libX11-xcb.so.1"
    }
  ],
  "x11-libs/libXau/libXau-1.0.12-1.gpkg.tar": [
    "5d1c9f4911f3d81d23eadf1d63300095b971c6a5",
    "1a79f0c0b056b70e5888bdd72bcd5dc6cd48b76d7e7e66d1bb65f2084c50607a998f81e387413d18c3dedb4717046c816d175376cfbcf5d6fe293dd1559c786a",
    {
      "/usr/lib64/libXau.so.6.0.0": "libXau.so.6"
    }
  ],
  "x11-libs/libXdmcp/libXdmcp-1.1.5-1.gpkg.tar": [
    "091fd66c4743b7cd6e2f7e92ac9d28afc5403706",
    "a7831de345bfad50bce8158a5492cd6f578e55a6d0a18a38475e6c15d883e63c544a975673a032ab0d4007f36f97b37d44bcf27b3fd933171fab65ef0dca0bfe",
    {
      "/usr/lib64/libXdmcp.so.6.0.0": "libXdmcp.so.6"
    }
  ],
  "media-libs/libdisplay-info/libdisplay-info-0.3.0-1.gpkg.tar": [
    "a2403e265cac12915c35b321394c0c2d3eb55ab2",
    "6fb603def6f98c0389cfd394b0c673ec349c1fefa76723547f4ef00da3da3f7826a368c044e9959fafccd8a8e63e65a34cf6da24a8f23e285a678966785c4977",
    {
      "/usr/lib64/libdisplay-info.so.0.3.0": "libdisplay-info.so.3"
    }
  ],
  "x11-libs/libdrm/libdrm-2.4.134-1.gpkg.tar": [
    "da69b9a4385b1f7a5be03fa447cd7d2a6e1952f0",
    "8fcf64f4704a666e0c8f6904bf423af65e7952498df1bb26ffd69da55fbef3f4b9d9a580dbcabc83fd8e0045626cee283a6d6fa16492c96b285dbb1ed220c968",
    {
      "/usr/lib64/libdrm.so.2.134.0": "libdrm.so.2",
      "/usr/lib64/libdrm_amdgpu.so.1.134.0": "libdrm_amdgpu.so.1"
    }
  ],
  "dev-libs/libffi/libffi-3.8.0-1.gpkg.tar": [
    "807d6e14ab7595bda22519de80b938f73ef331f7",
    "9b2d467fd58d7417268fab2d75278a430ad2179a81b7b68547971f299d703d569ebd6bf79c39c0da997e118ba812fe61ce32c004b6cda35b9463cf92f169074f",
    {
      "/usr/lib64/libffi.so.8.5.0": "libffi.so.8"
    }
  ],
  "x11-libs/libxcb/libxcb-1.17.0-1.gpkg.tar": [
    "57bb8615519795b83695b23d3de8d4d9767feeac",
    "b89bf362d3dca4980852471c86fe8854b22ccc7228e73b16ab883e7a4287151cfc95299ef2c9045cb2dd6377d422460d0ef1beb74ef17dcce35d366a02dcaa8e",
    {
      "/usr/lib64/libxcb-dri3.so.0.1.0": "libxcb-dri3.so.0",
      "/usr/lib64/libxcb.so.1.1.0": "libxcb.so.1",
      "/usr/lib64/libxcb-present.so.0.0.0": "libxcb-present.so.0",
      "/usr/lib64/libxcb-sync.so.1.0.0": "libxcb-sync.so.1",
      "/usr/lib64/libxcb-randr.so.0.1.0": "libxcb-randr.so.0",
      "/usr/lib64/libxcb-shm.so.0.0.0": "libxcb-shm.so.0",
      "/usr/lib64/libxcb-xfixes.so.0.0.0": "libxcb-xfixes.so.0"
    }
  ],
  "dev-libs/libxml2/libxml2-2.15.4-1.gpkg.tar": [
    "973589fd7de6eb1ae03feff7cf1cb144d204c84e",
    "fae7040fb50d368acd6995cc487cb0d462e2f42682eb0ae07c958ad7e5a9be1ce46b553ae0b6b9249aee2b624f21ac78de35a0ff4f9c08616a605769075a80a8",
    {
      "/usr/lib64/libxml2.so.16.1.4": "libxml2.so.16"
    }
  ],
  "x11-libs/libxshmfence/libxshmfence-1.3.3-1.gpkg.tar": [
    "326ed96fd49c38cafff69a6ca48191fe37c28a58",
    "fe97c3eeef2660ac4c455bd3788c39a06bad58603c9b092dd7076c4a58e70d37d65632e2b9df5fec47285c3ee2dfb919831151cbff10bd7cfa35b674c3220334",
    {
      "/usr/lib64/libxshmfence.so.1.0.0": "libxshmfence.so.1"
    }
  ],
  "llvm-core/llvm/llvm-20.1.8-3.gpkg.tar": [
    "22076a19df26f06845e7c20d9768de2c6622de71",
    "a392efdcc04b8584efd6400613a090f19208281eb99813c3ceade2fd2b0eeef125ab4f84019d19033cb3a18b8f7a447f97179c446deabc17c01f334691e1ef6d",
    {
      "/usr/lib/llvm/20/lib64/libLLVM.so.20.1": "libLLVM.so.20.1"
    }
  ],
  "media-libs/mesa/mesa-25.3.0-3.gpkg.tar": [
    "8bda035959daf0b64e2aa1e19ba8f307e2f1b47a",
    "42a8f0570e18b4682a83eead2406ff25b004ced782105fa9f20322b7ecbfcd49c0884f1f5cc5c616d6ec8f974e4b08cda9edcde3764ceafa0c563101e0e16fed",
    {
      "/usr/lib64/libvulkan_radeon.so": "libvulkan_radeon.so"
    }
  ],
  "dev-util/spirv-tools/spirv-tools-1.4.328.0-1.gpkg.tar": [
    "ae5d5082999c906742bed664a1ffbb59315deff4",
    "ba170767e444758c2b2b21657539a6bd4e56c3e7578a42bf838d86cb97efe9f8c5b3b11a2c9779866b63f8619a5cb04e0bd525440d40511b46edef129fb19f53",
    {
      "/usr/lib64/libSPIRV-Tools.so": "libSPIRV-Tools.so"
    }
  ],
  "sys-apps/systemd/systemd-262-4.gpkg.tar": [
    "c152e9ceec47f0adcaeb5fe19ffac7bca7e636c3",
    "d2af6352ddaedebdc99a719a730bfb974015e030d808f963aeb228868acc7fcb9120ce085038f55ccb2018f7af2cb5e01bbed82937cecb87ef15f557f26e5d7c",
    {
      "/usr/lib64/libudev.so.1.7.15": "libudev.so.1"
    }
  ],
  "dev-util/vulkan-headers/vulkan-headers-1.4.328.0-1.gpkg.tar": [
    "44618c1bf4ddf2b0bf77a6803d2acfc4d46ce846",
    "227993bf93f762e35947cd1709e83d709668cf3eae4bf385284d59fc4c33eab9cbb16aa63b296bef8ff52c596359a1d734cfb2da699575b5a92e28d0f3e47d39",
    {}
  ],
  "media-libs/vulkan-loader/vulkan-loader-1.4.328.0-1.gpkg.tar": [
    "5212189771f7224347368e8e9cc7ca0237c4e9a6",
    "1d56f0c1c492a5ad80f6366f1e0eb9efef25786e878e8285e9d416202cb3a672390c249cd75da6e10c08258a464d81bf2d7b23735056a28058283128c00cfcf6",
    {
      "/usr/lib64/libvulkan.so.1.4.328": "libvulkan.so.1"
    }
  ],
  "dev-libs/wayland/wayland-1.24.0-1.gpkg.tar": [
    "8dfd7036b2b63e05acc0633b622034ebba590c6f",
    "f3356dc25601fee217e026b4ff56d2633da8655237d3de6ce73c03d0d71f08fcd6f02c14d2e5faf337e4f532063d2a73846adfd647305747b57192a75794ded5",
    {
      "/usr/lib64/libwayland-client.so.0.24.0": "libwayland-client.so.0"
    }
  ],
  "x11-libs/xcb-util-keysyms/xcb-util-keysyms-0.4.1-1.gpkg.tar": [
    "d9cf9c9fd06f8194127f68e3e94eaeaa9aab7e5e",
    "858ebff4ad1350fd85976c15458bfa8fe5d99d548478cf9b096846e17c87b359d1ae9e604435ca1584ae90f62b3cded3d587b1163d3898f6173f0a9b3f1f5ace",
    {
      "/usr/lib64/libxcb-keysyms.so.1.0.0": "libxcb-keysyms.so.1"
    }
  ],
  "sys-libs/zlib/zlib-1.3.2-r1-1.gpkg.tar": [
    "3f4804ed21959c4a6362e062aa08dab28b2985d9",
    "ff95172990840f55304742800b4cabe82d7ea101c59e3c2a30c25bda8a22bedfbe98ece08a46125107cd629221d06e3bdabebf7d5cdc7567f6d1567761eb1ff3",
    {
      "/usr/lib64/libz.so.1.3.2": "libz.so.1"
    }
  ],
  "app-arch/zstd/zstd-1.5.7-r1-2.gpkg.tar": [
    "b7dc77eef6205fd9cd61246e1a141cc334eecace",
    "ace9034fb70a2e170abaef6fc91b2da99eb17edf603eff3491a659ce9ac71911e517fd96e2f424adcd9c24487d49b1053779b45f50703855ba7d9850e70bbc18",
    {
      "/usr/lib64/libzstd.so.1.5.7": "libzstd.so.1"
    }
  ]
}
root=Path('/nest/portage/packages/thead-c920')
a=argparse.ArgumentParser()
a.add_argument('--stage',type=Path)
a.add_argument('--full',action='store_true',help='include LLVM in read-only verification')
out=(args:=a.parse_args()).stage
if out:
    out.mkdir(mode=0o700)
    (out/'lib').mkdir()
index=(root/'Packages').read_text().split('\n\n')
rows=[dict(l.split(': ',1) for l in b.splitlines() if ': ' in l) for b in index]
def member(t,m):
    src=t.extractfile(m)
    if src is None:raise ValueError(m.name)
    return src
headers=set()
icd={}
for path,(sha,im,files) in PINS.items():
    f=root/path
    row,=[d for d in rows if d.get('PATH')==path]
    if row['SHA1']!=sha or f.stat().st_size!=int(row['SIZE']) or row['REPO']!='gentoo': raise ValueError(path)
    if path.startswith('llvm-core/') and not (out or args.full):
        print('index only:',path);continue
    with f.open('rb') as stream:
        if hashlib.file_digest(stream,'sha1').hexdigest()!=sha: raise ValueError(path)
    with tarfile.open(f) as t:
        md,body=t.getmembers()[1:3]
        with tarfile.open(fileobj=member(t,md),mode='r|zst') as z:
            hosts=[member(z,m).read().strip() for m in z if m.name=='metadata/CHOST']
            if hosts!=[b'riscv64-unknown-linux-gnu']: raise ValueError(path)
        digest=hashlib.sha512()
        payload=member(t,body)
        while block:=payload.read(1048576):digest.update(block)
        if digest.hexdigest()!=im: raise ValueError(path)
        found=set()
        with tarfile.open(fileobj=member(t,body),mode='r|zst') as z:
            for m in z:
                if not m.isfile() or not m.name.startswith('image/'): continue
                name=m.name[5:]
                if name in files:
                    target='lib/'+files[name];found.add(name)
                    src=member(z,m);elf=src.read(20)
                    if elf[:6]!=b'\x7fELF\x02\x01' or elf[18:]!=b'\xf3\x00':raise ValueError(name)
                    if out:
                        with (out/target).open('xb') as dest:
                            dest.write(elf)
                            # Stream from the same member, without seeking back
                            shutil.copyfileobj(src,dest)
                    continue
                elif path.startswith('dev-util/vulkan-headers/') and name.startswith('/usr/include/') and '..' not in Path(name).parts:
                    target=name[5:];headers.add(target)
                elif name=='/usr/share/vulkan/icd.d/radeon_icd.riscv64.json':
                    icd=json.load(member(z,m));icd['ICD']['library_path']='/opt/vk/lib/libvulkan_radeon.so'
                    if out:(out/'radeon.json').write_text(json.dumps(icd))
                    continue
                else: continue
                if out:
                    (out/target).parent.mkdir(exist_ok=True,parents=True)
                    with (out/target).open('xb') as dest: shutil.copyfileobj(member(z,m),dest)
        if found!=set(files):raise ValueError(set(files)-found)
    print('verified',path)
if not {'include/vulkan/vulkan.hpp','include/vulkan/vulkan.h','include/vk_video/vulkan_video_codecs_common.h'}<=headers or icd['ICD']['api_version']!='1.4.328':raise ValueError('SDK incomplete')
if out:(out/'lib/libvulkan.so').symlink_to('libvulkan.so.1')