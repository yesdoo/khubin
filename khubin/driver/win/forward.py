"""Bringing a window forward, and keeping the screen on.

Windows lets a program in the background take the foreground only for a reason. One of the reasons that it accepts is that this
program has had the last input, and who has sent the last input counts as such. So an event that says nothing goes out first.
Microsoft's own PowerToys (FancyZones, Keyboard Manager, Run) do it the same way.

What others do and we do not: pressing Alt (the menu bar of the program in front lights up), AttachThreadInput (when that
program hangs, we hang with it), and changing ForegroundLockTimeout (a setting of the person).
"""
from __future__ import annotations

import ctypes as C
import sys
import threading
import time

from ..stop import Refused
from .api import (GUI_INMENUMODE, GUI_POPUPMENUMODE, GUI_SYSTEMMENUMODE, GUITHREADINFO, INVALID_HANDLE, POWER_REQUEST_CONTEXT_SIMPLE_STRING, REASON_CONTEXT,
                  SMTO_ABORTIFHUNG, SW_RESTORE, ULONG_PTR, WM_NULL, PowerRequestDisplayRequired, PowerRequestSystemRequired, error, kernel32, user32)
from .send import key, sender
from .strokes import NAMED
from .windows import COVERS, class_of, front, root


def activate(window: int, wait: float = 1.0) -> bool:
    """Bring a window to the front and give it the keyboard. True once Windows has done it."""
    if not user32.IsWindow(window):
        return False
    if user32.IsIconic(window):
        user32.ShowWindowAsync(window, SW_RESTORE)          # the other one waits for a program that hangs
    begun = time.monotonic()
    # A window that has a question open is disabled itself; then the question is what has to come.
    question = user32.GetLastActivePopup(window) or window
    target = question if user32.IsWindowVisible(question) else window
    # The second is what Alt+Tab does. Microsoft does not mean it for everybody, so it comes second.
    ways = (user32.SetForegroundWindow, lambda w: user32.SwitchToThisWindow(w, True))
    for i, bring in enumerate(ways, 1):
        try:
            if _menu_open() or class_of(front()) in COVERS:
                leave()                                     # while one of these is open nothing comes forward
            sender().nudge()
        except Refused:
            pass                                            # the lock screen; it may work all the same
        bring(target)
        while front() != root(target) and time.monotonic() < begun + wait * i / len(ways):
            time.sleep(0.005)
        if front() == root(target):
            # It has the foreground now, but it has yet to hear of it: keys that come before that go to the wrong part of it.
            user32.SendMessageTimeoutW(target, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, 250, C.byref(ULONG_PTR()))
            return True
    return False


def leave() -> None:
    """Close a menu, Start, the search or the overview of all windows."""
    sender().send(key(NAMED["Escape"], True), key(NAMED["Escape"], False))


def _menu_open() -> bool:
    info = GUITHREADINFO(cbSize=C.sizeof(GUITHREADINFO))
    return bool(user32.GetGUIThreadInfo(0, C.byref(info))) and bool(info.flags & (GUI_INMENUMODE | GUI_POPUPMENUMODE | GUI_SYSTEMMENUMODE))


class Awake:
    """While somebody works through a phone, nobody touches the mouse here, and Windows would switch the screen off and lock it.
    Windows forgets the wish by itself when we end. `powercfg /requests` shows it, with this reason."""

    def __init__(self) -> None:
        self._lock, self._wish = threading.Lock(), 0

    def set(self, on: bool) -> None:
        with self._lock:
            if on == bool(self._wish):
                return
            if on:
                why = REASON_CONTEXT(0, POWER_REQUEST_CONTEXT_SIMPLE_STRING)
                why.SimpleReasonString = "Khubin is working for you"
                wish = kernel32.PowerCreateRequest(C.byref(why))
                if wish in (None, INVALID_HANDLE):
                    print(f"driver: the screen may lock itself while we work (error {error()})", file=sys.stderr)
                    return
                self._wish = wish
            for kind in (PowerRequestDisplayRequired, PowerRequestSystemRequired):
                (kernel32.PowerSetRequest if on else kernel32.PowerClearRequest)(self._wish, kind)
            if not on:
                kernel32.CloseHandle(self._wish)
                self._wish = 0
