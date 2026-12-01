# -*- mode: python ; coding: utf-8 -*-
"""Local Windows bundle. Research assets are supplied locally, never from Git."""
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH)
runtime = Path(sys.base_prefix)
required = [root / "assets" / "mirips_v1_known_articles.csv"] + [
    root / "assets" / "scoring_v1" / name for name in (
        "MIRIPS_SCORE_COHORT_TRACE_EXTENDED146_DEFINITIVE_v1.csv",
        "MIRIPS_EXTENDED146_CONTEXT_LINEAGE_LEDGER_v1.csv",
        "MIRIPS_SCORE_MAIN_EXTENDED146_DEFINITIVE_v1.csv",
        "MIRIPS_SCORE_HIGH_CONFIDENCE_EXTENDED146_DEFINITIVE_v1.csv",
    )
]
from app.mirips_core.reference import GOLDEN_OUTPUTS
required += [root / "assets" / "analysis_v1" / "reference" / name for name in GOLDEN_OUTPUTS]
required += [root / "assets" / "analysis_v1" / "inputs" / name for name in (
    "MIRIPS_SCORE_COHORT_TRACE_EXTENDED146_DEFINITIVE_v1.csv",
    "MIRIPS_EXTENDED146_CONTEXT_LINEAGE_LEDGER_v1.csv",
    "MIRIPS_SCORE_MAIN_BASELINE99_GEO_v1.2.csv", "MIRIPS_SCORE_HIGH_CONFIDENCE_BASELINE99_GEO_v1.2.csv",
    "MIRIPS_HISTORICAL_ROBUSTNESS_REFERENCE_PUBLIC_v1.csv", "frozen_source_hashes.json")]
required += [root / "assets" / "analysis_v1" / "protocol" / name for name in (
    "MIRIPS_SCORE_CONFIG_v1.0.json", "MIRIPS_SCORE_SPEC_v1.0.md", "MIRIPS_EXTENDED146_DEFINITIVE_SCORE_QA_v1.txt")]
missing = [str(path.relative_to(root)) for path in required if not path.is_file()]
if missing:
    raise SystemExit("Faltan datos locales autorizados (ver assets/README.md): " + ", ".join(missing))
datas = [(str(path), str(path.parent.relative_to(root))) for path in required]
datas += [(str(root / "LICENSE"), "."), (str(root / "NOTICE.md"), ".")]
font_folder = root / 'assets' / 'fonts' / 'ibm-plex-sans'
datas += [(str(path), str(path.parent.relative_to(root))) for path in font_folder.iterdir() if path.is_file()]
datas += [(str(runtime / "tcl" / "tcl8.6"), "_tcl_data"), (str(runtime / "tcl" / "tk8.6"), "_tk_data")]
binaries = [(str(runtime / "DLLs" / name), ".") for name in ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll")]
ctk_data, ctk_binaries, ctk_imports = collect_all("customtkinter")
a = Analysis(
    [str(root / "main.py")], pathex=[str(root)],
    binaries=binaries + ctk_binaries, datas=datas + ctk_data,
    hiddenimports=["tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox"] + ctk_imports,
    hookspath=[str(root / "pyinstaller_hooks")],
    runtime_hooks=[str(root / "pyi_rth_mirips_tk.py")],
    excludes=[], noarchive=False, optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MIRIPS v2",
          debug=False, strip=False, upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="MIRIPS v2")
