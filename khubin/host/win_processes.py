"""Processes of Windows: helpers that end with us, whatever becomes of us, how old we are, and the wishes of Windows that we leave.

Each process of Khubin that starts helpers has a job object, and only its own handle to it. Windows closes that together with the process, also
when it crashes, and then it ends whoever is in the job. The helpers go in by themselves, first thing (`join`, called by host.prepare). What
they start in their turn is not in it: a program that was opened for the person has to stay when Khubin leaves.
"""
from __future__ import annotations

import ctypes as C
import os
import secrets
import signal
import sys
import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .win_api import FUNCTION, MSG, WNDCLASSEXW, WNDPROC, Api, error

if TYPE_CHECKING:               # see unix.py
    import asyncio

JOB = "KHUBIN_JOB"                                  # tells a helper which job it belongs to
KILL_ON_JOB_CLOSE, SILENT_BREAKAWAY_OK, BREAKAWAY_OK, EXTENDED_LIMITS, ASSIGN = 0x2000, 0x1000, 0x800, 9, 1
SNAP_PROCESS, TERMINATE, QUERY = 2, 1, 0x1000
CTRL_CLOSE, WM_ENDSESSION, WM_CLOSE = 2, 0x16, 0x10
LAST_WORDS = 4.0                                    # seconds: Windows ends us 5 s after it has told us that it is over
SECONDS_1601 = 11_644_473_600                       # Windows counts from there

k = Api("""
kernel32  CreateJobObjectW h ps
kernel32  OpenJobObjectW h ubs
kernel32  SetInformationJobObject b hipu
kernel32  AssignProcessToJobObject b hh
kernel32  CreateToolhelp32Snapshot h uu
kernel32  Process32FirstW b hp
kernel32  Process32NextW b hp
kernel32  OpenProcess h ubu
kernel32  TerminateProcess b hu
kernel32  GetProcessTimes b hpppp
kernel32  CloseHandle b h
kernel32  SetConsoleCtrlHandler b pb
kernel32  GetModuleHandleW h s
user32    RegisterClassExW n p
user32    CreateWindowExW h ussuiiiihhhp
user32    DefWindowProcW l huwl
user32    GetMessageW b phuu
user32    DispatchMessageW l p
""")
CTRL_HANDLER = FUNCTION(C.c_int32, C.c_uint32)


class LIMITS(C.Structure):                          # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; the second line is IO_COUNTERS
    _fields_ = [("PerProcessUserTimeLimit", C.c_int64), ("PerJobUserTimeLimit", C.c_int64), ("LimitFlags", C.c_uint32), ("MinimumWorkingSetSize", C.c_size_t),
                ("MaximumWorkingSetSize", C.c_size_t), ("ActiveProcessLimit", C.c_uint32), ("Affinity", C.c_size_t), ("PriorityClass", C.c_uint32),
                ("SchedulingClass", C.c_uint32), ("IoInfo", C.c_uint64 * 6),
                ("ProcessMemoryLimit", C.c_size_t), ("JobMemoryLimit", C.c_size_t), ("PeakProcessMemoryUsed", C.c_size_t), ("PeakJobMemoryUsed", C.c_size_t)]


class PROCESSENTRY32W(C.Structure):                 # the name as numbers, because a wchar_t has another size elsewhere
    _fields_ = [("dwSize", C.c_uint32), ("cntUsage", C.c_uint32), ("th32ProcessID", C.c_uint32), ("th32DefaultHeapID", C.c_size_t), ("th32ModuleID", C.c_uint32),
                ("cntThreads", C.c_uint32), ("th32ParentProcessID", C.c_uint32), ("pcPriClassBase", C.c_int32), ("dwFlags", C.c_uint32), ("szExeFile", C.c_uint16 * 260)]


# ---------------------------------------------------------------- helpers


_job = ""                                           # the name of ours, once somebody was started


def job() -> str:
    global _job
    if not _job:
        name = f"Local\\khubin-{os.getpid()}-{secrets.token_hex(8)}"
        handle = k.CreateJobObjectW(None, name)     # never closed: that is what Windows does when we have ended
        limits = LIMITS(LimitFlags=KILL_ON_JOB_CLOSE | SILENT_BREAKAWAY_OK | BREAKAWAY_OK)
        if not handle or not k.SetInformationJobObject(handle, EXTENDED_LIMITS, C.byref(limits), C.sizeof(limits)):
            raise error("no job object")
        _job = name
    return _job


def expect_helper() -> None:
    """The next process that we start may be one of our helpers. Any other program does not know what this means."""
    os.environ[JOB] = job()


