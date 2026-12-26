"""What we ask of macOS: is the screen locked, please keep it awake while somebody is at work, and is something open that takes every key.

What tandem/driver/lock.py asks of GNOME.
"""
from __future__ import annotations

import ctypes as C
import threading
import time
from typing import Any

import Quartz as Q

SHIELD = ("com.apple.loginwindow", "com.apple.ScreenSaver.Engine")


def is_locked() -> bool:
    """Also true while the screen saver runs or the screen is dark: the lock screen is in front then, even when it wants no password."""
    d = Q.CGSessionCopyCurrentDictionary()
    if d is None:
        return True                             # there is no desktop at all, for instance over ssh
    if d.get("CGSSessionScreenIsLocked"):       # not documented, but what everybody goes by; it is only there while it is true
        return True
    return bool(Q.CGDisplayIsAsleep(Q.CGMainDisplayID())) or front_app() in SHIELD


def front_app() -> str:
    """The bundle identifier of the program in front. Right only while the main thread runs an event loop."""
    from AppKit import NSWorkspace
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return (app.bundleIdentifier() or "") if app else ""


class Awake:
    """While somebody works through a phone, nobody touches the mouse here, and after a few minutes the screen would go dark and lock.
    The same wish keeps macOS from putting us to sleep ourselves ("App Nap") and from stretching our short waits: without it 2 ms become
    4.5 and 28 ms become 38. macOS forgets it by itself when we end."""

    def __init__(self) -> None:
        self._lock, self._token = threading.Lock(), None

    def set(self, on: bool) -> None:
        import Foundation as F
        info = F.NSProcessInfo.processInfo()
        with self._lock:
            if on and self._token is None:
                self._token = info.beginActivityWithOptions_reason_(
                    F.NSActivityUserInitiated | F.NSActivityIdleDisplaySleepDisabled | F.NSActivityLatencyCritical, "Tandem is working for you")
            elif not on and self._token is not None:
                info.endActivity_(self._token)
                self._token = None


def light_up() -> None:
    """As if somebody had touched a key: turns the dark screen on again. A lock with a password stays."""
    from . import carbon
    kit = C.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    kit.IOPMAssertionDeclareUserActivity.argtypes = [C.c_void_p, C.c_uint32, C.POINTER(C.c_uint32)]
    kit.IOPMAssertionDeclareUserActivity.restype = C.c_int32
    name, number = carbon.cf().CFStringCreateWithCString(None, b"Tandem", 0x08000100), C.c_uint32(0)       # UTF-8
    kit.IOPMAssertionDeclareUserActivity(name, 0, C.byref(number))      # 0: kIOPMUserActiveLocal
    carbon.cf().CFRelease(name)


def _pid(bundle: str) -> int:
    from AppKit import NSRunningApplication
    found = NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle)
    return found[0].processIdentifier() if found else 0


def _windows() -> list[Any]:
    return Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID) or []


def overview_is_open() -> bool:
    """Is Mission Control open? Then clicks and keys go to it. Its windows are the only sign: up to macOS 26 one of the Dock on layer 18,
    since 27 those of WindowManager on 17 and 19. A change of desktop shows them for a moment too, so it has to last."""
    def seen() -> bool:
        dock, manager = _pid("com.apple.dock"), _pid("com.apple.WindowManager")
        for w in _windows():
            pid, layer = w.get(Q.kCGWindowOwnerPID), w.get(Q.kCGWindowLayer)
            if pid == dock and layer == 18 and not w.get(Q.kCGWindowName) or pid == manager and pid and layer in (17, 19):
                return True
        return False
    if not seen():
        return False
    time.sleep(0.35)
    return seen()


def spotlight_is_open() -> bool:
    """Spotlight, and with it the overview of all programs that has replaced Launchpad in macOS 26. It gets the keys while the program
    behind it still counts as the one in front."""
    spotlight = _pid("com.apple.Spotlight")
    return any(w.get(Q.kCGWindowOwnerPID) == spotlight and w.get(Q.kCGWindowBounds, {}).get("Width", 0) > 200 for w in _windows()) if spotlight else False


# System prompts for passwords and permissions are for the person alone: no click and no key of ours may go to them (bundle identifiers).
PROMPTS = frozenset({"com.apple.SecurityAgent", "com.apple.accessibility.universalAccessAuthWarn", "com.apple.LocalAuthentication.UIAgent",
                     "com.apple.coreservices.uiagent", "com.apple.CoreLocationAgent", "com.apple.UserNotificationCenter"})
