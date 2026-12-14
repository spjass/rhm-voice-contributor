"""Local machine preferences. No activity data leaves the device."""
import ctypes
from ctypes import wintypes


class LastInput(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


class Power(ctypes.Structure):
    _fields_ = [("line", wintypes.BYTE), ("flags", wintypes.BYTE), ("percent", wintypes.BYTE),
                ("saver", wintypes.BYTE), ("life", wintypes.DWORD), ("full", wintypes.DWORD)]


def idle():
    info = LastInput(ctypes.sizeof(LastInput), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return False
    return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xFFFFFFFF) >= 300000


def on_ac():
    info = Power()
    return bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(info)) and info.line == 1)


def signal_running():
    """Keep the Windows object alive until this process exits."""
    create = ctypes.windll.kernel32.CreateMutexW
    create.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    create.restype = wintypes.HANDLE
    handle = create(None, False, r"Local\RHM-Aanitalkoot-Active")
    if not handle:
        raise ctypes.WinError()
    return handle