def join() -> None:
    """A helper says that it belongs to whoever has started it. A `khubin` that somebody types in a terminal is none, although it may have
    inherited the name of the job, if we have opened that terminal."""
    name = os.environ.pop(JOB, "")
    if not name or not any(word.startswith("khubin.") for word in sys.orig_argv):
        return
    if handle := k.OpenJobObjectW(ASSIGN, False, name):
        k.AssignProcessToJobObject(handle, -1)      # when it is refused: we still leave as soon as our input ends
        k.CloseHandle(handle)


def _all() -> list[tuple[int, int, str]]:
    """(process, the one that has started it, name of its file)"""
    snapshot, entry, out = k.CreateToolhelp32Snapshot(SNAP_PROCESS, 0), PROCESSENTRY32W(dwSize=C.sizeof(PROCESSENTRY32W)), []
    more = k.Process32FirstW(snapshot, C.byref(entry))
    while more:
        out.append((entry.th32ProcessID, entry.th32ParentProcessID, bytes(entry.szExeFile).decode("utf-16-le").split("\0")[0].lower()))
        more = k.Process32NextW(snapshot, C.byref(entry))
    k.CloseHandle(snapshot)
    return out


def _born(handle: int) -> int:
    """When a process has begun, in 100 ns since 1601."""
    times = (C.c_uint64 * 4)()
    good = k.GetProcessTimes(handle, *(C.addressof(times) + 8 * i for i in range(4)))
    return times[0] if good else 0


def _ours() -> set[str]:
    """What our helpers are called, and the browser that shows our pages."""
    return {os.path.basename(p).lower() for p in (sys.executable, getattr(sys, "_base_executable", None) or sys.executable)} | {"msedgewebview2.exe"}


def kill_tree(process: Any) -> None:
    """It, and what it has started for itself. Programs that it has opened for the person are left alone: there may be work in them."""
    everybody, ours = _all(), _ours()

    def end(pid: int, after: int) -> None:
        if not (handle := k.OpenProcess(TERMINATE | QUERY, False, pid)):
            born = after                            # it has ended already, and only its own children are left
        elif (born := _born(handle)) < after:       # Windows gives the numbers of the dead to others: this one is too old to be a child
            k.CloseHandle(handle)
            return
        else:
            k.TerminateProcess(handle, 1)
            k.CloseHandle(handle)
        for child, parent, name in everybody:
            if parent == pid and child != pid and name in ours:
                end(child, born)

    end(process.pid, 0)


def age() -> float:
    return round(time.time() + SECONDS_1601 - _born(-1) / 1e7, 2)


# ---------------------------------------------------------------- when we have to leave


_kept: list[Any] = []                               # Windows has only the addresses of these


def on_end(loop: asyncio.AbstractEventLoop, f: Callable[[], Any]) -> None:
    def leave(*_: Any) -> None:
        try:
            loop.call_soon_threadsafe(f)
        except RuntimeError:                        # the loop has ended already, and we with it
            pass

    for name in ("SIGINT", "SIGBREAK"):             # Ctrl+C and Ctrl+Break. asyncio wakes up for them
        signal.signal(getattr(signal, name), leave)

    @CTRL_HANDLER
    def on_console(what: int) -> int:
        """Somebody closes the window of the terminal. As soon as this returns, Windows ends us."""
        if what < CTRL_CLOSE:
            return False                            # what Python does with these two is right
        leave()
        time.sleep(LAST_WORDS)
        return True

    _kept.append(on_console)
    k.SetConsoleCtrlHandler(on_console, True)
    threading.Thread(target=_hear_the_end, args=(leave,), name="end of the session", daemon=True).start()


def _hear_the_end(leave: Callable[[], None]) -> None:
    """Logout, shutdown, and an installer that wants to replace our files: a program without a console only hears of it in a window. This one is
    never shown."""
    @WNDPROC
    def procedure(window: int, message: int, wide: int, long: int) -> int:
        if message == WM_CLOSE or message == WM_ENDSESSION and wide:
            leave()
            if message == WM_ENDSESSION:
                time.sleep(LAST_WORDS)              # as soon as this returns, Windows may end us
            return 0
        return k.DefWindowProcW(window, message, wide, long)

    here = k.GetModuleHandleW(None)
    kind = WNDCLASSEXW(cbSize=C.sizeof(WNDCLASSEXW), lpfnWndProc=procedure, hInstance=here, lpszClassName="KhubinCore")
    _kept.append(kind)
    if not k.RegisterClassExW(C.byref(kind)) or not k.CreateWindowExW(0x80, "KhubinCore", "Khubin", 0x80000000, 0, 0, 0, 0, None, None, here, None):
        return
    m = MSG()
    while k.GetMessageW(C.byref(m), None, 0, 0) > 0:
        k.DispatchMessageW(C.byref(m))
