"""The windows on a Windows desktop: which there are, which is in front, which one a click reaches, and bringing one forward.

The counterpart of driver/windows.py, with the same names for the same questions. Places are real pixels of the screen; that is only
true after `real_pixels()`, which every process has to call before anything else.
"""
from __future__ import annotations

import ctypes as C
import time
from typing import Callable, Container, NamedTuple

import programs_win
from com import POINT, PTR, RECT, UINT
from winapi import GUITHREADINFO, INPUT, ULONG_PTR, EnumProc, advapi32, dwmapi, kernel32, text_from, user32

Rect = tuple[int, int, int, int]
CORNER = 50             # css px: how far the button that closes a window reaches into it

ROOT, OWNER, STYLE, EX_STYLE = 2, 4, -16, -20
LARGE = 120, 60         # px: a window without a title has to be larger than this to be one of a program
CAPTION, TOOL, APP, NO_ACTIVATE, CLICK_THROUGH = 0x00C00000, 0x80, 0x40000, 0x08000000, 0x20
VISIBLE_BOUNDS, CLOAKED = 9, 14                     # of DwmGetWindowAttribute
RESTORE = 9
HIT_TEST, CLOSE_BUTTON = 0x0084, 20
IF_NOT_HUNG = 0x0002 | 0x0001                       # SMTO_ABORTIFHUNG | SMTO_BLOCK

# The desktop itself: its icons, the taskbar, Start, search, the notifications, Alt+Tab. A store program has a frame of the class
# ApplicationFrameWindow around its CoreWindow; a CoreWindow without one belongs to the desktop.
DESKTOP = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow",
           "MultitaskingViewFrame", "ForegroundStaging", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow", "ControlCenterWindow",
           "Shell_InputSwitchTopLevelWindow", "TaskListThumbnailWnd"}
TASKBARS = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
OPENED = ("Xaml_WindowedPopup", "Microsoft.UI.Content.Popup")      # how the classes of the menus of newer programs begin. Unlike other menus they have a title
SAY_IT_THEMSELVES = {"Command Prompt", "Windows PowerShell", "PowerShell"}
DIALOG, RUN_BOX = "#32770", 12298                  # the box that Win+R opens belongs to the Explorer; this is the number of the field in it
TIPS = {"tooltips_class32", "SysShadow", "IME", "MSCTFIME UI", "PseudoConsoleWindow"}


class Window(NamedTuple):
    xid: int            # its handle; the name is that of the driver's API
    title: str
    app: str            # what a person calls the program, in English: "Google Chrome"
    cls: str
    app_id: str         # the id of the taskbar (AppUserModelID), "" when it has none of its own
    pid: int
    path: str           # the program file, "" when we may not know
    rect: Rect          # what one sees: without the invisible border one can pull at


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
    return bool(title_of(h)) or bar and not owned and (r := visible_rect(h)) is not None and r[2] > LARGE[0] and r[3] > LARGE[1]


def describe(h: int) -> Window | None:
    """None when there is no such window, or no longer."""
    if not h or not user32.IsWindow(h) or (rect := visible_rect(h)) is None:
        return None
    cls, pid = class_of(h), program_of(h)
    path, app_id = programs_win.path_of(pid), programs_win.id_of_window(h) or programs_win.id_of_process(pid)
    app = programs_win.name_of(path, app_id)
    if cls in DESKTOP:
        app = "Windows"                             # the Explorer runs the taskbar too, and that is no window with files
    elif cls == DIALOG and app == "File Explorer" and user32.GetDlgItem(h, RUN_BOX):
        app = "Run"                                 # what is written there is a command, whoever has opened it
    elif cls == "ConsoleWindowClass" and app not in SAY_IT_THEMSELVES:
        app += " (console)"                         # an old console window is called after what runs in it; the guard has to know what it is
    return Window(h, title_of(h), app, cls, app_id, pid, path, rect)


def program_of(frame: int) -> int:
    """The process of the program in a window. A program from the store has a frame around it that belongs to ApplicationFrameHost.exe. While it is
    minimised it is not in there; the id that the frame carries tells its name even then."""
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


# ------------------------------------------------------------------ all of them


def stack() -> list[int]:
    """Every visible top level window, also menus and hints, topmost first. Windows on other virtual desktops are among them; Start, search and
    the menus of the taskbar are not. The order is not promised, but Chromium rests on it too (native_window_occlusion_tracker_win.cc); it is
    promised for FindWindowEx, whose walk breaks off when a window closes meanwhile."""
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


def windows() -> list[Window]:
    return [w for h in clients() if (w := describe(h))]


def active() -> int:
    """The window that has the keyboard, 0 when the desktop itself has it: Start, search, the taskbar, or nothing for a moment."""
    h = user32.GetForegroundWindow() or 0
    if not h or class_of(h) in DESKTOP:
        return 0
    while not is_program(h) and (up := owner_of(h)):    # an open list that has taken the keyboard belongs to its window
        h = up
    return h


