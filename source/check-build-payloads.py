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
assert 'Version="0.0.78.1"' in (root / "source/stream-interface.py").read_text()
assert "identity.get('Version') == '0.0.78.1'" in (root / "source/verify-package.py").read_text()
assert "run-name: Chiaki Bitrate Lab 78 - V12 + V20 ABCD" in s
assert "chiaki-video-lab-0.0.78.1-run-" in s
for file in ('stream-interface.py','verify-package.py'):
    txt=(root/'source'/file).read_text(encoding='utf-8')
    for token in ('ChiakiXbox.VideoLab78','Chiaki Bitrate Lab 78','fc69abe4-58f9-47e1-b96d-8be69b613174'):
        assert token in txt, (file,token)
    assert 'ChiakiXbox.AudioLab55' not in txt
assert "github.ref == 'refs/heads/video/0078-abcd-lab'" in s
assert '--draft --prerelease' in s
print("All 9 actual build payloads and 0078 version and identity checks passed.")

import hashlib
assert s.index('python source/v20/apply.py') < s.index('Prepare native stream reception bridge') < s.index('python source/v20/verify.py') < s.index('Configure upstream protocol library')
for name, expected in {'apply.py': 'a3c75cec8f0815450afbda5da400dda415332dfff8790af9be03023adef14d9b', 'ecdh.c': '5f9ab300de965ae62ad2b27f18913b49d45ebfbeabb48874d175e793c88433fc', 'ecdh.h': 'de75196588077061d32e045e037fa0cbe032ec032e8dbda4aca8bc476358f854', 'gkcrypt.c': '09b97acd652bdaae789487775d9082c0689b3715e07845ee645ccc34bab45727', 'gkcrypt.h': '59cb3533b0519cf678338b8280c221690845b5dad83720eb072a070f623d0dfe', 'transport.patch': '1b5f43ba791d9f22c81703d4e71b572da53544a734c44a7ab2aec4706777167d', 'verify.py': 'ea025c70841e6df3f1510292ee0cbb7c28406b30ca2252c34481abc5c63a38f1'}.items():
    actual=(root / "source" / "v20" / name).read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(actual).hexdigest()==expected, name
    print('Verified V20:', name)
