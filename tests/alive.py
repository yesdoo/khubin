"""Does this process still run?"""
import os
import sys


def alive(pid: int) -> bool:
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True
    import ctypes                       # there os.kill(pid, 0) would press Ctrl+C in a console
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(k.OpenProcess(0x100000, False, pid))               # SYNCHRONIZE
    try:
        return bool(handle) and k.WaitForSingleObject(handle, 0) == 258         # WAIT_TIMEOUT: it has not ended
    finally:
        k.CloseHandle(handle)
