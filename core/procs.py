"""Is the process that wrote a pid file still running?"""
from __future__ import annotations

import ctypes
import os

ERROR_INVALID_PARAMETER = 87  # OpenProcess: no such pid
STILL_ACTIVE = 259
QUERY_LIMITED = 0x1000
CLOCK_SLACK = 60  # seconds: the system clock gets corrected now and then


def alive(pid: int, by: float | None = None) -> bool:
    """True while `pid` runs. With `by` (epoch seconds), a process that started after that moment
    doesn't count: the pid was reused. When in doubt (no access to it), True."""
    if pid <= 0:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass
        return True
    # not os.kill(pid, 0): on Windows that ends the process
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes, k.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    k.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
    k.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 4
    k.CloseHandle.argtypes = [w.HANDLE]
    handle = k.OpenProcess(QUERY_LIMITED, False, pid)
    if not handle:
        return ctypes.get_last_error() != ERROR_INVALID_PARAMETER
    try:
        code = w.DWORD()
        if k.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != STILL_ACTIVE:
            return False  # ended, but something still holds a handle to it
        times = [w.FILETIME() for _ in range(4)]
        if by is not None and k.GetProcessTimes(handle, *map(ctypes.byref, times)):
            started = ((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) / 1e7 - 11644473600
            return started <= by + CLOCK_SLACK
        return True
    finally:
        k.CloseHandle(handle)
