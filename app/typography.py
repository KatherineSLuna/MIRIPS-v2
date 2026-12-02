"""Process-local IBM Plex Sans registration; never installs system fonts.

Unmodified 400/500/600 faces are bundled under the SIL OFL 1.1.
The original font mode exists solely for the requested typography comparison.
"""
from __future__ import annotations
import ctypes
import ctypes.util
import os
import sys
from pathlib import Path

FONT_DIRECTORY = Path(__file__).resolve().parents[1] / 'assets' / 'fonts' / 'ibm-plex-sans'
FACES = {'normal': 'IBM Plex Sans', 'medium': 'IBM Plex Sans Medm', 'bold': 'IBM Plex Sans SmBld'}
FILES = ('IBMPlexSans-Regular.ttf', 'IBMPlexSans-Medium.ttf', 'IBMPlexSans-SemiBold.ttf')
_registered = False
FONT_WARNING = ''

def register_fonts() -> bool:
    global _registered, FONT_WARNING
    if _registered:
        return True
    try:
        paths = [FONT_DIRECTORY / name for name in FILES]
        if not all(p.is_file() for p in paths):
            raise FileNotFoundError('Missing font files.')
        if sys.platform == 'darwin':
            cf = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
            ct = ctypes.CDLL('/System/Library/Frameworks/CoreText.framework/CoreText')
            cf.CFURLCreateFromFileSystemRepresentation.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_bool]
            cf.CFURLCreateFromFileSystemRepresentation.restype = ctypes.c_void_p
            cf.CFRelease.argtypes = [ctypes.c_void_p]
            ct.CTFontManagerRegisterFontsForURL.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
            ct.CTFontManagerRegisterFontsForURL.restype = ctypes.c_bool
            for p in paths:
                raw = os.fsencode(p)
                url = cf.CFURLCreateFromFileSystemRepresentation(None, raw, len(raw), False)
                if not url:
                    raise OSError('Font URL failed.')
                error = ctypes.c_void_p()
                try:
                    if not ct.CTFontManagerRegisterFontsForURL(url, 1, ctypes.byref(error)):
                        # CoreText can report an already registered local face.
                        # Keep this explicit rather than pretending registration succeeded.
                        raise OSError('CoreText font registration failed.')
                finally:
                    cf.CFRelease(url)
                    if error.value:
                        cf.CFRelease(error)
        elif sys.platform.startswith('win'):
            add = ctypes.windll.gdi32.AddFontResourceExW
            add.argtypes = [ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
            add.restype = ctypes.c_int
            for p in paths:
                if not add(str(p), 0x10, None):
                    raise OSError('Windows font registration failed.')
        elif sys.platform.startswith('linux'):
            lib = ctypes.util.find_library('fontconfig')
            if not lib:
                raise OSError('Fontconfig unavailable.')
            fc = ctypes.CDLL(lib)
            fc.FcConfigGetCurrent.restype = ctypes.c_void_p
            fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
            fc.FcConfigAppFontAddFile.restype = ctypes.c_int
            config = fc.FcConfigGetCurrent()
            for p in paths:
                if not fc.FcConfigAppFontAddFile(config, os.fsencode(p)):
                    raise OSError('Fontconfig registration failed.')
        else:
            raise OSError('Local font registration is not implemented on this system.')
        _registered = True
        return True
    except (OSError, AttributeError) as error:
        FONT_WARNING = str(error)
        return False

def family_for(weight: str = 'normal') -> str:
    if os.environ.get('MIRIPS_FONT_MODE') == 'original':
        return 'Segoe UI Variable'
    register_fonts()
    return FACES.get(weight, FACES['normal'])

def configure_default_fonts(ctk) -> None:
    """Cover option-menu lists, dialogs and controls that omit an explicit font."""
    if os.environ.get('MIRIPS_FONT_MODE') == 'original':
        return
    register_fonts()
    config = ctk.ThemeManager.theme.get('CTkFont', {})
    if 'family' in config:
        config['family'] = FACES['normal']
    for spec in config.values():
        if isinstance(spec, dict):
            spec['family'] = FACES['normal']

