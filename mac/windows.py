"""The windows on the screen: which there are, which is in front, which one a click reaches, and bringing one forward.

    windows()                -> [Window(xid=1234, title="Inbox", cls="Google Chrome", ...), ...], topmost first
    active()                 -> the number of the window that has the keyboard, 0 for none
    top_at(x, y, skip)       -> the number of the window that a click there reaches
    activate(1234)           -> True once it is really in front

All places are points of the screen, not pixels: a Retina picture has two or more pixels for each. (0, 0) is the upper left
corner of the main screen, other screens may lie at negative places. A window's number is macOS's own (CGWindowID); it is
called xid here because the rest of Khubin calls it so. Titles are only told to a program that may record the screen.
"""
from __future__ import annotations

import time
from functools import lru_cache
from typing import Any, Collection, Iterable, NamedTuple

from . import bundles, processes, skylight
from .known import DOCK, NO_PROGRAMS, WINDOW_MANAGER

Rect = tuple[int, int, int, int]
# Layers, from CGWindowLevel.h. What lies on one of the first three is an ordinary window, a palette or a question.
NORMAL, FLOATING, QUESTION, MENU_BAR, MENU = 0, 3, 8, 24, 101
OURS_TO_USE = (NORMAL, FLOATING, QUESTION)
# The layers of what Mission Control and its relatives draw. Seen on 15.8.3 and 26.7.3: the Dock on 18; on 27.0.1: WindowManager on 14 and 19
# (AltTab: 18 for "Show Desktop"); on 27.2, by a user of yabai: 17 and 19.
OVERVIEWS = {DOCK: {18}, WINDOW_MANAGER: {14, 17, 18, 19}}
# This part of macOS draws the questions where to open and to save, in windows of its own, for programs in the sandbox and for others too.
PANELS = "com.apple.appkit.xpc.openAndSavePanelService"
SMALL = 40                      # points; nobody works in a smaller window, but macOS has many of them
CORNER = (36, 40)               # points: how far the button that closes a window reaches into it, from its upper LEFT corner
LOOK_AGAIN = 0.15               # seconds after which macOS may have put another window on top once more
PATIENCE = 0.25                 # seconds that a program gets for each answer while its window is brought forward; else it would be six


class Shown(NamedTuple):
    """One line of the window server's list."""
    number: int
    pid: int
    layer: int
    rect: Rect
    title: str
    alpha: float = 1.0


class Window(NamedTuple):
    xid: int
    title: str
    instance: str               # "com.google.Chrome"
    cls: str                    # "Google Chrome": the name of its folder, the same in every language
    app_id: str
    pid: int
    rect: Rect

    @property
    def app(self) -> str:
        """What the core calls the program."""
        return self.cls or self.instance


# ------------------------------------------------------------------ the list


def on_screen() -> list[Shown]:
    """Everything that is drawn at this moment, topmost first: also menus, the Dock, the menu bar and our own windows, but not
    what is minimised, hidden or on another Space."""
    import objc
    import Quartz
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    with objc.autorelease_pool():               # this is asked many times a second by threads that never end
        return [s for w in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or () if (s := _shown(w)).alpha > 0]


def screens() -> list[Rect]:
    """The main screen first."""
    import Quartz
    main = Quartz.CGMainDisplayID()
    err, ids, count = Quartz.CGGetActiveDisplayList(16, None, None)
    found = []
    for display in sorted((ids or ())[:count] if not err else [main], key=lambda i: i != main):
        (x, y), (w, h) = Quartz.CGDisplayBounds(display)
        found.append((round(x), round(y), round(w), round(h)))
    return found


def _shown(w: Any) -> Shown:
    at = w.get("kCGWindowBounds") or {}
    rect = tuple(round(float(at.get(key, 0))) for key in ("X", "Y", "Width", "Height"))
    return Shown(int(w["kCGWindowNumber"]), drawn_for(int(w["kCGWindowOwnerPID"])), int(w.get("kCGWindowLayer", 0)), rect,
                 str(w.get("kCGWindowName") or ""), float(w.get("kCGWindowAlpha", 1)))


