"""
Build the release zip:   python tools/build_release.py [version]
-> dist/obs-recording-hud-<version>.zip  (one top-level folder, install.sh marked executable)
"""
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
version = sys.argv[1] if len(sys.argv) > 1 else "dev"
name = f"obs-recording-hud-{version}"
FILES = ["obs_hud.py", "obs_hud.lua", "install.py", "install-windows.bat", "install.sh", "requirements.txt",
         "README.md", "LICENSE", "CHANGELOG.md", "docs/hero.png", "docs/states.png", "docs/switcher.png"]

os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
out = os.path.join(ROOT, "dist", name + ".zip")
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for rel in FILES:
        src = os.path.join(ROOT, rel)
        info = zipfile.ZipInfo(f"{name}/{rel}")
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = (0o755 if rel.endswith(".sh") else 0o644) << 16
        with open(src, "rb") as f:
            data = f.read()
        if rel.endswith((".sh", ".lua", ".py", ".md", ".txt")):          # LF line endings inside the zip
            data = data.replace(b"\r\n", b"\n")
        elif rel.endswith(".bat"):                                         # CRLF for cmd.exe
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        z.writestr(info, data)
print(out, os.path.getsize(out) // 1024, "KB")

