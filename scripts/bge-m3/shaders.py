from pathlib import Path
import hashlib,tarfile,shutil
root=Path('/nest/portage/packages/thead-c920')
rows=[dict(l.split(': ',1) for l in b.splitlines() if ': ' in l) for b in (root/'Packages').read_text().split('\n\n')]
for rel in ['media-libs/shaderc/shaderc-2025.4-2','dev-util/glslang/glslang-1.4.328.0-r1-1','dev-util/spirv-tools/spirv-tools-1.4.328.0-1']:
 p=rel+'.gpkg.tar'; f=root/p
 row,=[d for d in rows if d.get('PATH')==p]
 with f.open('rb') as src: assert hashlib.file_digest(src,'sha1').hexdigest()==row['SHA1'] and row['REPO']=='gentoo' and f.stat().st_size==int(row['SIZE'])
 print(p,row['SHA1'])
 with tarfile.open(f) as t:
  md,body=t.getmembers()[1:3]
  with tarfile.open(fileobj=t.extractfile(md),mode='r|zst') as z: assert [z.extractfile(m).read().strip() for m in z if m.name=='metadata/CHOST']==[b'riscv64-unknown-linux-gnu']
  with tarfile.open(fileobj=t.extractfile(body),mode='r|zst') as z:
   for m in z:
    if not m.isfile():continue
    n=Path(m.name).name
    if m.name.startswith('image/usr/include/shaderc/'): dest=Path('vk/include/shaderc')/n
    elif m.name.startswith('image/usr/lib64/') and n.split('.so')[0] in ('libshaderc_shared','libSPIRV-Tools','libSPIRV-Tools-opt','libglslang') and '.so' in n:dest=Path('vk/lib')/('libglslang.so.16' if n.startswith('libglslang') else n)
    else:continue
    dest.parent.mkdir(exist_ok=True); print(dest)
    with dest.open('wb') as out:shutil.copyfileobj(z.extractfile(m),out)