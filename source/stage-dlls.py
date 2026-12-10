
from pathlib import Path
import os,shutil,struct,hashlib
src=Path('build-uwp/lib/Release'); dst=Path('smoke')
assert (src/'chiaki_uwp_gpu.dll').is_file(), 'GPU backend DLL missing'
assert (src/'chiaki_uwp_d3d12_probe.dll').is_file(), 'D3D12 probe DLL missing'
bin_dir=Path(os.environ['VCPKG_INSTALLATION_ROOT'])/'installed/x64-uwp/bin'
# vcpkg's applocal normally stages dependencies. Explicitly include FFmpeg runtime DLLs too.
files={p.name:p for p in src.glob('*.dll')}
for p in bin_dir.glob('*.dll'):
    if p.name.lower().startswith(('avcodec','avutil','swresample','avformat','swscale')): files.setdefault(p.name,p)
assert any(n.lower().startswith('avcodec') for n in files), 'FFmpeg avcodec DLL missing'
assert any(n.lower().startswith('avutil') for n in files), 'FFmpeg avutil DLL missing'
for n,p in sorted(files.items()):
    data=p.read_bytes(); assert data[:2]==b'MZ',n
    off=struct.unpack_from('<I',data,60)[0]; assert data[off:off+4]==b'PE\0\0',n
    assert struct.unpack_from('<H',data,off+4)[0]==0x8664,'Non-x64 DLL: '+n
    if (dst/n).is_file(): assert (dst/n).read_bytes()==data,'Conflicting DLL: '+n
    else: shutil.copy2(p,dst/n)
    print('Staged x64:',n,hashlib.sha256(data).hexdigest())
Path('logs/gpu-dlls.txt').write_text('\n'.join(sorted(files)),encoding='utf-8')
license_file=bin_dir.parent/'share/ffmpeg/copyright'
if license_file.is_file():
    Path('output').mkdir(exist_ok=True)
    shutil.copy2(license_file,'output/FFmpeg-copyright.txt')
