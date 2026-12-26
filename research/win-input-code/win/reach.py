"""What is out of our reach: windows with higher rights than ours, the lock screen, a UAC prompt, a session without a screen.

SendInput does not tell. For a window that runs as administrator Windows says "taken" and throws the events away, all of them,
also those of the mouse, for as long as such a window is in front. So it is asked beforehand.

A part of an ordinary window may be out of reach as well: the screen of a virtual machine in VMware Workstation 26 belongs to a
process that runs as System.
"""
from __future__ import annotations

import ctypes as C
import threading
from typing import Any

from .api import (BOOL, DWORD, ERROR_ACCESS_DENIED, HANDLE, PROCESS_QUERY_LIMITED_INFORMATION, PTR, SID_AND_ATTRIBUTES, TOKEN_QUERY, UOI_IO,
                  WTS_CURRENT_SESSION, WTS_SESSIONSTATE_LOCK, WTSINFOEX_HEAD, TokenIntegrityLevel, WTSActive, WTSSessionInfoEx, advapi32, error, focus,
                  front, kernel32, part_at, root_at, user32, wtsapi32)

ABOVE = 0x10000                 # more than any level: a process that we may not even ask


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


class Reach:
    def __init__(self) -> None:
        self.ours = _level(kernel32.GetCurrentProcess())
        self._known: dict[int, tuple[int, int]] = {}            # window -> its process and level: neither changes

    def beyond(self, window: int) -> bool:
        """Would Windows keep our input from this window?"""
        if not window:
            return False
        pid = DWORD()
        user32.GetWindowThreadProcessId(window, C.byref(pid))
        known = self._known.get(window)
        if known is None or known[0] != pid.value:              # handles are used again
            if len(self._known) > 200:
                self._known.clear()
            known = self._known[window] = pid.value, level_of(pid.value)
        return known[1] > self.ours

    def keys(self) -> bool:
        """Can we type now?"""
        return not self.beyond(front()) and not self.beyond(focus())

    def mouse(self, x: int, y: int) -> bool:
        """Can we click there? While a window beyond our reach is in front, nowhere: the mouse is dead as well."""
        return not any(map(self.beyond, (front(), root_at(x, y), part_at(x, y))))


class Lock:
    """Is something other than the desktop on the screen? The answer is kept: asking takes a while, and Windows tells when it may
    have changed (the watcher calls `ask_again` for "session" and "desktop")."""

    def __init__(self) -> None:
        self._state: str | None = None
        self._changes = 0
        self._lock = threading.Lock()

    def ask_again(self) -> None:
        with self._lock:
            self._state = None
            self._changes += 1

    def state(self) -> str:
        """"" nothing in the way; "locked"; "uac" when Windows asks for permission, or Ctrl+Alt+Del was pressed: only the person can
        answer that; "away" when the session has no screen, because a remote desktop was closed without signing out."""
        with self._lock:
            state, changes = self._state, self._changes
        if state is None:
            state = self._ask()                 # not under the lock: the watcher must not wait for this
            with self._lock:
                if changes == self._changes:    # else it is old already
                    self._state = state
        return state

    def is_on(self) -> bool:
        return bool(self.state())

    @staticmethod
    def _ask() -> str:
        info, size = PTR(), DWORD()
        connected, locked = True, False
        if wtsapi32.WTSQuerySessionInformationW(None, WTS_CURRENT_SESSION, WTSSessionInfoEx, C.byref(info), C.byref(size)):
            try:
                if size.value >= C.sizeof(WTSINFOEX_HEAD):
                    head = WTSINFOEX_HEAD.from_address(info.value)
                    if head.Level == 1:
                        connected, locked = head.SessionState == WTSActive, head.SessionFlags == WTS_SESSIONSTATE_LOCK
            finally:
                wtsapi32.WTSFreeMemory(info)
        return "locked" if locked else "away" if not connected else "" if on_input_desktop() else "uac"


def on_input_desktop() -> bool:
    """Does the desktop that we belong to have mouse and keyboard at this moment? True when Windows does not say."""
    has, size = BOOL(1), DWORD()
    desktop: Any = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
    return not user32.GetUserObjectInformationW(desktop, UOI_IO, C.byref(has), C.sizeof(has), C.byref(size)) or bool(has.value)
