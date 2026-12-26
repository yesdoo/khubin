"""The windows on the screen as far as the reader of buttons needs them: which there are, what lies on top, who has the keyboard.

All places are points of the desktop. A window's number is macOS's own (CGWindowID). Some of what is asked here Apple does not document;
yabai, AltTab and cua-driver use the same calls. Every one is looked up by name: when a future macOS has it no longer, a public way is taken
that is a little worse.
"""
from __future__ import annotations

import ctypes as C
import time
from functools import lru_cache
from typing import Any, Collection, NamedTuple

import objc
import Quartz

from ..system import Rect, inside
from . import apps_files, terminals

SKYLIGHT = "/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight"
SERVICES = "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
SYSTEM = "/usr/lib/libSystem.B.dylib"
MENU_BAR = 24                   # the layers, from CGWindowLevel.h: ordinary windows are 0, palettes 3, questions 8, the Dock 20, menus 101
DOCK = "com.apple.dock"
# This part of macOS draws the questions where to open and to save, in windows of its own.
PANELS = "com.apple.appkit.xpc.openAndSavePanelService"
SMALL = 40                      # points; nobody works in a smaller window, but macOS has many of them


class Shown(NamedTuple):
    """One line of the window server's list."""
    number: int
    pid: int
    layer: int
    rect: Rect
    alpha: float = 1.0


def on_screen() -> list[Shown]:
    """Everything that is drawn at this moment, topmost first: also menus, the Dock, the menu bar and our own windows, but not
    what is minimised, hidden or on another Space."""
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    return [s for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or () if (s := _shown(w)).alpha > 0]


def _shown(w: Any) -> Shown:
    at = w["kCGWindowBounds"]
    rect = tuple(round(float(at[key])) for key in ("X", "Y", "Width", "Height"))
    return Shown(int(w["kCGWindowNumber"]), drawn_for(int(w["kCGWindowOwnerPID"])), int(w.get("kCGWindowLayer", 0)), rect, float(w.get("kCGWindowAlpha", 1)))


def monitors() -> list[Rect]:
    err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
    bounds = [Quartz.CGDisplayBounds(i) for i in ((ids or ())[:count] if not err else ()) or [Quartz.CGMainDisplayID()]]
    return [(round(b.origin.x), round(b.origin.y), round(b.size.width), round(b.size.height)) for b in bounds]


# ------------------------------------------------------------------ whose


@lru_cache(512)
def _program(pid: int, minute: int) -> tuple[str, str, int]:
    path = terminals.path(pid)
    b = apps_files.read(folder) if (folder := apps_files.around(path)) else None
    return b.id if b else "", folder, _works_for(pid) if PANELS in path else pid


def program(pid: int) -> tuple[str, str]:
    """(id, folder) of a program. Numbers of processes are used again some day, so this is not remembered for ever."""
    return _program(pid, int(time.monotonic() // 60))[:2]


def drawn_for(pid: int) -> int:
    """The program that a window belongs to for the person who sees it. The question where to save is TextEdit's, whoever draws it."""
    return _program(pid, int(time.monotonic() // 60))[2]


def _works_for(pid: int) -> int:
    ask = _function(SYSTEM, "responsibility_get_pid_responsible_for_pid", C.c_int32, C.c_int32)
    found = ask(pid) if ask else 0
    return found if found > 0 else pid


# ------------------------------------------------------------------ what macOS does not tell officially


class Psn(C.Structure):
    """The old number of a process; the window server still knows them by it."""
    _fields_ = [("high", C.c_uint32), ("low", C.c_uint32)]


class Point(C.Structure):
    _fields_ = [("x", C.c_double), ("y", C.c_double)]


@lru_cache(None)
def _function(library: str, name: str, result: Any, *arguments: Any) -> Any:
    try:
        f = getattr(C.CDLL(library), name)
    except (OSError, AttributeError):
        return None
    f.restype, f.argtypes = result, arguments
    return f


def _pid(psn: Psn) -> int:
    pid, find = C.c_int32(), _function(SERVICES, "GetProcessPID", C.c_int32, C.POINTER(Psn), C.POINTER(C.c_int32))
    return pid.value if find and find(C.byref(psn), C.byref(pid)) == 0 else 0


def front_pid() -> int:
    """The program that the menu bar belongs to. NSWorkspace would only notice a change while a run loop turns."""
    for library, name, result in ((SKYLIGHT, "_SLPSGetFrontProcess", C.c_int32), (SERVICES, "GetFrontProcess", C.c_int16)):
        psn, ask = Psn(), _function(library, name, result, C.POINTER(Psn))
        if ask and ask(C.byref(psn)) == 0 and (pid := _pid(psn)):
            return drawn_for(pid)
    return 0


def keyboard_pid() -> int:
    """The program that gets the keys. Usually the one in front, but Spotlight and our own bar take them without coming to the front."""
    psn, more = Psn(), (C.c_uint64 * 2)()
    ask = _function(SKYLIGHT, "SLPSGetKeyFocusProcess", C.c_int32, C.POINTER(Psn), C.c_void_p)
    pid = _pid(psn) if ask and ask(C.byref(psn), more) == 0 else 0
    return drawn_for(pid) if pid else front_pid()


@lru_cache(1)
def _connection() -> int:
    ask = _function(SKYLIGHT, "SLSMainConnectionID", C.c_int32)
    return ask() if ask else 0


def top_at(x: float, y: float, skip: Collection[int], shown: list[Shown]) -> int:
    """The number of the window that a click there reaches, as if those in `skip` were not there. 0 when there is none."""
    find = _function(SKYLIGHT, "SLSFindWindowAndOwner", C.c_int32, C.c_int32, C.c_uint32, C.c_int32, C.c_uint32,
                     C.POINTER(Point), C.POINTER(Point), C.POINTER(C.c_uint32), C.POINTER(C.c_int32))
    below = 0
    for _ in range(8 if find and _connection() else 0):
        there, within, window, owner = Point(x, y), Point(), C.c_uint32(), C.c_int32()
        if find(_connection(), below, -1 if below else 1, 0, C.byref(there), C.byref(within), C.byref(window), C.byref(owner)):
            break
        if window.value not in skip:
            return window.value
        below = window.value
    # The list alone cannot tell which windows let clicks through. The Dock's may be as large as the whole screen.
    return next((s.number for s in shown if s.number not in skip and s.alpha > 0.05 and inside(s.rect, x, y) and program(s.pid)[0] != DOCK), 0)


pool = objc.autorelease_pool    # without a run loop nobody else throws away what macOS has lent us