@lru_cache(512)
def _drawn_for(pid: int, second: int) -> int:
    return skylight.works_for(pid) if PANELS in processes.path(pid) else pid


def drawn_for(pid: int) -> int:
    """The program that a window belongs to for the person who sees it. The question where to save is TextEdit's, whoever draws it: its
    buttons are in the tree of TextEdit as well, and without this it would count as another program's window that lies over them."""
    return _drawn_for(pid, int(time.monotonic() // 60))


@lru_cache(512)
def _program(pid: int, second: int) -> tuple[str, str, str]:
    """(id, name, folder) of a program. Numbers of processes are used again some day, hence `second`."""
    path = processes.path(pid)
    folder = bundles.around(path)
    b = bundles.read(folder) if folder else None
    return (b.id, b.name, folder) if b else ("", path.rsplit("/", 1)[-1], path)


def program(pid: int) -> tuple[str, str, str]:
    return _program(pid, int(time.monotonic() // 60))


def of_programs(shown: Iterable[Shown], skip: Collection[int] = ()) -> list[Shown]:
    """The windows a person works in, topmost first."""
    return [s for s in shown if s.layer in OURS_TO_USE and min(s.rect[2:]) >= SMALL and s.number not in skip
            and program(s.pid)[0] not in NO_PROGRAMS]


def as_window(s: Shown) -> Window:
    id_, name, _ = program(s.pid)
    return Window(s.number, s.title, id_, name, id_, s.pid, s.rect)


def windows(skip: Collection[int] = ()) -> list[Window]:
    return [as_window(s) for s in of_programs(on_screen(), skip)]


def describe(xid: int) -> Window | None:
    """None when there is no such window on the screen."""
    return next((as_window(s) for s in on_screen() if s.number == xid), None)


def is_shown(xid: int) -> bool:
    return any(s.number == xid for s in on_screen())


def overview_is_open() -> bool:
    """Mission Control and its relatives: every window is only a small picture then. Going from one desktop to another shows the same
    windows for a moment, so whoever has to be sure looks again after a third of a second."""
    def shield(s: Shown) -> bool:
        id_ = program(s.pid)[0]
        # Stage Manager's small pictures (66 by 82 points) can lie on the same layers although nothing is open.
        return s.layer in OVERVIEWS.get(id_, ()) and (id_ == DOCK or s.rect[2] > 600)
    return any(map(shield, on_screen()))


# ------------------------------------------------------------------ which one


def inside(r: Rect, x: float, y: float) -> bool:
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


def main_of(shown: Iterable[Shown], pid: int) -> Shown | None:
    """The window of a program that one would say is in front. A sheet ("Save changes?") and a popover are windows of their own
    without a title, and lie above the one they belong to. Then that one is meant, because it has the title."""
    its = [s for s in shown if s.pid == pid and s.layer in OURS_TO_USE and min(s.rect[2:]) >= SMALL]
    if not its:
        return None
    # A palette (colours, fonts, tools) always lies on top, but the work goes on in the window below it.
    first = next((s for s in its if s.layer != FLOATING), its[0])
    if first.title or first.layer == QUESTION:
        return first
    x, y = first.rect[0] + first.rect[2] / 2, first.rect[1] + first.rect[3] / 2
    return next((s for s in its[its.index(first) + 1:] if s.title and s.layer != FLOATING and inside(s.rect, x, y)), first)


def front_pid() -> int:
    """The program that the menu bar belongs to."""
    if pid := skylight.front_pid():
        return drawn_for(pid)
    from AppKit import NSWorkspace
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return app.processIdentifier() if app else 0


def keyboard_pid() -> int:
    """The program that gets the keys. Usually the one in front, but Spotlight and our own bar take them without coming to the
    front."""
    return drawn_for(skylight.key_pid()) or front_pid()


def active(shown: list[Shown] | None = None) -> int:
    """0 when the program in front has no window here, as the Finder when one has clicked on the desktop."""
    front = main_of(shown if shown is not None else on_screen(), front_pid())
    return front.number if front else 0


def top_at(x: float, y: float, skip: Collection[int] = (), shown: list[Shown] | None = None) -> int:
    """As if the windows in `skip` were not there. 0 when there is none."""
    below = 0
    for _ in range(8):
        found = skylight.window_at(x, y, below)
        if found is None:
            break
        if found[0] not in skip:
            return found[0]
        below = found[0]
    return first_at(shown if shown is not None else on_screen(), x, y, skip)


def first_at(shown: Iterable[Shown], x: float, y: float, skip: Collection[int] = ()) -> int:
    """The same from the list alone. It cannot tell which windows let clicks through. The Dock's window may be as large as the
    whole screen, so it only counts when nothing else is there."""
    there = [s for s in shown if s.number not in skip and s.alpha > 0.05 and inside(s.rect, x, y)]
    return next((s.number for s in there if program(s.pid)[0] != DOCK), there[0].number if there else 0)


def on_dock(x: float, y: float) -> bool:
    found = skylight.window_at(x, y)
    return bool(found and found[1] and program(found[1])[0] == DOCK)


def closed_by(x: float, y: float, skip: Collection[int] = ()) -> int:
    """The window that a click here most likely closes. The red button is in the upper left corner, unlike on Linux and
    Windows. 0 when there is none."""
    for s in of_programs(on_screen(), skip):
        if inside(s.rect, x, y):
            return s.number if x - s.rect[0] < CORNER[0] and y - s.rect[1] < CORNER[1] else 0
    return 0


# ------------------------------------------------------------------ bringing one forward


def activate(xid: int, wait: float = 1.0) -> bool:
    """Bring a window to the front and give it the keyboard. True once that has happened.

    Since macOS 14 a program in the background can only ask for this with the public calls, and macOS may say no. A program
    that may use accessibility can do more, so that comes first, and the window server's own call last."""
    s = next((s for s in on_screen() if s.number == xid), None)
    pid = s.pid if s else _owner(xid)
    if not pid:
        return False
    until = time.monotonic() + wait
    for step in (_through_accessibility, _through_appkit, _through_window_server):
        if is_front(xid, pid):
            break
        step(pid, xid)
        if _wait(xid, pid, min(until, time.monotonic() + wait / 3)):
            break
    if not is_front(xid, pid):
        return False
    time.sleep(LOOK_AGAIN)                      # another window of the program that was in front sometimes jumps back on top
    if not is_front(xid, pid):
        _raise(pid, xid)
    return is_front(xid, pid) and _gets_the_keys(pid, xid)


def is_front(xid: int, pid: int) -> bool:
    """Its program is in front, and so is this window: only its own sheets and popovers lie above it, and palettes that always
    stay on top."""
    if front_pid() != pid:
        return False
    shown = of_programs(on_screen())
    me = next((s for s in shown if s.number == xid), None)
    if me is None:
        return False
    level = [s for s in shown if s.layer == me.layer]           # what lies on a higher one is always above it, and says nothing
    first = main_of(level, pid)
    return bool(first and first.number == xid and (me.layer != NORMAL or level[0].pid == pid))


def _accessibility() -> Any:
    """Loaded only when a window is brought forward: most of this file does without."""
    from . import ax_api
    ax_api.patience(PATIENCE)
    return ax_api


def _gets_the_keys(pid: int, xid: int) -> bool:
    """On top is not enough: another window of the same program could still get what is typed. True when nobody can tell."""
    ax = _accessibility()
    try:
        now = ax.get(ax.app(pid), "AXFocusedWindow")
        if now is None or ax.number(now) in (0, xid):
            return True
        if ax.get(now, "AXRole") == "AXSheet" or (window := ax.window(ax.app(pid), xid)) is None:
            return True                         # its own sheet has them, and that is as it should be
        ax.put(ax.app(pid), "AXFocusedWindow", window)
        time.sleep(0.05)
        now = ax.get(ax.app(pid), "AXFocusedWindow")
        return now is not None and ax.number(now) == xid
    except (ax.NoAnswer, ax.NotAllowed):
        return True


def _wait(xid: int, pid: int, until: float) -> bool:
    while time.monotonic() < until:
        if is_front(xid, pid):
            return True
        time.sleep(0.02)
    return False


def _owner(xid: int) -> int:
    """The program of a window that is minimised or on another Space. Only the full list still has those: asking for the one
    window (kCGWindowListOptionIncludingWindow) leaves them out."""
    import Quartz
    found = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, Quartz.kCGNullWindowID) or ()
    return next((drawn_for(int(w["kCGWindowOwnerPID"])) for w in found if int(w["kCGWindowNumber"]) == xid), 0)


def _raise(pid: int, xid: int) -> bool:
    ax = _accessibility()
    try:
        window = ax.window(ax.app(pid), xid)
        if window is None:
            return False
        ax.put(window, "AXMinimized", False)    # an error when it is not minimised, and that is as well
        ax.put(window, "AXMain", True)
        return ax.act(window, "AXRaise")
    except (ax.NoAnswer, ax.NotAllowed):
        return False


def _through_accessibility(pid: int, xid: int) -> None:
    ax = _accessibility()
    _raise(pid, xid)
    try:
        ax.put(ax.app(pid), "AXFrontmost", True)
    except (ax.NoAnswer, ax.NotAllowed):
        pass


def _through_appkit(pid: int, xid: int) -> None:
    from AppKit import NSRunningApplication
    if app := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid):
        app.activateWithOptions_(0)             # NSApplicationActivateIgnoringOtherApps has no effect since macOS 14


def _through_window_server(pid: int, xid: int) -> None:
    if skylight.to_front(pid, xid):
        _raise(pid, xid)                        # in this order: the program first, then the window among its others


# ------------------------------------------------------------------ our own windows


class Own:
    """Khubin's own windows. The AI neither sees them nor clicks on them, and what happens in them is no takeover.

    Two things of the Linux version are not here. A window can only be made transparent for clicks by the process it belongs to
    (NSWindow.ignoresMouseEvents), so whoever clicks has to ask the bar's process for that. And the bar should be a panel that
    does not activate Khubin (NSWindowStyleMaskNonactivatingPanel): then the program behind it stays in front all the time, and
    gets its keys back as soon as the panel gives them up."""

    def __init__(self) -> None:
        self.windows: frozenset[int] = frozenset()
        self.bars: tuple[int, ...] = ()
        self.overlay = 0
        self.last_front = 0             # the window that was in front before one of ours

    def set(self, windows: Iterable[int], bars: Iterable[int], overlay: int) -> None:
        self.bars, self.overlay = tuple(b for b in bars if b), overlay or 0
        self.windows = frozenset(w for w in (*windows, *self.bars, self.overlay) if w)

    def pids(self, shown: Iterable[Shown]) -> set[int]:
        return {s.pid for s in shown if s.number in self.windows}

    def is_at(self, x: float, y: float) -> bool:
        """Is one of our ordinary windows there, the settings for instance? They are for the person only."""
        floating = {*self.bars, self.overlay}
        ordinary = self.windows - floating
        return bool(ordinary) and top_at(x, y, floating) in ordinary

    def have_keyboard(self) -> bool:
        return keyboard_pid() in self.pids(on_screen())

    def front(self) -> int:
        """The window in front, as if ours were not there; 0 when the desktop has the keyboard."""
        shown = on_screen()
        now = active(shown)
        if now not in self.windows:
            self.last_front = now or self.last_front
            return now
        theirs = [s.number for s in of_programs(shown, self.windows)]
        return self.last_front if self.last_front in theirs else next(iter(theirs), 0)

    def give_back(self) -> None:
        """If one of ours is in front, the program that was there before comes back."""
        if active() in self.windows and (front := self.front()):
            activate(front)
