"""What the reader of buttons and the list of programs ask about windows: which there are, which one a point hits, what is open above one.

They live in processes without a Screen, so they ask Windows themselves. Places are real pixels, which is only true after `real_pixels()`:
every process has to call that before anything else.
"""
from __future__ import annotations

import ctypes as C
import time
from typing import Container

from ..system import Rect, inside
from .names_api import EnumProc, dwmapi, text_from, user32
from .names_com import POINT, RECT, UINT

ROOT, OWNER, STYLE, EX_STYLE = 2, 4, -16, -20
LARGE = 120, 60         # px: a window without a title has to be larger than this to be one of a program
CAPTION, TOOL, APP, NO_ACTIVATE, CLICK_THROUGH = 0x00C00000, 0x80, 0x40000, 0x08000000, 0x20
VISIBLE_BOUNDS, CLOAKED = 9, 14                     # of DwmGetWindowAttribute
DEAF_AFTER, DEAF_FOR = 50, 0.5    # milliseconds, seconds
IF_NOT_HUNG = 0x0002 | 0x0001                       # SMTO_ABORTIFHUNG | SMTO_BLOCK

# The desktop itself: its icons, the taskbar, Start, search, the notifications, Alt+Tab. A store program has a frame of the class
# ApplicationFrameWindow around its CoreWindow; a CoreWindow without one belongs to the desktop.
DESKTOP = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
           "MultitaskingViewFrame", "ForegroundStaging", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow", "ControlCenterWindow",
           "Shell_InputSwitchTopLevelWindow", "TaskListThumbnailWnd"}
OPENED = ("Xaml_WindowedPopup", "Microsoft.UI.Content.Popup")      # how the classes of the menus of newer programs begin. Unlike other menus they have a title
CONSOLE, MENU = "ConsoleWindowClass", "#32768"
TIPS = {"tooltips_class32", "SysShadow", "IME", "MSCTFIME UI", "PseudoConsoleWindow"}


def real_pixels() -> None:
    """Windows would otherwise tell this process sizes as if every screen had 100 %."""
    user32.SetProcessDpiAwarenessContext(-4)        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2


# ------------------------------------------------------------------ one window


def class_of(h: int) -> str:
    return text_from(user32.GetClassNameW, h, room=257)


def title_of(h: int) -> str:
    """Never waits: for the windows of others this reads what Windows itself keeps, also when the program hangs."""
    return text_from(user32.GetWindowTextW, h) if h else ""


def owner_of(h: int) -> int:
    return user32.GetWindow(h, OWNER) or 0


def process_of(h: int) -> int:
    """The process that owns a window. For the window of an old console this is its shell, not conhost.exe."""
    pid = UINT()
    user32.GetWindowThreadProcessId(h, C.byref(pid))
    return pid.value


def program_of(frame: int) -> int:
    """The process of the program in a window. A program from the store has a frame around it that belongs to ApplicationFrameHost.exe. While it is
    minimised it is not in there."""
    found = [process_of(frame)]
    if class_of(frame) != "ApplicationFrameWindow":
        return found[0]

    def look(h: int, _: int) -> int:
        if class_of(h).startswith("Windows.UI.Core."):
            found[0] = process_of(h)
            return 0
        return 1

    user32.EnumChildWindows(frame, EnumProc(look), 0)
    return found[0]


def cloaked(h: int) -> bool:
    """Windows calls it visible but does not show it: it is on another virtual desktop, or a store program that sleeps."""
    why = UINT()
    return dwmapi.DwmGetWindowAttribute(h, CLOAKED, C.byref(why), 4) == 0 and why.value != 0


def visible_rect(h: int) -> Rect | None:
    r = RECT()
    if dwmapi.DwmGetWindowAttribute(h, VISIBLE_BOUNDS, C.byref(r), C.sizeof(r)) == 0 and r.right > r.left:
        return r.box
    return r.box if user32.GetWindowRect(h, C.byref(r)) else None


def is_shown(h: int) -> bool:
    """Not minimised, not on another virtual desktop, not asleep, and larger than nothing."""
    if not user32.IsWindowVisible(h) or user32.IsIconic(h) or cloaked(h):
        return False
    r = visible_rect(h)
    return r is not None and r[2] > 1 and r[3] > 1


