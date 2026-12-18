"""Secure credential protection using Windows DPAPI (PySide6-free).

API keys entered by the user are encrypted via Windows ``CryptProtectData``
before being persisted in SQLite. Plaintext keys are never written to logs,
UI metadata, or database columns when DPAPI is active.
"""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import sys
from typing import Callable

_DPAPI_PREFIX = "dpapi:"
_ENTROPY_BYTES = b"PersonalAI-AIConnection-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class SecretStorageError(Exception):
    """Raised when encrypting or decrypting a stored secret fails."""


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _dpapi_protect(plaintext_bytes: bytes) -> bytes:
    if sys.platform != "win32":
        raise SecretStorageError("Windows DPAPI is only available on Windows.")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_buf = ctypes.create_string_buffer(plaintext_bytes, len(plaintext_bytes))
    in_blob = _DATA_BLOB(
        len(plaintext_bytes),
        ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_ubyte)),
    )
    entropy_buf = ctypes.create_string_buffer(_ENTROPY_BYTES, len(_ENTROPY_BYTES))
    entropy_blob = _DATA_BLOB(
        len(_ENTROPY_BYTES),
        ctypes.cast(entropy_buf, ctypes.POINTER(ctypes.c_ubyte)),
    )
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.GetLastError()
        raise SecretStorageError(f"CryptProtectData failed (Win32 error {err}).")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(cipher_bytes: bytes) -> bytes:
    if sys.platform != "win32":
        raise SecretStorageError("Windows DPAPI is only available on Windows.")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    in_buf = ctypes.create_string_buffer(cipher_bytes, len(cipher_bytes))
    in_blob = _DATA_BLOB(
        len(cipher_bytes),
        ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_ubyte)),
    )
    entropy_buf = ctypes.create_string_buffer(_ENTROPY_BYTES, len(_ENTROPY_BYTES))
    entropy_blob = _DATA_BLOB(
        len(_ENTROPY_BYTES),
        ctypes.cast(entropy_buf, ctypes.POINTER(ctypes.c_ubyte)),
    )
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(entropy_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        err = ctypes.GetLastError()
        raise SecretStorageError(f"CryptUnprotectData failed (Win32 error {err}).")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


class SecretProtector:
    """Encrypts and decrypts API keys for local persistence."""

    def __init__(
        self,
        *,
        protect_fn: Callable[[bytes], bytes] | None = None,
        unprotect_fn: Callable[[bytes], bytes] | None = None,
    ) -> None:
        self._protect_fn = protect_fn or _dpapi_protect
        self._unprotect_fn = unprotect_fn or _dpapi_unprotect

    def protect(self, plaintext: str) -> str:
        """Encrypt ``plaintext`` and return an ASCII ``dpapi:<base64>`` token."""
        secret = (plaintext or "").strip()
        if not secret:
            return ""
        cipher = self._protect_fn(secret.encode("utf-8"))
        encoded = base64.b64encode(cipher).decode("ascii")
        return f"{_DPAPI_PREFIX}{encoded}"

    def unprotect(self, token: str) -> str:
        """Decrypt a stored ``dpapi:<base64>`` token back into plaintext."""
        raw = (token or "").strip()
        if not raw:
            return ""
        if not raw.startswith(_DPAPI_PREFIX):
            raise SecretStorageError("Stored credential is not in a protected format.")
        payload = raw[len(_DPAPI_PREFIX) :]
        try:
            cipher = base64.b64decode(payload.encode("ascii"), validate=True)
        except Exception as exc:
            raise SecretStorageError("Stored credential encoding is invalid.") from exc
        plain_bytes = self._unprotect_fn(cipher)
        try:
            return plain_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SecretStorageError("Stored credential could not be decoded.") from exc


def is_protected_secret(token: str) -> bool:
    """Return True if ``token`` holds a non-empty protected secret."""
    return bool(token and str(token).strip().startswith(_DPAPI_PREFIX))


def mask_secret(secret: str) -> str:
    """Return a display-safe masked representation without leaking key content."""
    cleaned = (secret or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 6:
        return "••••"
    return f"••••{cleaned[-4:]}"
