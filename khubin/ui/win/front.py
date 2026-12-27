"""Who has the keyboard, and passing it from one window to another.

Windows lets a process put a window in front only when it has a good reason: it is in front already, it was started by the one that is, it has
just been given a registered shortcut, or it "received the last input event". A click on our page goes to the browser's process, not to ours, so
it is no reason. We ask first, and then in two other ways that Microsoft's own PowerToys use.
"""
from __future__ import annotations

import ctypes as C
import os
import time
from typing import Callable

from ..system import log
from . import win32 as w

HANDOVER = 0.1                              # seconds that the other program may take to come forward
MARK = 0x4B424D31                           # the mark of our driver on its own events, so that it does not take this one for the person's: driver/win/send.py
# The desktop's own bars, menus and switchers come to the front for a moment. Nobody writes there, so the keyboard does not go back to them.
SHELL = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland", "XamlExplorerHostIslandWindow",
         "Windows.UI.Core.CoreWindow", "MultitaskingViewFrame", "ForegroundStaging", "TaskSwitcherWnd", "ControlCenterWindow", "#32768"}
MANY = 12


def in_front() -> int:
    return w.GetForegroundWindow() or 0


def is_ours(hwnd: int) -> bool:
    process = C.c_uint32()
    w.GetWindowThreadProcessId(hwnd, C.byref(process))
    return process.value == os.getpid()


def usable(hwnd: int) -> bool:
    """Open, not minimised, not on another virtual desktop (Windows calls that cloaked), and nothing of the desktop itself."""
    if not hwnd or not w.IsWindow(hwnd) or not w.IsWindowVisible(hwnd) or w.IsIconic(hwnd):
        return False
    cloaked, name = C.c_uint32(), C.create_unicode_buffer(256)
    w.DwmGetWindowAttribute(hwnd, w.DWMWA_CLOAKED, C.byref(cloaked), 4)
    w.GetClassNameW(hwnd, name, 256)
    return not cloaked.value and name.value not in SHELL


class Front:
    """Remembers which windows had the keyboard."""

    def __init__(self) -> None:
        self._had: list[int] = []           # the newest last
        self._tell: list[Callable[[], None]] = []
        self._hear = w.WINEVENTPROC(self._changed)          # kept, because Windows only has its address
        w.SetWinEventHook(w.EVENT_SYSTEM_FOREGROUND, w.EVENT_SYSTEM_FOREGROUND, None, self._hear, 0, 0, w.WINEVENT_OUTOFCONTEXT)
        self.note(in_front())

    def on_change(self, f: Callable[[], None]) -> None:
        self._tell.append(f)

    def note(self, hwnd: int) -> None:
        if hwnd:
            self._had = [*(h for h in self._had if h != hwnd), hwnd][-MANY:]

    def _changed(self, _hook: int, _event: int, hwnd: int | None, *_: int) -> None:
        self.note(hwnd or 0)
        for f in self._tell:
            f()

    def give_back(self, ours: int) -> None:
        """This window of ours goes, or has written enough: the one that had the keyboard before gets it, or the next one below. Afterwards whoever
        asked may go on to type, so this waits until it is so."""
        if in_front() != ours:
            return
        before = next((h for h in reversed(self._had) if h != ours and usable(h)), 0)
        if not (before and w.SetForegroundWindow(before)):
            w.SetForegroundWindow(self._below(ours) or w.GetShellWindow())
        end = time.monotonic() + HANDOVER   # it belongs to another program, whose own thread has to take the keyboard
        while in_front() in (0, ours) and time.monotonic() < end:
            time.sleep(0.002)

    @staticmethod
    def _below(hwnd: int) -> int:
        below = w.GetWindow(hwnd, w.GW_HWNDNEXT) or 0
        while below and (not usable(below) or is_ours(below) or w.GetWindowLongPtrW(below, w.GWL_EXSTYLE) & (w.WS_EX_NOACTIVATE | w.WS_EX_TOOLWINDOW)):
            below = w.GetWindow(below, w.GW_HWNDNEXT) or 0
        return below


def to_front(hwnd: int) -> bool:
    """Give the keyboard to this window of ours. Only ever on the person's own wish."""
    for number, way in enumerate((lambda: None, _as_if_touched, lambda: _together(hwnd)), 1):
        if in_front() == hwnd:
            break
        way()
        w.SetForegroundWindow(hwnd)
        if in_front() == hwnd and number > 1:
            log(f"Windows gave us the keyboard on way {number}")
    if lost := in_front() != hwnd:
        log("Windows did not give us the keyboard")
    return not lost


def _as_if_touched() -> None:
    """A mouse event without movement or button. After it, the last input was ours. (PowerToys, FancyZones: SwitchToWindow)"""
    event = w.INPUT(type=w.INPUT_MOUSE)
    event.mi.dwExtraInfo = MARK
    w.SendInput(1, C.byref(event), C.sizeof(event))


def _together(hwnd: int) -> None:
    """For a moment we share the input of the program in front. (PowerToys, Command Palette: StealForeground) Never with a program that hangs,
    because then we would hang with it."""
    front, own = in_front(), w.GetCurrentThreadId()
    thread = w.GetWindowThreadProcessId(front, None) if front else 0
    if not thread or thread == own or w.IsHungAppWindow(front):
        return
    if w.AttachThreadInput(own, thread, True):
        try:
            w.SetForegroundWindow(hwnd)
        finally:
            w.AttachThreadInput(own, thread, False)


def used_since(seconds: float) -> bool:
    """Has anybody used the mouse or the keyboard within the last so many seconds, except for the very beginning of that time (the click or key
    with which they started us)?"""
    last = w.LASTINPUTINFO(cbSize=C.sizeof(w.LASTINPUTINFO))
    if not w.GetLastInputInfo(C.byref(last)):
        return False
    return ((w.GetTickCount() - last.dwTime) & 0xFFFFFFFF) / 1000 < seconds - 0.5