def is_program(h: int) -> bool:
    """Would a person call this a window of a program? The taskbar shows those without an owner; dialogs, which have one, come with a
    title bar. Menus, lists that open, hints and floating bars have none. A program that draws its own frame may have no title bar either
    (Qt gives it the style of a popup), so that alone is no reason. A window may be without a title for a while, or for good: Edge shows
    its welcome in such a one."""
    ex, bar, owned = user32.GetWindowLongPtrW(h, EX_STYLE), user32.GetWindowLongPtrW(h, STYLE) & CAPTION == CAPTION, owner_of(h)
    if ex & (TOOL | NO_ACTIVATE) and not ex & APP:
        return False
    if owned and not ex & APP and not bar:
        return False
    cls = class_of(h)
    if cls in DESKTOP or cls.startswith(OPENED):
        return False
    return bool(title_of(h)) or (bar or cls.startswith("Chrome_WidgetWin")) and not owned and (r := visible_rect(h)) is not None and r[2] > LARGE[0] and r[3] > LARGE[1]


_deaf: dict[int, float] = {}        # window -> until when its program is not asked again


def hangs(h: int) -> bool:
    """Does its program answer nobody? Windows says so only after 5 s. Until then a question through UI Automation would wait for it, on Windows 11
    even one to other programs. So this asks for nothing at all, and waits no longer than a busy program may take."""
    now = time.monotonic()
    if user32.IsHungAppWindow(h) or now < _deaf.get(h, 0.0):
        return True
    if user32.SendMessageTimeoutW(h, 0, 0, 0, IF_NOT_HUNG, DEAF_AFTER, None):       # WM_NULL
        _deaf.pop(h, None)
        return False
    _deaf[h] = now + DEAF_FOR
    return True


def scale_of(h: int) -> float:
    return (user32.GetDpiForWindow(h) or 96) / 96


# ------------------------------------------------------------------ all of them


def stack() -> list[int]:
    """Every visible top level window, also menus and hints, topmost first. Start, search and the menus of the taskbar are not among them. The
    order is not promised, but Chromium rests on it too, and real machines keep to it."""
    found: list[int] = []

    def take(h: int, _: int) -> int:
        if user32.IsWindowVisible(h):
            found.append(h)
        return 1

    user32.EnumWindows(EnumProc(take), 0)
    return found


def clients() -> list[int]:
    """The windows of programs, topmost first, minimised ones too."""
    return [h for h in stack() if is_program(h) and not cloaked(h)]


def active() -> int:
    """The window that has the keyboard, 0 when the desktop itself has it: Start, search, the taskbar, or nothing for a moment."""
    h = user32.GetForegroundWindow() or 0
    if not h or class_of(h) in DESKTOP:
        return 0
    while not is_program(h) and (up := owner_of(h)):    # an open list that has taken the keyboard belongs to its window
        h = up
    return h


def popups(h: int, skip: Container[int] = ()) -> list[tuple[int, Rect]]:
    """The menus and lists that a program has open above one of its windows, topmost first."""
    pids, found = {process_of(h), program_of(h)}, []
    for w in stack():
        if w == h:
            break
        cls = class_of(w)
        its = process_of(w) in pids or cls == MENU and class_of(h) == CONSOLE       # conhost.exe opens the menu, and the window counts as that of the shell
        if its and w not in skip and cls not in TIPS | DESKTOP and is_shown(w) and not is_program(w):
            r = visible_rect(w)
            if r and r[2] > 16 and r[3] > 16:
                found.append((w, r))
    return found


def above(h: int, skip: Container[int] = ()) -> list[Rect]:
    """The places of the windows of programs that lie over this one."""
    found = []
    for w in clients():
        if w == h:
            return found
        if w not in skip and is_shown(w) and (r := visible_rect(w)):
            found.append(r)
    return []


def top_at(x: int, y: int, skip: Container[int] = ()) -> int:
    """The top level window that a click at this point reaches, as if those in `skip` were not there. 0 when there is none."""
    h = user32.WindowFromPoint(POINT(x, y))
    root = (user32.GetAncestor(h, ROOT) or h) if h else 0
    if root and root not in skip:
        return root                                 # Windows knows best: it also minds holes and shapes
    for w in stack():
        if w in skip or user32.GetWindowLongPtrW(w, EX_STYLE) & CLICK_THROUGH or not is_shown(w):
            continue
        r = visible_rect(w)
        if r and inside(r, x, y):
            return w
    return 0
