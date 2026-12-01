"""Point the frozen application at its bundled Tcl/Tk libraries."""

import os
import sys


bundle_root = getattr(sys, "_MEIPASS", "")
if bundle_root:
    tcl_dir = os.path.join(bundle_root, "_tcl_data")
    tk_dir = os.path.join(bundle_root, "_tk_data")
    if os.path.isdir(tcl_dir):
        os.environ["TCL_LIBRARY"] = tcl_dir
    if os.path.isdir(tk_dir):
        os.environ["TK_LIBRARY"] = tk_dir
