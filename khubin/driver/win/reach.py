"""What is out of our reach: windows with more rights than ours, the lock screen, a question of Windows (UAC), a session without a screen.

SendInput does not tell. For a window that runs as administrator Windows says "taken" and throws the events away, all of them,
also those of the mouse, for as long as such a window is in front. So it is asked beforehand.

A part of an ordinary window may be out of reach as well: the screen of a virtual machine in VMware Workstation 26 belongs to a
process that runs as System.
"""
from __future__ import annotations

import ctypes as C
import math
import time
from functools import cache

from .api import (BOOL, DWORD, ERROR_ACCESS_DENIED, GA_ROOT, HANDLE, PROCESS_QUERY_LIMITED_INFORMATION, PTR, SID_AND_ATTRIBUTES, SPI_GETSCREENSAVERRUNNING,
                  TOKEN_QUERY, UOI_IO, WTS_CURRENT_SESSION, WTS_SESSIONSTATE_LOCK, WTSINFOEX_HEAD, TokenIntegrityLevel, WTSActive, WTSSessionInfoEx, advapi32,
                  error, kernel32, user32, wtsapi32)

ABOVE = 0x10000                 # more than any level: a process that we may not even ask
LOCK_ANSWER = 0.2               # seconds that the answer to "is it locked?" serves: it comes from a service of Windows, and Chrome found it slow
LOCKS = 0.6                     # seconds in which Windows says so after our desktop has lost the keyboard. Once 0.2 were too few

# ---- rights


def _level(process: int) -> int:
    """Its integrity level: 0x1000 low, 0x2000 medium (ordinary programs), 0x3000 high (as administrator), 0x4000 system."""
    token = HANDLE()
    if not advapi32.OpenProcessToken(process, TOKEN_QUERY, C.byref(token)):
        return ABOVE if error() == ERROR_ACCESS_DENIED else 0
    try:
        label, size = (C.c_uint64 * 16)(), DWORD()              # the structure, and behind it the SID that it points to
        if not advapi32.GetTokenInformation(token, TokenIntegrityLevel, label, C.sizeof(label), C.byref(size)):
            return 0
        sid = SID_AND_ATTRIBUTES.from_buffer(label).Sid
        return advapi32.GetSidSubAuthority(sid, advapi32.GetSidSubAuthorityCount(sid)[0] - 1)[0]
    finally:
        kernel32.CloseHandle(token)


@cache
def our_level() -> int:
    return _level(kernel32.GetCurrentProcess())


def level_of(pid: int) -> int:
    """0 when the process has ended. ABOVE when Windows does not let us ask: it belongs to somebody else. With "Administrator
    protection" (Windows 11, since August 2026) that is so for every program that runs as administrator."""
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return ABOVE if error() == ERROR_ACCESS_DENIED else 0
    try:
        return _level(process)
    finally:
        kernel32.CloseHandle(process)


_known: dict[int, tuple[int, int]] = {}            # window -> its process and level: neither changes


def beyond(window: int) -> bool:
    """Would Windows keep our input from this window, or this part of one?"""
    if not window:
        return False
    pid = DWORD()
    user32.GetWindowThreadProcessId(window, C.byref(pid))
    known = _known.get(window)
    if known is None or known[0] != pid.value:              # handles are used again
        if len(_known) > 200:
            _known.clear()
        known = _known[window] = pid.value, level_of(pid.value)
    return known[1] > our_level()


def reachable(window: int) -> bool:
    """While a window with more rights is in front, the mouse is dead everywhere, also above others."""
    front = user32.GetForegroundWindow() or 0
    return not beyond(window) and not beyond(user32.GetAncestor(front, GA_ROOT) or front)


# ---- the lock screen, and questions that no program may see

_session = -math.inf, False     # when Windows was asked last, and what it said


def _is_locked(at_once: bool = False) -> bool:
    """Is this session locked, or without a screen because a remote desktop was closed? The first page of the lock screen, the one with the
    clock, is a program on the ordinary desktop, so looking at the desktop alone does not tell."""
    global _session
    asked, locked = _session
    if (now := time.monotonic()) - asked > LOCK_ANSWER or at_once:
        info, size, locked = PTR(), DWORD(), False
        if wtsapi32.WTSQuerySessionInformationW(None, WTS_CURRENT_SESSION, WTSSessionInfoEx, C.byref(info), C.byref(size)):
            if size.value >= C.sizeof(WTSINFOEX_HEAD):
                head = WTSINFOEX_HEAD.from_address(info.value)
                locked = head.Level == 1 and (head.SessionState != WTSActive or head.SessionFlags == WTS_SESSIONSTATE_LOCK)
            wtsapi32.WTSFreeMemory(info)
        _session = now, locked
    return locked


def _has_input() -> bool:
    """Does the desktop that we belong to have mouse and keyboard at this moment? True when Windows does not say."""
    has, size = BOOL(1), DWORD()
    desktop = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    return not user32.GetUserObjectInformationW(desktop, UOI_IO, C.byref(has), C.sizeof(has), C.byref(size)) or bool(has.value)


def _saver_runs() -> bool:
    runs = BOOL(0)
    return bool(user32.SystemParametersInfoW(SPI_GETSCREENSAVERRUNNING, 0, C.byref(runs), 0) and runs.value)


def locked() -> str:
    """"lock" also while a screen saver runs, although Windows does not call that locked. "uac" when it asks for a permission, or Ctrl+Alt+Del was pressed. When
    it locks itself, our desktop has lost mouse and keyboard a moment before that is known."""
    if _is_locked() or _saver_runs():
        return "lock"
    until = time.monotonic() + LOCKS
    while not _has_input():
        if _is_locked(at_once=True):
            return "lock"
        if time.monotonic() > until:
            return "uac"
        time.sleep(0.02)
    return ""


def desktop_is_ours() -> bool:
    return not locked()
