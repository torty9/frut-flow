# PyInstaller spec for früt Flow for Windows (onedir: a folder the installer
# copies whole — faster to start than onefile, kinder to antivirus scanners,
# and it keeps Qt's DLLs replaceable as the LGPL asks).
#
# Build with packaging/build.py, which also generates version_info.txt and
# places llama-server next to the exe.

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

WIN = Path(SPECPATH).resolve().parent          # windows/
ROOT = WIN.parent                              # repo root
FLOW = ROOT / "frutflow"

hidden = ["flow", "certifi", "frutflow_win.ui.settings", "frutflow_win.ui.history",
          "frutflow_win.ui.transcribe", "frutflow_win.ui.onboarding",
          "frutflow_win.ui.preview"]
# The UI Automation wrapper comtypes generates from UIAutomationCore.dll
# (build.py generates it before this runs).
hidden += collect_submodules("comtypes.gen")

a = Analysis(
    [str(WIN / "packaging" / "launcher.py")],
    pathex=[str(WIN), str(FLOW)],
    binaries=[],
    datas=[
        (str(FLOW / "assets" / "phosphor"), "assets/phosphor"),
        (str(WIN / "data" / "web2.txt.gz"), "data"),
        (str(WIN / "data" / "frutflow.ico"), "data"),
        (str(WIN / "data" / "frutflow-256.png"), "data"),
    ] + collect_data_files("onnx_asr")
    + collect_data_files("certifi")      # its root certificates (flow._web_opener)
    # onnx_asr reads its own version from the package metadata at import
    # ("PackageNotFoundError: onnx-asr" in the frozen app without it);
    # onnxruntime looks its metadata up too, when locating optional DLLs.
    + copy_metadata("onnx-asr") + copy_metadata("onnxruntime"),
    hiddenimports=hidden,
    excludes=[
        # macOS-only imports flow.py makes lazily inside functions Windows never calls
        "AppKit", "Foundation", "Quartz", "Cocoa", "objc", "ApplicationServices",
        "AVFoundation", "mlx", "mlx_lm", "parakeet_mlx", "faster_whisper", "pynput",
        # never used, but pulled in by optional imports
        "tkinter", "matplotlib", "IPython", "pytest", "huggingface_hub", "torch",
        "transformers", "scipy", "pandas",
        "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtPdf",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtMultimedia",
        "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
        "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSql", "PySide6.QtTest",
        "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtBluetooth",
        "PySide6.QtPositioning", "PySide6.QtSerialPort", "PySide6.QtSensors",
    ],
    noarchive=False,
)

# Drop Qt pieces the Widgets app never loads (QML runtime, the software OpenGL
# fallback, translations of Qt's own dialogs we don't show).
_drop = ("opengl32sw.dll", "Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6VirtualKeyboard",
         "qtvirtualkeyboard", "Qt6OpenGL.dll", "d3dcompiler")
a.binaries = [b for b in a.binaries if not any(d in b[0] for d in _drop)]
a.datas = [d for d in a.datas if "PySide6/translations" not in d[0].replace("\\", "/")]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    # UTF-8 mode: flow.py reads its JSON without naming an encoding, which on
    # Windows would otherwise mean the ANSI code page (see platform_bind.py).
    # Spelled exactly like Python's own flag (-X utf8): PyInstaller's
    # bootloader only switches UTF-8 mode on for "X utf8"/"X utf8=1" and
    # silently ignores anything else (it once said "X utf8_mode=1", and the
    # frozen app refused to start).
    [("X utf8", None, "OPTION")],
    exclude_binaries=True,
    name="frutflow",
    console=False,
    icon=str(WIN / "data" / "frutflow.ico"),
    version=str(WIN / "build" / "version_info.txt"),
    uac_admin=False,
    upx=False,
)

coll = COLLECT(exe, a.binaries, a.datas, name="frutflow", upx=False)
