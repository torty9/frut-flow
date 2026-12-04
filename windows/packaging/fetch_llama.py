"""Fetch llama.cpp's official Windows build of llama-server into build/llama/.

Pinned to one release and checked against its published SHA-256, so the
installer always ships the binary CI tested. Only llama-server and the DLLs it
loads are kept (the CPU build carries one ggml-cpu-*.dll per CPU generation and
picks the fastest at run time — old and new PCs both work).

The release zip doesn't include the Microsoft C++ runtime it needs. A fresh
Windows may not have it, so the newest msvcp140/vcruntime140 from the build
machine's Visual Studio redistributable folder are copied next to
llama-server.exe (Microsoft's "app-local" deployment). Being newest matters:
llama.cpp built with VS 17.10+ crashes on an older msvcp140.dll.

Run on Windows:  python windows/packaging/fetch_llama.py
"""

from __future__ import annotations

import glob
import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

TAG = "b11669"   # llama.cpp v0.7.0 (2026-10-15)
ZIP = f"llama-{TAG}-bin-win-cpu-x64.zip"
URL = f"https://github.com/ggml-org/llama.cpp/releases/download/{TAG}/{ZIP}"
SHA256 = "37b3efcf962847ca869745fd4ccf7f5e7e8dacfeff9fa3523b4ca8cdc66d632b"
LICENSE_URL = f"https://raw.githubusercontent.com/ggml-org/llama.cpp/{TAG}/LICENSE"

KEEP = ("llama-server.exe", "llama-server-impl.dll", "llama-common.dll", "llama.dll",
        "mtmd.dll", "ggml.dll", "ggml-base.dll", "libomp.dll", "LICENSE-LLVM-OpenMP")
KEEP_PREFIX = ("ggml-cpu-",)
VC_RUNTIME = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")

WINDOWS = Path(__file__).resolve().parents[1]
OUT = WINDOWS / "build" / "llama"
CACHE = WINDOWS / "build" / "cache"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    print(f"downloading {url}", flush=True)
    req = urllib.request.Request(url, headers={"User-Agent": "frutflow-build"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)


def vc_runtime_dir() -> Path | None:
    """The newest x64 C++ runtime folder in the installed Visual Studio."""
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / \
        "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    roots = []
    if vswhere.is_file():
        out = subprocess.run([str(vswhere), "-all", "-products", "*", "-property",
                              "installationPath"], capture_output=True, text=True)
        roots = [Path(p.strip()) for p in out.stdout.splitlines() if p.strip()]
    found = []
    for root in roots:
        for d in glob.glob(str(root / "VC" / "Redist" / "MSVC" / "*" / "x64" /
                               "Microsoft.VC*.CRT")):
            if all((Path(d) / n).is_file() for n in VC_RUNTIME):
                found.append(Path(d))

    def version(p: Path):
        try:
            return tuple(int(x) for x in p.parents[1].name.split("."))
        except ValueError:
            return (0,)
    return max(found, key=version) if found else None


def main() -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    zpath = CACHE / ZIP
    if not zpath.is_file() or sha256(zpath) != SHA256:
        download(URL, zpath)
    got = sha256(zpath)
    if got != SHA256:
        print(f"checksum mismatch for {ZIP}: {got}", file=sys.stderr)
        return 1
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    with zipfile.ZipFile(zpath) as z:
        for name in z.namelist():
            base = os.path.basename(name)
            if base in KEEP or base.startswith(KEEP_PREFIX):
                with z.open(name) as src, open(OUT / base, "wb") as dst:
                    shutil.copyfileobj(src, dst)
    missing = [n for n in KEEP if not (OUT / n).is_file()]
    if missing:
        print(f"missing from the release zip: {missing}", file=sys.stderr)
        return 1
    download(LICENSE_URL, OUT / "LICENSE-llama.cpp.txt")
    if sys.platform == "win32":
        crt = vc_runtime_dir()
        if crt is None:
            print("no Visual Studio C++ runtime found to bundle", file=sys.stderr)
            return 1
        for n in VC_RUNTIME:
            shutil.copy2(crt / n, OUT / n)
        print(f"bundled the C++ runtime from {crt}", flush=True)
    (OUT / "VERSION.txt").write_text(f"llama.cpp {TAG}\n{URL}\nsha256 {SHA256}\n",
                                     encoding="utf-8")
    print(f"llama-server ready in {OUT}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
