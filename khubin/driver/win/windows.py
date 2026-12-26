"""The windows on the desktop: which there are, which is in front, which one a click reaches. Places are those of the desktop, over all monitors."""
from __future__ import annotations

import ctypes as C
import math
from typing import Any, Container

from ..system import Rect, inside
from .api import (DWORD, GA_ROOT, GUITHREADINFO, POINT, PROCESS_QUERY_LIMITED_INFORMATION, RECT, SMTO_ABORTIFHUNG, ULONG_PTR, WNDENUMPROC, dwmapi, gdi32,
                  kernel32, user32)

CORNER = 50             # css px: how far the button that closes a window reaches into it
OWNER, STYLE, EX_STYLE = 4, -16, -20
LARGE = 120, 60         # px: a window without a title has to be larger than this to be one of a program
CAPTION, THICK_FRAME, SYSTEM_MENU, MINIMISES = 0x00C00000, 0x00040000, 0x00080000, 0x00020000
TOOL, APP, NO_ACTIVATE, CLICK_THROUGH = 0x80, 0x40000, 0x08000000, 0x20
VISIBLE_BOUNDS, CLOAKED = 9, 14                     # of DwmGetWindowAttribute
HIT_TEST, CLOSE_BUTTON, BLOCK = 0x0084, 20, 0x1
NO_REGION = 0                                       # the whole window

# The desktop itself: its icons, the taskbar, Start, search, the notifications, Alt+Tab. A store program has a frame of the class
# ApplicationFrameWindow around its CoreWindow; a CoreWindow without one belongs to the desktop.
ICONS, TASKBARS = {"Progman", "WorkerW"}, {"Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
ALL_WINDOWS = {"XamlExplorerHostIslandWindow", "MultitaskingViewFrame"}         # Alt+Tab and Win+Tab, on Windows 11 and 10
DESKTOP = ICONS | TASKBARS | ALL_WINDOWS | {
    "Windows.UI.Core.CoreWindow", "ForegroundStaging", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow", "ControlCenterWindow",
    "Shell_InputSwitchTopLevelWindow", "TaskListThumbnailWnd"}
COVERS = ALL_WINDOWS | {"Windows.UI.Core.CoreWindow", "ControlCenterWindow"}   # Start, the search and what else lies over all windows until one leaves it
OPENED = ("Xaml_WindowedPopup", "Microsoft.UI.Content.Popup")       # how the classes of the menus of newer programs begin. Unlike other menus they have a title


class RegionData(C.Structure):
    """The head of RGNDATA; the rectangles come behind it."""
    _fields_ = [("dwSize", DWORD), ("iType", DWORD), ("nCount", DWORD), ("nRgnSize", DWORD), ("rcBound", RECT)]


def _box(r: RECT) -> Rect:
    return r.left, r.top, r.right - r.left, r.bottom - r.top


# ------------------------------------------------------------------ one window


def _text(call: Any, h: int, room: int) -> str:
    buffer = C.create_unicode_buffer(room)
    return buffer.value if h and call(h, buffer, room) else ""


def class_of(h: int) -> str:
    """The kind of a window, or of a part of one, as its program calls it."""
    return _text(user32.GetClassNameW, h, 257)


def title_of(h: int) -> str:
    """Never waits: for the windows of others this reads what Windows itself keeps, also when the program hangs."""
    return _text(user32.GetWindowTextW, h, 512)


def owner_of(h: int) -> int:
    return user32.GetWindow(h, OWNER) or 0


def root(h: int) -> int:
    """The whole window that this is a part of."""
    return (user32.GetAncestor(h, GA_ROOT) or h) if h else 0


def process_of(h: int) -> int:
    pid = DWORD()
    user32.GetWindowThreadProcessId(h, C.byref(pid))
    return pid.value


def parts_of(h: int) -> list[int]:
    """All windows inside of this one."""
    found: list[int] = []
    user32.EnumChildWindows(h, WNDENUMPROC(lambda part, _: found.append(part) or 1), 0)
    return found


def program_of(frame: int) -> int:
    """The process of the program in a window. A program from the store has a frame around it that belongs to ApplicationFrameHost.exe. While it is
    minimised it is not in there."""
    inside_it = (h for h in parts_of(frame) if class_of(h).startswith("Windows.UI.Core.")) if class_of(frame) == "ApplicationFrameWindow" else iter(())
    return process_of(next(inside_it, frame))


def path_of(pid: int) -> str:
    """The file of a program, "" when we may not know."""
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)       # works for those above us too
    if not process:
        return ""
    try:
        room, buffer = DWORD(2048), C.create_unicode_buffer(2048)
        return buffer.value if kernel32.QueryFullProcessImageNameW(process, 0, buffer, C.byref(room)) else ""
    finally:
        kernel32.CloseHandle(process)


def age_of(pid: int) -> float:
    """Seconds since it was started; very old when we may not know."""
    process, born, now = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid), C.c_uint64(), C.c_uint64()
    if not process:
        return math.inf
    try:
        if not kernel32.GetProcessTimes(process, *map(C.byref, (born, C.c_uint64(), C.c_uint64(), C.c_uint64()))):
            return math.inf
        kernel32.GetSystemTimeAsFileTime(C.byref(now))
        return (now.value - born.value) / 1e7
    finally:
        kernel32.CloseHandle(process)


def cloaked(h: int) -> bool:
    """Windows calls it visible but does not show it: it is on another virtual desktop, or a store program that sleeps."""
    why = DWORD()
    return dwmapi.DwmGetWindowAttribute(h, CLOAKED, C.byref(why), 4) == 0 and why.value != 0


