"""What the window server can do but Apple does not document, and three old documented calls that go with it.

    front_pid()              the program in front, without a run loop (NSWorkspace needs one to notice a change)
    key_pid()                the program that gets the keys: another one while Spotlight or a panel like it is open
    window_at(x, y, below)   (number, pid) of the window that a click there reaches; it minds windows that let clicks through
    to_front(pid, window)    this program and this window, as if the person had clicked on it
    works_for(pid)           the program for which a helper of macOS works

Every private call is looked up by name when it is first used. One that a future macOS no longer has makes the function here
answer None or False, and the caller takes the public way. yabai, AltTab and cua-driver use the same calls with the same
signatures (read in their source code in December 2026; AltTab and cua-driver run on macOS 27). None of this has run here yet.
"""
from __future__ import annotations

import ctypes as C
from functools import lru_cache
from typing import Any

SKYLIGHT = "/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight"
SERVICES = "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
SYSTEM = "/usr/lib/libSystem.B.dylib"
USER_GENERATED = 0x200          # kCPSUserGenerated: do it, do not only ask for it
RECORD, ROOM = 0xf8, 0x100      # the length of an event as the window server passes it on; since macOS 14.7.4 it may read a little further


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


def _psn(pid: int) -> Psn | None:
    psn, find = Psn(), _function(SERVICES, "GetProcessForPID", C.c_int32, C.c_int32, C.POINTER(Psn))
    return psn if find and find(pid, C.byref(psn)) == 0 else None


def _pid(psn: Psn) -> int:
    pid, find = C.c_int32(), _function(SERVICES, "GetProcessPID", C.c_int32, C.POINTER(Psn), C.POINTER(C.c_int32))
    return pid.value if find and find(C.byref(psn), C.byref(pid)) == 0 else 0


def front_pid() -> int:
    """0 when macOS does not say. The first call is the one that yabai and cua-driver rely on; the second is Apple's old public one, of
    which nobody says whether it still notices a change without a run loop."""
    for library, name, result in ((SKYLIGHT, "_SLPSGetFrontProcess", C.c_int32), (SERVICES, "GetFrontProcess", C.c_int16)):
        psn, ask = Psn(), _function(library, name, result, C.POINTER(Psn))
        if ask and ask(C.byref(psn)) == 0 and (pid := _pid(psn)):
            return pid
    return 0


def key_pid() -> int:
    psn, more = Psn(), (C.c_uint64 * 2)()
    ask = _function(SKYLIGHT, "SLPSGetKeyFocusProcess", C.c_int32, C.POINTER(Psn), C.c_void_p)
    return _pid(psn) if ask and ask(C.byref(psn), more) == 0 else 0


@lru_cache(1)
def _connection() -> int:
    for name in ("SLSMainConnectionID", "CGSMainConnectionID"):
        if f := _function(SKYLIGHT, name, C.c_int32):
            return f()
    return 0


def window_at(x: float, y: float, below: int = 0) -> tuple[int, int] | None:
    """`below`: the first one under this window. (0, 0) when nothing is there, None when macOS cannot be asked."""
    find = _function(SKYLIGHT, "SLSFindWindowAndOwner", C.c_int32, C.c_int32, C.c_uint32, C.c_int32, C.c_uint32,
                     C.POINTER(Point), C.POINTER(Point), C.POINTER(C.c_uint32), C.POINTER(C.c_int32))
    if not find or not _connection():
        return None
    there, inside, window, owner = Point(x, y), Point(), C.c_uint32(), C.c_int32()
    if find(_connection(), below, -1 if below else 1, 0, C.byref(there), C.byref(inside), C.byref(window), C.byref(owner)):
        return None
    if not window.value:
        return 0, 0
    pid, ask = C.c_int32(), _function(SKYLIGHT, "SLSConnectionGetPID", C.c_int32, C.c_int32, C.POINTER(C.c_int32))
    if ask:
        ask(owner.value, C.byref(pid))
    return window.value, pid.value


def works_for(pid: int) -> int:
    """The program that macOS holds responsible for a process: for a helper that draws a dialog, the one it draws it for. The same number
    when that is itself, or when macOS does not say."""
    ask = _function(SYSTEM, "responsibility_get_pid_responsible_for_pid", C.c_int32, C.c_int32)
    found = ask(pid) if ask and pid > 0 else 0
    return found if found > 0 else pid


def to_front(pid: int, window: int) -> bool:
    """Bring the program forward together with one of its windows, and make that the one that gets the keys. Where the window lies among
    the others of its program is not settled by this: AltTab and yabai let AXRaise follow, and so does windows.activate."""
    psn = _psn(pid)
    front = next((f for name in ("_SLPSSetFrontProcessWithOptions", "SLPSSetFrontProcessWithOptions")
                  if (f := _function(SKYLIGHT, name, C.c_int32, C.POINTER(Psn), C.c_uint32, C.c_uint32))), None)
    if psn is None or not front or front(C.byref(psn), window, USER_GENERATED):
        return False
    if post := _function(SKYLIGHT, "SLPSPostEventRecordTo", C.c_int32, C.POINTER(Psn), C.c_char_p):
        for kind in (1, 2):                     # a press and its release, at a place where there is nothing to press
            post(C.byref(psn), bytes(_key_event(kind, window)))
    return True


def _key_event(kind: int, window: int) -> bytearray:
    """The same bytes that yabai sends on its main branch (window_manager_make_key_window; its last version, 7.1.25, still had others, with
    which some programs took the click for one on their content). The four numbers are the place of the click on the screen and in the
    window, both a million points outside of everything."""
    record = bytearray(ROOM)
    record[0x04], record[0x08], record[0x3a] = RECORD, kind, 0x10
    record[0x3c:0x40] = window.to_bytes(4, "little")
    for at in (0x14, 0x1c, 0x24, 0x2c):
        record[at:at + 4] = b"\x80\x84\x2e\xc1"               # the upper half of the number -1000000.0
    return record
