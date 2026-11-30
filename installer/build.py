"""Build on Windows x64 with Python 3.12; end users need neither Python nor Git."""
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
build = Path(sys.argv[1]).resolve()
build.mkdir(parents=True, exist_ok=True)
payload = build / "payload"
if payload.exists():
    raise SystemExit("Use a new empty build directory.")
payload.mkdir()
runtime = payload / "runtime"
runtime.mkdir()
archive = build / "python-3.12.10-embed-amd64.zip"
url = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
if not archive.exists():
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=90) as response:
        archive.write_bytes(response.read())
digest = hashlib.sha256(archive.read_bytes()).hexdigest()
if digest != "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3":
    raise SystemExit("Python archive checksum mismatch")
print("Python archive SHA256:", digest, flush=True)
with zipfile.ZipFile(archive) as bundle:
    bundle.extractall(runtime)
(runtime / "python312._pth").write_text("python312.zip\n.\nLib/site-packages\n../plugin\nimport site\n", encoding="ascii")
lock = SOURCE / "installer/requirements-windows.lock"
subprocess.run([sys.executable, "-m", "pip", "install", "--ignore-installed", "--only-binary=:all:", "--no-compile", "--target", str(runtime / "Lib/site-packages"), "-r", str(lock if lock.exists() else SOURCE / "requirements.txt")], check=True)
if not lock.exists():
    distributions = importlib.metadata.distributions(path=[str(runtime / "Lib/site-packages")])
    lock.write_text("\n".join(sorted(d.metadata["Name"] + "==" + d.version for d in distributions)) + "\n", encoding="utf-8")
plugin = payload / "plugin"
plugin.mkdir()
for name in ["core.py", "server.py", "hook.py", "installer_backend.py", "install_location.py", "LICENSE", "PRIVACY.md", "README.md", "CHANGELOG.md", "mcp.json", ".mcp.json", ".codex-plugin", "hooks", "skills", "assets", "tests"]:
    src = SOURCE / name
    if src.is_dir():
        shutil.copytree(src, plugin / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    else:
        shutil.copy2(src, plugin / name)
files = {p.relative_to(payload).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in payload.rglob("*") if p.is_file()}
(payload / "payload-manifest.json").write_text(json.dumps({"files": files}, sort_keys=True), encoding="utf-8")
zip_path = build / "payload.zip"
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as target:
    for p in payload.rglob("*"):
        if p.is_file():
            target.write(p, p.relative_to(payload).as_posix())
exe = build / "ResponseTuner-Setup.exe"
csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
subprocess.run([str(csc), "/nologo", "/target:winexe", "/platform:x64", "/optimize+", "/out:" + str(exe), "/resource:" + str(zip_path) + ",payload.zip", "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll", "/reference:System.IO.Compression.dll", "/reference:System.IO.Compression.FileSystem.dll", str(SOURCE / "installer/Setup.cs")], check=True)
(build / "SHA256SUMS.txt").write_text(hashlib.sha256(exe.read_bytes()).hexdigest() + "  " + exe.name + "\n", encoding="ascii")
print(json.dumps({"exe": str(exe), "bytes": exe.stat().st_size}), flush=True)
