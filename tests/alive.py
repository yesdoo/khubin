"""Does this process still run?"""
import os
import sys


def alive(pid: int, seen: float = 0) -> bool:
    """seen: when it was there for sure (time.time()). Windows soon gives the number of a process that has ended to another one, which began later."""
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True
    import ctypes                       # there os.kill(pid, 0) would press Ctrl+C in a console
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(k.OpenProcess(0x101000, False, pid))               # SYNCHRONIZE, PROCESS_QUERY_LIMITED_INFORMATION
    try:
        if not handle or k.WaitForSingleObject(handle, 0) != 258:               # WAIT_TIMEOUT: it has not ended
            return False
        began, other = ctypes.c_uint64(), ctypes.c_uint64()
        k.GetProcessTimes(handle, ctypes.byref(began), *[ctypes.byref(other)] * 3)
        return not seen or began.value / 1e7 - 11644473600 <= seen              # from 1601 on, in steps of 100 ns
    finally:
        k.CloseHandle(handle)
