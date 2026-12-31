expected = set(('chiaki_uwp_probe.dll', 'json-c.dll', 'event_core.dll', 'libcurl.dll', 'libssl-3-x64.dll', 'libcrypto-3-x64.dll', 'libz.dll', 'opus.dll'))

from pathlib import Path
import shutil, zipfile, hashlib
expected.update(p.name for p in Path('smoke').glob('*.dll'))
assert 'chiaki_uwp_gpu.dll' in expected
assert 'chiaki_uwp_d3d12_probe.dll' in expected
assert any(n.lower().startswith('avcodec') for n in expected)
assert any(n.lower().startswith('avutil') for n in expected)
import xml.etree.ElementTree as ET
ns = '{http://schemas.microsoft.com/appx/manifest/foundation/windows10}'
import os, io
uploads=[p for p in Path('output').rglob('*') if p.suffix.lower() in ('.appxupload','.msixupload')]
assert len(uploads)==1, uploads
with zipfile.ZipFile(uploads[0]) as upload:
    assert upload.testzip() is None
    entries=[n for n in upload.namelist() if n.lower().endswith(('.appx','.msix'))]
    assert len(entries)==1, entries
    package=io.BytesIO(upload.read(entries[0]))
with zipfile.ZipFile(package) as z:
    files = set(z.namelist())
    assert b'chiaki_gpu_r4\x00' in z.read('chiaki_uwp_gpu.dll'), 'R4 stats entry missing in GPU DLL'
    assert b'chiaki_gpu_stop8\x00' in z.read('chiaki_uwp_gpu.dll'), 'R8 trace stop entry missing'
    assert b'chiaki_uwp_stamp8\x00' in z.read('chiaki_uwp_probe.dll'), 'R8 frame metadata entry missing'
    assert not expected - files, 'Missing packaged DLLs: ' + str(expected - files)
    for name in expected:
        assert hashlib.sha256(z.read(name)).digest() == hashlib.sha256((Path('smoke') / name).read_bytes()).digest(), 'DLL hash mismatch: ' + name
    assert not any(n.lower().endswith(('.pfx','.cer','vcruntime140d.dll','ucrtbased.dll')) for n in files)
    assert {'LICENSE.txt','THIRD-PARTY-NOTICES.md.txt','COPYING.txt','AGPL-3.0-only-OpenSSL.txt.txt'} <= files
    assert 'fidelityfx-notices.txt' in files, 'Missing FidelityFX notices'
    assert b'hevcPlayback' in z.read('AppxManifest.xml'), 'Missing HEVC capability'
    data = z.read('AppxManifest.xml')
    manifest = ET.fromstring(data)
    identity = manifest.find(ns + 'Identity')
    assert identity.get('Version') == os.environ['STORE_VERSION'].strip()
    assert identity.get('Name') == os.environ['STORE_NAME'].strip()
    assert identity.get('Publisher') == os.environ['STORE_PUBLISHER'].strip()
    assert identity.get('ProcessorArchitecture', '').lower() == 'x64'
    assert manifest.find(ns+'Properties/'+ns+'PublisherDisplayName').text==os.environ['STORE_PUBLISHER_DISPLAY'].strip()
    assert manifest.find(ns+'Dependencies/'+ns+'TargetDeviceFamily').get('Name') in ('Windows.Universal','Windows.Xbox')
    assert any(n.lower().endswith('.exe') for n in files)
    deps = manifest.find(ns + 'Dependencies')
    names = {x.get('Name') for x in deps if x.tag == ns + 'PackageDependency'}
    assert 'Microsoft.VCLibs.140.00' in names, 'Retail VC framework dependency missing'
    Path('logs/package-files.txt').write_text('\n'.join(sorted(files)), encoding='utf-8')
    Path('logs/package-manifest.xml').write_bytes(data)
    print('Package dependencies:', sorted(names))
BRAND_ASSETS = {'personal-scene.png': ('branding/personal-scene.png', '9592d2a45ab7d4a4f2a7f0867df2b172d1d2203658b1bcf5457466b68fac5648'), 'chiaki-wordmark.png': ('branding/chiaki-wordmark-87a63b0c401aafab.png', '87a63b0c401aafab9891227f1d9f08a638f98fdf714f6fb7e601ae1167873fb4')}
import hashlib
with zipfile.ZipFile(package) as z:
    for name,(_,sha) in BRAND_ASSETS.items():
        assert name in z.namelist(), 'Missing packaged artwork: '+name
        assert hashlib.sha256(z.read(name)).hexdigest()==sha, 'Packaged artwork checksum mismatch: '+name
print('SUCCESS: Packaged artwork matches frozen SHA-256 hashes.')

uap='{http://schemas.microsoft.com/appx/manifest/uap/windows10}'
assert manifest.find(ns+'Properties/'+ns+'DisplayName').text==os.environ['STORE_DISPLAY'].strip()
visual=manifest.find(ns+'Applications/'+ns+'Application/'+uap+'VisualElements')
assert visual.get('DisplayName')==os.environ['STORE_DISPLAY'].strip()
assert visual.find(uap+'DefaultTile').get('Square71x71Logo').endswith('Square71x71Logo.png')
assert visual.find(uap+'DefaultTile').get('Square310x310Logo').endswith('Square310x310Logo.png')
# Verify every staged resource made it into the single MSIX, including qualified variants.
with zipfile.ZipFile(package) as z, zipfile.ZipFile('personal69-resources/branding/personal-0071/assets.zip') as artwork:
    for name in artwork.namelist():
        assert z.read('Assets/'+name)==artwork.read(name), 'MSIX icon mismatch: '+name
print('SUCCESS: Chiaki Lab manifest and all icon bytes verified.')
