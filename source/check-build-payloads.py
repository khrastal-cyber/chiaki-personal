"""Fail closed if the canonical workflow differs from readable source."""
import ast
import base64
import re
import zlib
from pathlib import Path

root = Path(__file__).resolve().parents[1]
workflow = root / ".github/workflows/xbox-personal-73.yml"
s = workflow.read_text(encoding="utf-8")
expected = {
    "Apply MSVC VLA compatibility patch": "msvc-vla.patch",
    "Prepare PS5 registration bridge": "registration.py",
    "Prepare native stream reception bridge": "stream.py",
    "Prepare D3D11VA backend and shaders": "gpu.py",
    "Prepare native UWP application": "uwp-app.py",
    "Prepare PS5 pairing interface": "pairing.py",
    "Prepare stream reception interface": "stream-interface.py",
    "Stage native GPU and FFmpeg DLLs": "stage-dlls.py",
    "Verify native MSIX contents": "verify-package.py",
}
seen = set()
for m in re.finditer(r"(?m)^          \$data = @'\n([\s\S]+?)^          '@\n", s):
    start = s.rfind("      - name: ", 0, m.start())
    title = s[start + len("      - name: "):s.index("\n", start)]
    assert title in expected and title not in seen, title
    seen.add(title)
    end = s.find("\n      - ", m.end())
    step = s[start:end if end != -1 else len(s)]
    data = base64.b64decode("".join(m.group(1).split()), validate=True)
    if "gpu-step.zlib" in step:
        data = zlib.decompress(data)
    p = root / "source" / expected[title]
    # Git may check out the historical .patch as CRLF on Windows.
    readable = p.read_bytes()
    if p.suffix == ".patch":
        readable = readable.replace(b"\r\n", b"\n")
    assert data == readable, f"Build payload mismatch: {p.name}"
    if p.suffix == ".py":
        ast.parse(data.decode("utf-8"), filename=p.name)
    print("Verified:", p.name)
assert seen == expected.keys(), "Incorrect build payload set"
assert 'Version="1.0.0.16"' in (root / "source/stream-interface.py").read_text(encoding="utf-8")
assert "identity.get('Version') == '1.0.0.16'" in (root / "source/verify-package.py").read_text(encoding="utf-8")
assert "run-name: Chiaki Lab 1.0 R16 Immediate L2 - Xbox" in s
assert "chiaki-lab-1.0.0.16-run-" in s
for file in ('stream-interface.py','verify-package.py'):
    txt=(root/'source'/file).read_text(encoding='utf-8')
    for token in ('ChiakiXbox.Lab100','Chiaki Lab','256f1b4e-fb99-45b6-96de-7e43ba57574a'):
        assert token in txt, (file,token)
    assert 'ChiakiXbox.AudioLab55' not in txt
assert "github.ref == 'refs/heads/video/lab-1.0-r16-immediate-l2'" in s
assert '--draft --prerelease' in s
print("All 9 actual build payloads and Lab 1.0 version and identity checks passed.")

import hashlib
assert s.index('python source/v20/apply.py') < s.index('Prepare native stream reception bridge') < s.index('python source/v20/verify.py') < s.index('Configure upstream protocol library')
for name, expected in {'apply.py': 'a3c75cec8f0815450afbda5da400dda415332dfff8790af9be03023adef14d9b', 'ecdh.c': '5f9ab300de965ae62ad2b27f18913b49d45ebfbeabb48874d175e793c88433fc', 'ecdh.h': 'de75196588077061d32e045e037fa0cbe032ec032e8dbda4aca8bc476358f854', 'gkcrypt.c': '09b97acd652bdaae789487775d9082c0689b3715e07845ee645ccc34bab45727', 'gkcrypt.h': '59cb3533b0519cf678338b8280c221690845b5dad83720eb072a070f623d0dfe', 'transport.patch': '1b5f43ba791d9f22c81703d4e71b572da53544a734c44a7ab2aec4706777167d', 'verify.py': 'ece771acb4144f0d5114d1f3990a17ee555c0c52d4980b989c4ca413ebf60855'}.items():
    actual=(root / "source" / "v20" / name).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(actual).hexdigest()==expected, name
    print('Verified V20:', name)

import struct
image=(root/"branding/personal-scene.png").read_bytes()
assert image.startswith(b"\x89PNG\r\n\x1a\n") and struct.unpack(">II",image[16:24])==(3840,2160)
for path in ("stream-interface.py","verify-package.py"):
    assert hashlib.sha256(image).hexdigest() in (root/"source"/path).read_text(encoding="utf-8")
