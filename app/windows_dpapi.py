"""Encrypt desktop state with the signed-in Windows user's DPAPI credentials."""

import ctypes
import os
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class WindowsDPAPI:
    """Use current-user protection only, with no machine-wide or plaintext fallback."""

    def __init__(self) -> None:
        if os.name != "nt":
            raise ValueError(
                "Windows DPAPI is required for desktop credential storage."
            )
        crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self._protect = crypt.CryptProtectData
        self._unprotect = crypt.CryptUnprotectData
        self._free = kernel.LocalFree
        common = [
            ctypes.POINTER(_Blob),
            wintypes.LPCWSTR,
            ctypes.POINTER(_Blob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(_Blob),
        ]
        self._protect.argtypes = common
        self._unprotect.argtypes = [
            common[0],
            ctypes.POINTER(wintypes.LPWSTR),
            *common[2:],
        ]
        self._protect.restype = self._unprotect.restype = wintypes.BOOL
        self._free.argtypes = [ctypes.c_void_p]
        self._free.restype = ctypes.c_void_p

    def _transform(self, data: bytes, *, encrypt: bool) -> bytes:
        if not data:
            raise ValueError("Empty data cannot be protected.")
        buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        source = _Blob(len(data), buffer)
        result = _Blob()
        operation = self._protect if encrypt else self._unprotect
        try:
            # CRYPTPROTECT_UI_FORBIDDEN = 1; never CRYPTPROTECT_LOCAL_MACHINE.
            if not operation(
                ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)
            ):
                raise OSError("Windows could not protect or unprotect desktop state.")
            return ctypes.string_at(result.pbData, result.cbData)
        finally:
            ctypes.memset(buffer, 0, len(data))
            if result.pbData:
                if not encrypt:
                    ctypes.memset(result.pbData, 0, result.cbData)
                self._free(result.pbData)

    def protect(self, data: bytes) -> bytes:
        return self._transform(data, encrypt=True)

    def unprotect(self, data: bytes) -> bytes:
        return self._transform(data, encrypt=False)
