"""Is the screen locked, please keep it awake while somebody is at work, and is something open that takes every key."""
from __future__ import annotations

import ctypes as C
import threading
import time
from typing import Any

import objc
import Quartz as Q

from . import quartz, rights, skylight, whose, windows
from .keymap import ESCAPE

SHIELD = ("/loginwindow.app/", "/ScreenSaverEngine.app/")
GOES_BY = 0.35                  # seconds in which a change from one desktop to the next looks like Mission Control


def is_there() -> bool:
    """Is anybody logged in at the screen?"""
    return Q.CGSessionCopyCurrentDictionary() is not None


def is_locked() -> bool:
    """Also while the screen saver runs: the lock screen is in front then, even when it wants no password. macOS 15 says the same when the program in front has
    crashed and no other takes its place, but then the lock screen shows no window. And while the display sleeps, although macOS locks it only some minutes
    later: there is nothing to see."""
    with objc.autorelease_pool():                       # this is asked every few seconds by threads that never end
        session = Q.CGSessionCopyCurrentDictionary()
        if session is None or session.get("CGSSessionScreenIsLocked") or Q.CGDisplayIsAsleep(Q.CGMainDisplayID()):
            return True
    front = skylight.front_pid()
    return any(s in whose.path(front) for s in SHIELD) and any(s.pid == front for s in windows.on_screen())


class Awake:
    """While somebody works through a phone, nobody touches the mouse here, and after a few minutes the screen would go dark and lock. The same wish
    keeps macOS from slowing us down. It forgets it when we end."""

    def __init__(self) -> None:
        self._lock, self._token = threading.Lock(), None

    def set(self, on: bool) -> None:
        import Foundation as F
        info = F.NSProcessInfo.processInfo()
        with self._lock:
            if on and self._token is None:
                self._token = info.beginActivityWithOptions_reason_(F.NSActivityUserInitiated | F.NSActivityIdleDisplaySleepDisabled, "Khubin is at work")
                if Q.CGDisplayIsAsleep(Q.CGMainDisplayID()):
                    _light_up()
            elif not on and self._token is not None:
                info.endActivity_(self._token)
                self._token = None


def _light_up() -> None:
    """As if somebody had touched a key. A lock with a password stays."""
    from Foundation import NSString
    kit, number = C.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit"), C.c_uint32(0)
    kit.IOPMAssertionDeclareUserActivity.argtypes = [C.c_void_p, C.c_uint32, C.POINTER(C.c_uint32)]
    why = NSString.stringWithString_("Khubin")
    kit.IOPMAssertionDeclareUserActivity(objc.pyobjc_id(why), 0, C.byref(number))       # 0: somebody at this Mac


# ------------------------------------------------------------------ what takes every key


def overview_is_open() -> bool:
    """Mission Control or Spotlight. The program behind them stays the one in front."""
    if windows.spotlight():
        return True
    if not windows.mission_control():
        return False
    time.sleep(GOES_BY)
    return windows.mission_control()


def leave_overview() -> None:
    until = time.monotonic() + 0.8
    hands: Any = None
    while (windows.mission_control() or windows.spotlight()) and time.monotonic() < until and rights.allowed()["control"]:
        hands = hands or quartz.Hands()
        hands.key(ESCAPE, True, 0)
        hands.key(ESCAPE, False, 0)
        time.sleep(0.25)
