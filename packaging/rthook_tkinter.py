"""Locate the bundled Tcl/Tk libraries in a frozen Jarvis build."""
from __future__ import annotations

import os
import sys
from pathlib import Path

bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
if str(bundle_root) not in sys.path:
    sys.path.insert(0, str(bundle_root))
tcl_library = bundle_root / "tcl" / "tcl8.6"
tk_library = bundle_root / "tcl" / "tk8.6"
if tcl_library.is_dir():
    os.environ["TCL_LIBRARY"] = str(tcl_library)
if tk_library.is_dir():
    os.environ["TK_LIBRARY"] = str(tk_library)
