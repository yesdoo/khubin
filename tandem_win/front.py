"""Who has the keyboard, and passing it from one window to another.

Windows lets a process put a window in front only when it has a good reason: it is in front already, it has just been given a
registered shortcut, or it "received the last input event". A click on our page does not count: it goes to the browser's process,
not to ours. So we ask first, and then in two other ways that Microsoft's own PowerToys use.
"""
from __future__ import annotations

import ctypes as C
import os

from . import win32 as w
from .loop import log

MARK = 0x54444D31                           # "TDM1" in dwExtraInfo, the mark of the driver on its own events: so it does not take ours for the person


def in_front() -> int:
    return w.GetForegroundWindow() or 0


def is_ours(hwnd: int) -> bool:
    process = C.c_uint32()
    w.GetWindowThreadProcessId(hwnd, C.byref(process))
    return process.value == os.getpid()


def usable(hwnd: int) -> bool:
    """Open, not minimised, and not on another virtual desktop (Windows calls that cloaked)."""
    if not hwnd or not w.IsWindow(hwnd) or not w.IsWindowVisible(hwnd) or w.IsIconic(hwnd):
        return False
    cloaked = C.c_uint32()
    w.DwmGetWindowAttribute(hwnd, w.DWMWA_CLOAKED, C.byref(cloaked), 4)
    return not cloaked.value


def to_front(hwnd: int) -> bool:
    """Give the keyboard to this window of ours. Only ever on the person's own wish."""
    if in_front() == hwnd:
        return True
    for number, way in enumerate((lambda: None, _as_if_touched, lambda: _together(hwnd)), 1):
        way()
        w.SetForegroundWindow(hwnd)
        if in_front() == hwnd:
            if number > 1:
                log(f"Windows gave us the keyboard on way {number}")
            return True
    return False


def _as_if_touched() -> None:
    """A mouse event without movement or button. After it, the last input was ours. (FancyZones: WindowUtils.cpp, SwitchToWindow)"""
    event = w.INPUT(type=w.INPUT_MOUSE)
    event.mi.dwExtraInfo = MARK
    w.SendInput(1, C.byref(event), C.sizeof(event))


def _together(hwnd: int) -> None:
    """For a moment we share the input of the program in front. (Command Palette: MainWindow.xaml.cs, StealForeground)
    Never with a program that hangs, because then we would hang with it."""
    front, own = in_front(), w.GetCurrentThreadId()
    thread = w.GetWindowThreadProcessId(front, None) if front else 0
    if not thread or thread == own or w.IsHungAppWindow(front):
        return
    if w.AttachThreadInput(own, thread, True):
        try:
            w.SetForegroundWindow(hwnd)
        finally:
            w.AttachThreadInput(own, thread, False)


def give_back(hwnd: int) -> bool:
    """Our window has the keyboard, and this other one had it before. If that has gone, the next one below gets it."""
    if usable(hwnd) and w.SetForegroundWindow(hwnd):
        return True
    below = w.GetWindow(in_front(), w.GW_HWNDNEXT) or 0
    while below:
        if usable(below) and not is_ours(below) and not w.GetWindowLongPtrW(below, w.GWL_EXSTYLE) & (w.WS_EX_NOACTIVATE | w.WS_EX_TOOLWINDOW):
            return bool(w.SetForegroundWindow(below))
        below = w.GetWindow(below, w.GW_HWNDNEXT) or 0
    return bool(w.SetForegroundWindow(w.GetShellWindow()))              # nothing but the desktop


def used_since(seconds: float) -> bool:
    """Has anybody used the mouse or the keyboard within the last so many seconds, except for the very beginning of that time (the
    click or key with which they started us)?"""
    last = w.LASTINPUTINFO(cbSize=C.sizeof(w.LASTINPUTINFO))
    if not w.GetLastInputInfo(C.byref(last)):
        return False
    ago = ((w.GetTickCount() - last.dwTime) & 0xFFFFFFFF) / 1000
    return ago < seconds - 0.5
