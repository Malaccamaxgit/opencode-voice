"""Read the Windows session lock state without a window or event loop."""

from __future__ import annotations

import struct
import sys
from typing import Any

WTS_CURRENT_SESSION = 0xFFFFFFFF
WTSSessionInfoEx = 25
WTS_SESSIONSTATE_LOCK = 0
WTS_SESSIONSTATE_UNLOCK = 1

_WTS: Any = None


def _wts_api() -> Any:
    global _WTS
    if _WTS is not None:
        return _WTS
    import ctypes
    import ctypes.wintypes as wt

    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
    wts.WTSQuerySessionInformationW.argtypes = [
        wt.HANDLE,
        wt.DWORD,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.POINTER(wt.DWORD),
    ]
    wts.WTSQuerySessionInformationW.restype = wt.BOOL
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    _WTS = wts
    return wts


def _query_session_flags() -> int | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt

        wts = _wts_api()
        buffer = ctypes.c_void_p()
        size = wt.DWORD()
        if not wts.WTSQuerySessionInformationW(
            None,
            WTS_CURRENT_SESSION,
            WTSSessionInfoEx,
            ctypes.byref(buffer),
            ctypes.byref(size),
        ):
            return None
        try:
            raw = ctypes.string_at(buffer.value, size.value)
        finally:
            wts.WTSFreeMemory(buffer)
        if len(raw) < 20:
            return None
        level, _pad, _session_id, _state, flags = struct.unpack_from("<IIIII", raw, 0)
        if level != 1:
            return None
        return int(flags)
    except Exception:
        return None


def lock_state() -> tuple[bool | None, str]:
    """Return (locked, error). On Windows 10 and 11, flag 0 is locked and 1 is unlocked."""
    flags = _query_session_flags()
    if flags is None:
        return None, "Windows session lock state is unavailable"
    if flags == WTS_SESSIONSTATE_LOCK:
        return True, ""
    if flags == WTS_SESSIONSTATE_UNLOCK:
        return False, ""
    return None, f"unexpected Windows session flag {flags}"