ui=ast.literal_eval(ast.parse((root/"source/stream-interface.py").read_text(encoding="utf-8")).body[0].value)
assert "ms-appx:///personal-scene.png" in ui and "DecodePixelWidth=3840" in ui
assert "Version 1.0" in ui and "Chiaki Lab" in ui and "KHRASTAL EDITION" not in ui
assert "hostMenuOpen" not in ui and "ResizeSettingsBody" not in ui
print("PASS Lab 1.0 artwork 3840x2160, name and layout checks")

assert hashlib.sha256((root/'source/gpu.py').read_bytes().replace(b'\r\n',b'\n')).hexdigest()=='c1e6b449d96a8d525e92cc0d845cb98c1b1b1f3a9dbfb28d961f8d1351f165c4'
assert 'chiaki79_' not in ui and 'hud-visible-v1' in ui
native=ast.literal_eval(ast.parse((root/'source/gpu.py').read_text(encoding='utf-8')).body[0].value)
assert 'count!=40' in native and 'detail4=new ulong[40]' in ui
assert 'chiaki_gpu_r4' in native and 'chiaki_gpu_r4' in ui
assert 'Immediate L2 Sync' not in ui and 'hudPage==9?PacingPage4()' in ui
assert 'paceMode>3' in native and 'pacing==2||pacing==4' in native
assert 'DXGI_PRESENT_DO_NOT_WAIT' in native
print('PASS R4 video, page 10 and snapshot contract')

assert 'Immediate L2 Paced' not in ui and 'Immediate L2 Adaptive (F)' not in ui
assert 'pacingChoice.SelectedIndex>=4 && hdmiHz' not in ui
assert 'paced?chain->Present(0,0):chain->Present(immediate?0:1,DXGI_PRESENT_DO_NOT_WAIT)' in native
assert 'output5->WaitForVBlank()' in native and 'MoonImmediate11::catchUp' in native
assert 'video/lab-1.0-r16-immediate-l2' in s and 'ChiakiXbox.Personal100' not in (root/'source/verify-package.py').read_text(encoding="utf-8")

assert ui.count('pacingChoice.Items.Add(')==6 and 'quality-pacing-v1"]<=8?' in ui
assert 'gpu->adaptive8=false' in native and 'paceMode>=6' not in native
assert 'chiaki_gpu_stop8' in native and 'chiaki_gpu_stop8' in ui
assert 'chiaki_uwp_stamp8' in native and 'chiaki_uwp_stamp8' in (root/'source/stream.py').read_text(encoding="utf-8")
print("PASS R16 Lab, interop and fallback checks")

assert 'L2 Adaptive V2 Feedback (F)' not in ui and 'matchedRefresh9' in native and 'sample9(' in native
print("PASS R16 removed modes")

assert 'paceMode>3&&paceMode!=9' in native and 'const bool paced=pacing==9' in native
assert 'pacingChoice.SelectedIndex==4?9:pacingChoice.SelectedIndex' in ui
assert 'gpuStats[64]==9?"Moonlight Immediate"' in ui
assert 'pipe>=12&&pipe<=14?9:' in ui
assert 'refresh4.moonSample(' in native and 'd.BufferCount=5' in native
assert not any(token in ui+native for token in ('gpu_f2cs','gpu_f3ps','F2 / SDR','F3 / SDR','F4 / SDR','opt==2316','opt==4364','opt==6412'))
print("PASS R16 mode, settings and shader cleanup")

assert 'paceMode!=9&&paceMode!=10' in native and 'pacing==9||pacing==10' in native
assert 'if(pacing==10){hr=dx->SetMaximumFrameLatency(2)' in native
assert 'MoonImmediate11::warmup12(pacing,flags,presented.load()>0)' in native
assert ui.count('pacingChoice.SelectedIndex==5?10:')==2 and 'gpuStats[64]==10?"Moonlight L2"' in ui
assert 'quality-pacing-v1"]==10?5:' in ui
print('PASS R16 Immediate L2 and IDR recovery')

assert 'moon11.trim13(epoch.load()' in native and 'moon11.lateWindow13()' in native
print('PASS R16 L2 queue policy present')

assert native.index('primeF14();')<native.index('panel->SetSwapChain(chain.Get())')
assert 'MoonImmediate11::expired14(now14,' in native and 'MoonImmediate11::dispatch14(pacing,' in native
print('PASS R16 F preparation and L2 recovery checks')

assert 'moon11.onEmpty15(qpcNow())' in native and 'second-first<period/2' in native
print('PASS R16 pair guard')

assert 'replaceImmediate16(queued.get())' in native
print('PASS R16 Immediate L2')
