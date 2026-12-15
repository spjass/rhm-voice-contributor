"""Local machine preferences. No activity data leaves the device."""

import ctypes
from ctypes import wintypes


class LastInput(ctypes.Structure):
    """Match the Win32 LASTINPUTINFO layout used by GetLastInputInfo."""

    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


class Power(ctypes.Structure):
    """Match SYSTEM_POWER_STATUS, including the fields after ACLineStatus."""

    _fields_ = [
        ("line", wintypes.BYTE),
        ("flags", wintypes.BYTE),
        ("percent", wintypes.BYTE),
        ("saver", wintypes.BYTE),
        ("life", wintypes.DWORD),
        ("full", wintypes.DWORD),
    ]


def idle():
    """Check for five minutes of inactivity using wrapping 32-bit Windows tick counts."""
    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return False
    return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) >= 300000


def on_ac():
    """Return True only when Windows reports a connected AC supply."""
    info = Power()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(info)) and info.line == 1)


def signal_running():
    """Keep the Windows object alive until this process exits."""
    create = ctypes.windll.kernel32.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    kernel = ctypes.windll.kernel32
    kernel.SetLastError(0)
    handle = create(None, False, r"Local\RHM-Aanitalkoot-Active")
    if kernel.GetLastError() == 183:
        raise SystemExit("Äänitalkoot on jo käynnissä.")
    if not handle:
        raise ctypes.WinError()
    return handle
