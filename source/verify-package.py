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
packages = [p for p in Path('output').rglob('*') if p.suffix.lower() in ('.msix', '.appx') and not {'Dependencies', 'TelemetryDependencies'}.intersection(p.parts)]
assert len(packages) == 1, packages
package = packages[0]
with zipfile.ZipFile(package) as z:
    files = set(z.namelist())
    assert b'chiaki_edge_stats' in z.read('chiaki_uwp_gpu.dll')
    assert all(symbol in z.read('chiaki_uwp_probe.dll') for symbol in (b'chiaki_edge_config',b'chiaki_edge_request'))
    assert b'chiaki_gpu_r4\x00' in z.read('chiaki_uwp_gpu.dll'), 'R4 stats entry missing in GPU DLL'
    assert b'chiaki_gpu_stop8\x00' in z.read('chiaki_uwp_gpu.dll'), 'R8 trace stop entry missing'
    assert b'chiaki_uwp_stamp8\x00' in z.read('chiaki_uwp_probe.dll'), 'R8 frame metadata entry missing'
    assert not expected - files, 'Missing packaged DLLs: ' + str(expected - files)
    for name in expected:
        assert hashlib.sha256(z.read(name)).digest() == hashlib.sha256((Path('smoke') / name).read_bytes()).digest(), 'DLL hash mismatch: ' + name
    assert 'AppxSignature.p7x' in files, 'Missing package signature'
    assert 'fidelityfx-notices.txt' in files, 'Missing FidelityFX notices'
    assert b'hevcPlayback' in z.read('AppxManifest.xml'), 'Missing HDR capability'
    data = z.read('AppxManifest.xml')
    manifest = ET.fromstring(data)
    identity = manifest.find(ns + 'Identity')
    assert identity.get('Version') == '1.0.0.20'
    assert identity.get('Name') == 'ChiakiXbox.Edge100'
    assert identity.get('Publisher') == 'CN=ChiakiXboxDev'
    assert identity.get('ProcessorArchitecture', '').lower() == 'x64'
    phone=manifest.find('{http://schemas.microsoft.com/appx/2014/phone/manifest}PhoneIdentity')
    assert phone is not None and phone.get('PhoneProductId','').lower()=='1be2cae1-2c3d-40a9-ac6c-b6399396705b'
    deps = manifest.find(ns + 'Dependencies')
    names = {x.get('Name') for x in deps if x.tag == ns + 'PackageDependency'}
    assert 'Microsoft.VCLibs.140.00' in names, 'Retail VC framework dependency missing'
    Path('logs/package-files.txt').write_text('\n'.join(sorted(files)), encoding='utf-8')
    Path('logs/package-manifest.xml').write_bytes(data)
    print('Package dependencies:', sorted(names))
framework = Path(Path('logs/retail-framework-path.txt').read_text(encoding='utf-8'))
destination = package.parent / 'Dependencies' / 'x64'
destination.mkdir(parents=True, exist_ok=True)
shutil.copy2(framework, destination / framework.name)
print('SUCCESS: All staged native DLLs present with matching hashes.')
print('SUCCESS: MSIX version, architecture and signature presence checked.')
print('SUCCESS: Retail VC framework included.')
print('Package:', package)

BRAND_ASSETS = {'personal-scene.png': ('branding/personal-scene.png', '9592d2a45ab7d4a4f2a7f0867df2b172d1d2203658b1bcf5457466b68fac5648'), 'chiaki-wordmark.png': ('branding/chiaki-wordmark-87a63b0c401aafab.png', '87a63b0c401aafab9891227f1d9f08a638f98fdf714f6fb7e601ae1167873fb4')}
import hashlib
with zipfile.ZipFile(package) as z:
    for name,(_,sha) in BRAND_ASSETS.items():
        assert name in z.namelist(), 'Missing packaged artwork: '+name
        assert hashlib.sha256(z.read(name)).hexdigest()==sha, 'Packaged artwork checksum mismatch: '+name
print('SUCCESS: Packaged artwork matches frozen SHA-256 hashes.')

uap='{http://schemas.microsoft.com/appx/manifest/uap/windows10}'
assert manifest.find(ns+'Properties/'+ns+'DisplayName').text=='Chiaki Edge'
visual=manifest.find(ns+'Applications/'+ns+'Application/'+uap+'VisualElements')
assert visual.get('DisplayName')=='Chiaki Edge'
assert visual.find(uap+'DefaultTile').get('Square71x71Logo').endswith('Square71x71Logo.png')
assert visual.find(uap+'DefaultTile').get('Square310x310Logo').endswith('Square310x310Logo.png')
# Verify every staged resource made it into the single MSIX, including qualified variants.
with zipfile.ZipFile(package) as z, zipfile.ZipFile('personal69-resources/branding/personal-0071/assets.zip') as artwork:
    for name in artwork.namelist():
        assert z.read('Assets/'+name)==artwork.read(name), 'MSIX icon mismatch: '+name
print('SUCCESS: Chiaki Edge manifest and all icon bytes verified.')