def visible_rect(h: int) -> Rect | None:
    """What one sees of it, without the invisible border that one can pull at."""
    r = RECT()
    if dwmapi.DwmGetWindowAttribute(h, VISIBLE_BOUNDS, C.byref(r), C.sizeof(r)) == 0 and r.right > r.left:
        return _box(r)
    return _box(r) if user32.GetWindowRect(h, C.byref(r)) else None


def is_shown(h: int) -> bool:
    """Not minimised, not on another virtual desktop, not asleep, and larger than nothing."""
    return bool(user32.IsWindowVisible(h)) and not user32.IsIconic(h) and not cloaked(h) and (r := visible_rect(h)) is not None and r[2] > 1 and r[3] > 1


def _styles(h: int) -> tuple[int, int]:
    return user32.GetWindowLongPtrW(h, STYLE), user32.GetWindowLongPtrW(h, EX_STYLE)


def is_program(h: int) -> bool:
    """Would a person call this a window of a program? The taskbar shows those without an owner; dialogs, which have one, come with a
    title bar. Menus, lists that open, hints and floating bars have none. A program that draws its own frame may have no title bar either
    (Qt gives it the style of a popup), so that alone is no reason. A window may be without a title for a while, or for good: Edge shows
    its welcome in such a one."""
    style, ex = _styles(h)
    bar, owned = style & CAPTION == CAPTION, owner_of(h)
    if ex & (TOOL | NO_ACTIVATE) and not ex & APP or owned and not ex & APP and not bar:
        return False
    cls = class_of(h)
    if not cls or cls in DESKTOP or cls.startswith(OPENED):
        return False
    return bar and not owned and (r := visible_rect(h)) is not None and r[2] > LARGE[0] and r[3] > LARGE[1] or bool(title_of(h))


def is_splash(h: int) -> bool:
    """A picture without anything to close, move or minimise it by."""
    return not _styles(h)[0] & (CAPTION | THICK_FRAME | SYSTEM_MENU | MINIMISES)


def shape(h: int) -> list[Rect]:
    """Where a window takes the mouse and can be seen: its region, if it has one."""
    r = RECT()
    if not user32.IsWindowVisible(h) or _styles(h)[1] & CLICK_THROUGH or not user32.GetWindowRect(h, C.byref(r)):
        return []
    region = gdi32.CreateRectRgn(0, 0, 0, 0)
    try:
        if user32.GetWindowRgn(h, region) == NO_REGION:
            return [_box(r)]
        size = gdi32.GetRegionData(region, 0, None)
        data = C.create_string_buffer(size)
        if not gdi32.GetRegionData(region, size, data):
            return []
        head = RegionData.from_buffer(data)
        return [(r.left + x, r.top + y, w, h_) for x, y, w, h_ in map(_box, (RECT * head.nCount).from_buffer(data, head.dwSize))]
    finally:
        gdi32.DeleteObject(region)


# ------------------------------------------------------------------ all of them


def stack() -> list[int]:
    """Every visible window, also menus and hints, topmost first. Windows on other virtual desktops are among them; Start, search and the menus of the
    taskbar are not. The order is not promised, but Chromium rests on it too (native_window_occlusion_tracker_win.cc)."""
    found: list[int] = []

    def take(h: int, _: int) -> int:
        if user32.IsWindowVisible(h):
            found.append(h)
        return 1
    user32.EnumWindows(WNDENUMPROC(take), 0)
    return found


def clients() -> list[int]:
    """The windows of programs, topmost first, minimised ones too."""
    return [h for h in stack() if is_program(h) and not cloaked(h)]


def front() -> int:
    """The window that has the keyboard, whatever it is; 0 while there is none (that happens for moments when windows change)."""
    return root(user32.GetForegroundWindow() or 0)


def focus() -> int:
    """The part of the window in front that gets the keys, 0 when Windows does not say."""
    info = GUITHREADINFO(cbSize=C.sizeof(GUITHREADINFO))
    return (info.hwndFocus or 0) if user32.GetGUIThreadInfo(0, C.byref(info)) else 0


def active() -> int:
    """The window that has the keyboard, 0 when the desktop itself has it: Start, search, the taskbar, or nothing for a moment."""
    h = front()
    if not h or class_of(h) in DESKTOP:
        return 0
    at = h
    while not is_program(at) and (up := owner_of(at)):  # an open list that has taken the keyboard belongs to its window
        at = up
    return at if is_program(at) else h


# ------------------------------------------------------------------ at a point


def top_at(x: int, y: int, skip: Container[int] = ()) -> int:
    """The whole window that a click at this point reaches, as if those in `skip` were not there. 0: the desktop."""
    found = root(user32.WindowFromPoint(POINT(x, y)) or 0)          # Windows knows best: it also minds holes and shapes
    if found in skip:
        found = next((h for h in stack() if h not in skip and is_shown(h) and any(inside(r, x, y) for r in shape(h))), 0)
    return found if found and class_of(found) not in ICONS else 0


def closed_by(x: int, y: int, scale: float) -> int:
    """The window that a click here most likely closes, 0 when there is none."""
    h = top_at(x, y)
    if not h or not is_program(h):
        return 0
    said = ULONG_PTR()
    if user32.SendMessageTimeoutW(h, HIT_TEST, 0, (y & 0xFFFF) << 16 | x & 0xFFFF, SMTO_ABORTIFHUNG | BLOCK, 20, C.byref(said)) and said.value == CLOSE_BUTTON:
        return h
    r = visible_rect(h)                             # a program that draws its own title bar need not say so
    reach = round(CORNER * scale)
    return h if r and y - r[1] < reach and r[0] + r[2] - x <= reach else 0
