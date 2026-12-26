"""Whose process is this? Asked from the kernel and from the program's own folder, without AppKit and from any thread."""
from __future__ import annotations

import ctypes as C
import os
import plistlib
import re
import time
from functools import lru_cache
from typing import Iterable, NamedTuple

DOCK, FINDER, WINDOW_MANAGER = "com.apple.dock", "com.apple.finder", "com.apple.WindowManager"
# They draw the desktop around the windows.
NO_PROGRAMS = frozenset({DOCK, WINDOW_MANAGER, "com.apple.controlcenter", "com.apple.notificationcenterui", "com.apple.systemuiserver", "com.apple.Spotlight",
                         "com.apple.wallpaper.agent", "com.apple.WindowServer"})
# macOS itself asks here for permissions and passwords. These questions are for the person and never for the AI.
ONLY_FOR_THE_PERSON = frozenset({"com.apple.UserNotificationCenter", "com.apple.SecurityAgent", "com.apple.accessibility.universalAccessAuthWarn",
                                 "com.apple.LocalAuthentication.UIAgent", "com.apple.coreservices.uiagent", "com.apple.CoreLocationAgent"})
# Draws the questions where to open and to save, in windows of its own, for other programs.
PANELS = "com.apple.appkit.xpc.openAndSavePanelService"
SHORT_INFO = 13                 # PROC_PIDT_SHORTBSDINFO

_system = C.CDLL("/usr/lib/libSystem.B.dylib")
_system.proc_pidpath.argtypes = [C.c_int, C.c_void_p, C.c_uint32]
_system.proc_pidinfo.argtypes = [C.c_int, C.c_int, C.c_uint64, C.c_void_p, C.c_int]


class Whose(NamedTuple):
    id: str                     # "com.google.Chrome", "" for one that is no app
    name: str                   # of its folder: "Google Chrome", the same in every language
    folder: str                 # "/Applications/Google Chrome.app", or the file of the process


def path(pid: int) -> str:
    room = C.create_string_buffer(4096)
    return room.value.decode(errors="replace") if pid > 0 and _system.proc_pidpath(pid, room, 4096) > 0 else ""


def program(pid: int) -> Whose:
    return _program(_path(pid, int(time.monotonic() // 60)))


@lru_cache(512)
def _path(pid: int, minute: int) -> str:
    """minute: numbers of processes are used again some day."""
    return path(pid)


@lru_cache(512)
def _program(file: str) -> Whose:
    """Remembered for good: the person who has just moved the mouse must not wait for a file to be read."""
    inside = re.match(r"(.*?\.app)(?:/|$)", file, re.I)                 # the outermost: Chrome's helpers are programs inside of Chrome
    if inside:
        for place in ("Contents/Info.plist", "WrappedBundle/Info.plist"):               # the second: programs made for the iPhone
            try:
                with open(f"{inside[1]}/{place}", "rb") as f:
                    return Whose(str(plistlib.load(f)["CFBundleIdentifier"]), os.path.basename(inside[1])[:-4], inside[1])
            except Exception:                   # plistlib raises nearly everything there is over a broken file
                continue
    return Whose("", os.path.basename(file), file)


def drawn_for(pid: int) -> int:
    """The program that a window belongs to for the person who sees it: "Save as" is TextEdit's, whoever draws it."""
    return _drawn_for(pid, int(time.monotonic() // 60))


@lru_cache(512)
def _drawn_for(pid: int, minute: int) -> int:
    if PANELS not in _path(pid, minute):
        return pid
    try:
        found = _system.responsibility_get_pid_responsible_for_pid(pid)                 # not documented
    except AttributeError:
        return pid
    return found if found > 0 else pid


@lru_cache(512)
def _parent(pid: int, minute: int) -> int:
    room = (C.c_uint32 * 16)()                  # proc_bsdshortinfo: the number of the process, that of its parent, ...
    return room[1] if _system.proc_pidinfo(pid, SHORT_INFO, 0, room, C.sizeof(room)) > 0 else 0


CORE = os.getppid()


def siblings(pids: Iterable[int]) -> set[int]:
    """Those that the core has started, as it has started us: our bar is one of them. 1 is not the core but whoever takes in orphans."""
    minute = int(time.monotonic() // 60)
    return {p for p in pids if CORE > 1 and _parent(p, minute) == CORE}
