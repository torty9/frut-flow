"""früt Flow for Windows.

The dictation pipeline lives in frutflow/flow.py, shared with the macOS build;
this package is the Windows layer around it. From a source checkout, flow.py is
found next door (../../frutflow); in the installed app PyInstaller bundles it.
"""

import sys
from pathlib import Path

__version__ = "0.1.0"

if not getattr(sys, "frozen", False):
    _flow_dir = str(Path(__file__).resolve().parents[2] / "frutflow")
    if _flow_dir not in sys.path:
        sys.path.insert(0, _flow_dir)
