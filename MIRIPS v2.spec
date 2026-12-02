# -*- mode: python ; coding: utf-8 -*-
"""Windows application bundle: code, licences and fonts; no research inputs."""
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

root=Path(SPECPATH)
runtime=Path(sys.base_prefix)
font_folder=root/'assets/fonts/ibm-plex-sans'
required=[root/'LICENSE',root/'NOTICE.md',*[font_folder/name for name in
    ('IBMPlexSans-Regular.ttf','IBMPlexSans-Medium.ttf','IBMPlexSans-SemiBold.ttf','LICENSE.txt')]]
missing=[str(path.relative_to(root)) for path in required if not path.is_file()]
if missing:raise SystemExit('Missing public assets: '+', '.join(missing))
datas=[(str(path),str(path.parent.relative_to(root))) for path in required]
datas += [(str(runtime/'tcl/tcl8.6'),'_tcl_data'),(str(runtime/'tcl/tk8.6'),'_tk_data')]
binaries=[(str(runtime/'DLLs'/name),'.') for name in ('_tkinter.pyd','tcl86t.dll','tk86t.dll')]
ctk_data,ctk_binaries,ctk_imports=collect_all('customtkinter')
a=Analysis([str(root/'main.py')],pathex=[str(root)],binaries=binaries+ctk_binaries,
    datas=datas+ctk_data,hiddenimports=['tkinter','tkinter.ttk','tkinter.filedialog','tkinter.messagebox']+ctk_imports,
    hookspath=[str(root/'pyinstaller_hooks')],runtime_hooks=[str(root/'pyi_rth_mirips_tk.py')],
    excludes=[],noarchive=False,optimize=0)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='MIRIPS v2',debug=False,strip=False,upx=False,console=False)
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='MIRIPS v2')
