"""Protected, local storage for optional bibliographic API credentials.

Secrets are encrypted with Windows DPAPI, which ties the encrypted payload to
the Windows account that saved it.  The application never writes a plain-text
API key to disk.
"""

from __future__ import annotations

import ctypes
import json
import os
from ctypes import wintypes
from pathlib import Path

from .api_clients import ApiCredentials


CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _credential_path() -> Path:
    root = Path(os.environ.get("APPDATA", Path.home())) / "MIRIPS Evidence Review"
    return root / "api_credentials.dat"


def _blob_from_bytes(value: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(value)
    blob = _DataBlob(
        len(value),
        ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
    )
    return blob, buffer


def _protect(value: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("Protected credential storage requires Windows.")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    source, source_buffer = _blob_from_bytes(value)
    encrypted = _DataBlob()
    # Keep source_buffer alive until CryptProtectData returns.
    _ = source_buffer
    if not crypt32.CryptProtectData(
        ctypes.byref(source),
        "MIRIPS Evidence Review",
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(encrypted),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(encrypted.pbData, encrypted.cbData)
    finally:
        kernel32.LocalFree(encrypted.pbData)


def _unprotect(value: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("Protected credential storage requires Windows.")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    source, source_buffer = _blob_from_bytes(value)
    decrypted = _DataBlob()
    description = wintypes.LPWSTR()
    _ = source_buffer
    if not crypt32.CryptUnprotectData(
        ctypes.byref(source),
        ctypes.byref(description),
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(decrypted),
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(decrypted.pbData, decrypted.cbData)
    finally:
        if description:
            kernel32.LocalFree(description)
        kernel32.LocalFree(decrypted.pbData)


def save_api_credentials(credentials: ApiCredentials, path: Path | None = None) -> None:
    destination = path or _credential_path()
    payload = json.dumps(
        {
            "ncbi_email": credentials.ncbi_email,
            "ncbi_api_key": credentials.ncbi_api_key,
            "elsevier_api_key": credentials.elsevier_api_key,
            "elsevier_inst_token": credentials.elsevier_inst_token,
            "wos_api_key": credentials.wos_api_key,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    encrypted = _protect(payload)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    temporary.write_bytes(encrypted)
    temporary.replace(destination)


def load_api_credentials(path: Path | None = None) -> ApiCredentials:
    source = path or _credential_path()
    if not source.is_file():
        return ApiCredentials()
    try:
        payload = json.loads(_unprotect(source.read_bytes()).decode("utf-8"))
        if not isinstance(payload, dict):
            return ApiCredentials()
        fields = ApiCredentials.__dataclass_fields__
        return ApiCredentials(
            **{
                key: str(payload.get(key, ""))
                for key in fields
            }
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return ApiCredentials()


def clear_api_credentials(path: Path | None = None) -> None:
    source = path or _credential_path()
    if source.is_file():
        source.unlink()
