"""Build früt Flow for Windows: the app folder and the installer.

    python -X utf8 windows/packaging/build.py            # dist/frutflow + installer
    python -X utf8 windows/packaging/build.py --no-installer

Steps: generate comtypes' UI Automation wrapper, write the exe's version
resource, run PyInstaller, put llama-server (packaging/fetch_llama.py) next to
frutflow.exe, then compile the Inno Setup installer.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

WIN = Path(__file__).resolve().parents[1]
ROOT = WIN.parent
sys.path.insert(0, str(WIN))

from frutflow_win import __version__  # noqa: E402

DIST = WIN / "dist"
BUILD = WIN / "build"

VERSION_INFO = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v0}, {v1}, {v2}, 0), prodvers=({v0}, {v1}, {v2}, 0),
                    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0,
                    date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'früt'),
      StringStruct('FileDescription', 'früt Flow'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', 'frutflow'),
      StringStruct('LegalCopyright', 'MIT License'),
      StringStruct('OriginalFilename', 'frutflow.exe'),
      StringStruct('ProductName', 'früt Flow'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def run(cmd, **kw):
    print("+ " + " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def iscc_path() -> Path | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if not base:
            continue
        for sub in ("Inno Setup 6", r"Programs\Inno Setup 6", "Inno Setup 7"):
            p = Path(base) / sub / "ISCC.exe"
            if p.is_file():
                return p
    found = shutil.which("iscc")
    return Path(found) if found else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-installer", action="store_true")
    args = ap.parse_args()
    BUILD.mkdir(exist_ok=True)

    # 1. comtypes' UIAutomationClient wrapper, so the frozen app never has to
    #    generate code at run time.
    run([sys.executable, "-c",
         "import comtypes.client as c; c.GetModule('UIAutomationCore.dll'); "
         "import comtypes.gen.UIAutomationClient; print('comtypes UIA wrapper ok')"])

    # 2. version resource (Task Manager and our own app detection show it)
    v = [int(x) for x in (__version__.split(".") + ["0", "0"])[:3]]
    (BUILD / "version_info.txt").write_text(
        VERSION_INFO.format(v0=v[0], v1=v[1], v2=v[2], version=__version__),
        encoding="utf-8")

    # 3. llama-server
    if not (BUILD / "llama" / "llama-server.exe").is_file():
        run([sys.executable, str(WIN / "packaging" / "fetch_llama.py")])

    # 4. PyInstaller
    run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
         "--distpath", str(DIST), "--workpath", str(BUILD / "pyinstaller"),
         str(WIN / "packaging" / "frutflow.spec")])
    app_dir = DIST / "frutflow"
    shutil.copytree(BUILD / "llama", app_dir / "llama", dirs_exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", app_dir / "LICENSE.txt")
    shutil.copy2(WIN / "packaging" / "THIRD-PARTY-NOTICES.txt", app_dir)
    size = sum(f.stat().st_size for f in app_dir.rglob("*") if f.is_file())
    print(f"app folder: {app_dir} ({size / 1e6:.0f} MB)", flush=True)

    # 5. installer
    if not args.no_installer:
        iscc = iscc_path()
        if iscc is None:
            print("Inno Setup (ISCC.exe) not found", file=sys.stderr)
            return 1
        run([iscc, f"/DAppVersion={__version__}", f"/DSourceDir={app_dir}",
             f"/DOutputDir={DIST}", str(WIN / "packaging" / "installer.iss")])
    return 0


if __name__ == "__main__":
    sys.exit(main())