def keyboard_in(h: int) -> int:
    """The part of a window that gets the keys, 0 when it does not have them. A program that draws itself has only one part."""
    info = GUITHREADINFO(cbSize=C.sizeof(GUITHREADINFO))
    thread = user32.GetWindowThreadProcessId(h, None)
    return (info.hwndFocus or 0) if user32.GetGUIThreadInfo(thread, C.byref(info)) else 0


def popups(h: int, skip: Container[int] = ()) -> list[tuple[int, Rect]]:
    """The menus and lists that a program has open above one of its windows, topmost first."""
    pids, found = {process_of(h), program_of(h)}, []
    for w in stack():
        if w == h:
            break
        if w not in skip and process_of(w) in pids and class_of(w) not in TIPS and is_shown(w) and not is_program(w):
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


# ------------------------------------------------------------------ at a point


def inside(r: Rect, x: float, y: float) -> bool:
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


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


def on_dock(x: int, y: int, skip: Container[int] = ()) -> bool:
    """Whether a point lies on the taskbar. Since Windows 11 26H2 that may be at any edge of the screen."""
    return class_of(top_at(x, y, skip)) in TASKBARS


def closed_by(x: int, y: int, scale: float, skip: Container[int] = ()) -> int:
    """The window that a click here most likely closes, 0 when there is none."""
    h = top_at(x, y, skip)
    if not h or not is_program(h):
        return 0
    said = ULONG_PTR()
    if user32.SendMessageTimeoutW(h, HIT_TEST, 0, (y & 0xFFFF) << 16 | x & 0xFFFF, IF_NOT_HUNG, 20, C.byref(said)) and said.value == CLOSE_BUTTON:
        return h
    r = visible_rect(h)                             # a program that draws its own title bar need not say so
    reach = round(CORNER * scale)
    return h if r and y - r[1] < reach and r[0] + r[2] - x <= reach else 0


def is_gone(h: int) -> bool:
    """Closed, or put away as some programs do instead."""
    return not user32.IsWindow(h) or not user32.IsWindowVisible(h) or cloaked(h)


# ------------------------------------------------------------------ bringing forward


def poke() -> None:
    """An input that does nothing. Windows lets a process bring a window forward when the last input came from it; after a key or a click of
    the person it did not. PowerToys does the same (FancyZonesWindowUtils::SwitchToWindow). Whoever listens for the person's
    hand has to know this one: it goes into the ledger like every other."""
    nothing = INPUT(type=0)
    user32.SendInput(1, C.byref(nothing), C.sizeof(INPUT))


def activate(h: int, wait: float = 1.0, poke: Callable[[], None] = poke) -> bool:
    """Bring a window to the front and give it the keyboard. True once Windows has done it. It refuses as long as any menu is open. A window of a
    program that runs as administrator takes neither keys nor clicks from us: see `elevated`."""
    if user32.IsIconic(h):
        user32.ShowWindowAsync(h, RESTORE)          # does not wait for a program that hangs
    dialog = user32.GetLastActivePopup(h)
    target = dialog if dialog and user32.IsWindowVisible(dialog) else h      # its open question takes the keys, not the window behind that
    until = time.monotonic() + wait
    while True:
        poke()
        user32.SetForegroundWindow(target)          # when it refuses, the button in the taskbar blinks; what counts is who is in front then
        again = min(until, time.monotonic() + 0.15)
        while True:
            now = user32.GetForegroundWindow() or 0
            if now in (h, target) or now and user32.GetAncestor(now, 3) == h:       # 3: GA_ROOTOWNER
                return True
            if time.monotonic() > again:
                break
            time.sleep(0.01)
        if time.monotonic() > until:
            return False


def let_next_come_forward(poke: Callable[[], None] = poke) -> None:
    """Before starting something: its window may take the keyboard. This ends with the next key or click of the person."""
    poke()
    user32.AllowSetForegroundWindow(0xFFFFFFFF)


# ------------------------------------------------------------------ whom we cannot reach


def hangs(h: int) -> bool:
    return bool(user32.IsHungAppWindow(h))


def elevated(pid: int) -> bool:
    """Runs as administrator, or higher. Windows drops our clicks and keys for its windows without a word."""
    process = kernel32.OpenProcess(0x1000, 0, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not process:
        return True
    token, size, yes = PTR(), UINT(), UINT()
    try:
        if not advapi32.OpenProcessToken(process, 8, C.byref(token)):       # TOKEN_QUERY
            return True                             # one may not even ask: that is an answer
        known = advapi32.GetTokenInformation(token, 20, C.byref(yes), 4, C.byref(size))         # TokenElevation
        return bool(known and yes.value) and not _we_are_elevated()
    finally:
        for h in (token.value, process):
            if h:
                kernel32.CloseHandle(h)


def _we_are_elevated() -> bool:
    token, size, yes = PTR(), UINT(), UINT()
    if not advapi32.OpenProcessToken(PTR(-1), 8, C.byref(token)):           # -1: this process
        return False
    advapi32.GetTokenInformation(token, 20, C.byref(yes), 4, C.byref(size))
    kernel32.CloseHandle(token.value)
    return bool(yes.value)
