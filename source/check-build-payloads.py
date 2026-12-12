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
assert 'Version="0.0.77.0"' in (root / "source/stream-interface.py").read_text()
assert "identity.get('Version') == '0.0.77.0'" in (root / "source/verify-package.py").read_text()
assert "run-name: Chiaki Video Lab v0.0.77 Latency Lab" in s
assert "chiaki-video-lab-0.0.77.0-run-" in s
for file in ('stream-interface.py','verify-package.py'):
    txt=(root/'source'/file).read_text(encoding='utf-8')
    for token in ('ChiakiXbox.VideoLab77','Chiaki Video Lab','82697671-5ce4-4ba0-9885-03861382ab22'):
        assert token in txt, (file,token)
    assert 'ChiakiXbox.AudioLab55' not in txt
assert "github.ref == 'refs/heads/video/0077-latency-lab'" in s
assert '--draft --prerelease' in s
print("All 9 actual build payloads and 0077 version and identity checks passed.")
