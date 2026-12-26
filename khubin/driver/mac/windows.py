"""The windows on the screen: which there are, which is in front, which one a click reaches, and bringing one forward.

Everything here counts in points of the whole desktop. A window's id is the number that macOS gives it (CGWindowID). Titles are only told to a program that
may record the screen.
"""
from __future__ import annotations

import threading
import time
from typing import Callable, Container, Iterable, NamedTuple

import objc
import Quartz as Q

from . import ax, skylight, whose
from .whose import DOCK, NO_PROGRAMS, ONLY_FOR_THE_PERSON

Rect = tuple[float, float, float, float]
NORMAL, FLOATING, QUESTION = 0, 3, 8            # CGWindowLevel.h: ordinary windows, palettes, questions of a whole program
WORK = (NORMAL, FLOATING, QUESTION)
SMALL = 40                      # points; nobody works in a smaller window, but macOS has many of them
CORNER = (36, 40)               # points: how far the button that closes a window reaches into it, from its upper LEFT corner
AS_IT_IS = 0.004                # seconds for which the list counts: one question asks for it several times
LOOK_AGAIN = 0.15               # seconds after which macOS may have put another window on top once more


class Shown(NamedTuple):
    """One line of the window server's list."""
    number: int
    pid: int
    layer: int
    rect: Rect
    title: str
    alpha: float


def _shown(w: dict) -> Shown:
    at = w["kCGWindowBounds"]
    return Shown(int(w["kCGWindowNumber"]), whose.drawn_for(int(w["kCGWindowOwnerPID"])), int(w["kCGWindowLayer"]),
                 (float(at["X"]), float(at["Y"]), float(at["Width"]), float(at["Height"])), str(w.get("kCGWindowName") or ""), float(w["kCGWindowAlpha"]))


_last: tuple[float, list[Shown]] = (0.0, [])
_asking = threading.Lock()


def on_screen() -> list[Shown]:
    """All that is drawn at this moment, topmost first: also menus, the Dock, the menu bar and our own windows, but nothing that is minimised,
    hidden or on another Space."""
    at, found = _last
    return found if time.monotonic() - at < AS_IT_IS else look()


def look() -> list[Shown]:
    global _last
    options = Q.kCGWindowListOptionOnScreenOnly | Q.kCGWindowListExcludeDesktopElements
    with _asking, objc.autorelease_pool():      # this is asked many times a second by threads that never end
        found = [_shown(w) for w in Q.CGWindowListCopyWindowInfo(options, Q.kCGNullWindowID) or ()]
        _last = time.monotonic(), found
    return found


def keep_looking(wanted: Callable[[], bool]) -> None:
    """For a process in which nobody may wait for the list: it takes 2 ms, but 100 when the computer has much to do. From now on another thread asks for it
    now and then, and everybody else gets what that one knows."""
    global AS_IT_IS
    AS_IT_IS = 1.0

    def run() -> None:
        while True:
            if wanted():
                look()
                active()                        # so that it is known whose the processes are
            time.sleep(0.25)                    # seldom: while this thread computes, the one that hears the person has to wait
    threading.Thread(target=run, name="windows", daemon=True).start()


def anywhere(number: int) -> Shown | None:
    """Also one that is minimised or on another Space. Only the full list has those."""
    if s := next((s for s in on_screen() if s.number == number), None):
        return s
    with objc.autorelease_pool():
        all_ = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionAll, Q.kCGNullWindowID) or ()
        return next((_shown(w) for w in all_ if int(w["kCGWindowNumber"]) == number), None)


def inside(r: Rect, x: float, y: float) -> bool:
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


def of_programs() -> list[Shown]:
    """The windows a person works in, topmost first, ours included."""
    return [s for s in on_screen() if s.layer in WORK and s.alpha > 0 and min(s.rect[2:]) >= SMALL and whose.program(s.pid).id not in NO_PROGRAMS]


def of_whole(s: Shown, among: Iterable[Shown]) -> Shown:
    """A sheet ("Save changes?"), a popover and the suggestions below an address are windows of their own without a title, over the one that they
    belong to. That one, or the window itself."""
    if s.title or s.layer != NORMAL:
        return s
    x, y = s.rect[0] + s.rect[2] / 2, s.rect[1] + s.rect[3] / 2
    its = [b for b in among if b.pid == s.pid]
    below = its[its.index(s) + 1:] if s in its else []
    return next((b for b in below if b.title and b.layer == NORMAL and inside(b.rect, x, y)), s)


def front_pid() -> int:
    """The program that the menu bar belongs to. When macOS itself asks the person something, that has the keys."""
    asks = skylight.key_pid()
    return asks if asks and whose.program(asks).id in ONLY_FOR_THE_PERSON else whose.drawn_for(skylight.front_pid())


def active() -> int:
    """0 when the program in front has no window here, as the Finder when one has clicked on the desktop."""
    all_, pid = of_programs(), front_pid()
    its = [s for s in all_ if s.pid == pid]
    # A palette (colours, tools) always lies on top, but the work goes on in the window below it.
    first = next((s for s in its if s.layer != FLOATING), its[0] if its else None)
    return of_whole(first, all_).number if first else 0


def top_at(x: float, y: float, skip: Container[int] = ()) -> int:
    """As if the windows in `skip` were not there. The window server knows which windows let clicks through. 0 for the desktop."""
    below = 0
    for _ in range(12):
        if (found := skylight.window_at(x, y, below)) is None:
            break
        if found[0] not in skip:
            # The picture of the desktop and its icons are windows too, but not in the list. Asked only where it may be one of them: the list takes
            # longer than all the rest, and the person who has just moved the mouse is waiting for our hands to stop.
            draws = whose.program(found[1]).id in (*NO_PROGRAMS, whose.FINDER, "")
            return found[0] if not draws or any(s.number == found[0] for s in on_screen()) else 0
        below = found[0]
    # The list alone cannot tell which let clicks through. The Dock's may be as large as the screen, so it only counts when nothing else is there.
    there = [s for s in on_screen() if s.number not in skip and s.alpha > 0.05 and inside(s.rect, x, y)]
    return next((s.number for s in there if whose.program(s.pid).id != DOCK), there[0].number if there else 0)


def on_dock(x: float, y: float) -> bool:
    top = top_at(x, y)
    return any(s.number == top and whose.program(s.pid).id == DOCK for s in on_screen())


def closed_by(x: float, y: float) -> int:
    top = top_at(x, y)
    s = next((s for s in of_programs() if s.number == top), None)
    return s.number if s and x - s.rect[0] < CORNER[0] and y - s.rect[1] < CORNER[1] else 0


# ------------------------------------------------------------------ bringing one forward


def is_front(number: int) -> bool:
    """Its program is in front, and of that program this window, or one that it belongs to."""
    all_ = of_programs()
    me = next((s for s in all_ if s.number == number), None)
    return me is not None and me.pid == front_pid() and (me.layer != NORMAL or of_whole(me, all_).number == active())


def activate(number: int, wait: float) -> bool:
    """Since macOS 14 a program in the background can only ask for this with the public calls, and macOS may say no. Whoever may use
    accessibility can do more, so that comes first, and the window server's own call last."""
    s = anywhere(number)
    if s is None:
        return False
    until = time.monotonic() + wait
    for step in (_through_accessibility, _through_window_server, _through_appkit):
        if is_front(number):
            break
        step(s.pid, number)
        _wait(lambda: is_front(number), min(until, time.monotonic() + wait / 3))
    if not is_front(number):
        return False
    if not _wait(lambda: not is_front(number), time.monotonic() + LOOK_AGAIN):          # what was in front before sometimes jumps back on top
        return True
    _raise(s.pid, number)
    return _wait(lambda: is_front(number), time.monotonic() + LOOK_AGAIN)


def _wait(what: Callable[[], bool], until: float) -> bool:
    while not (there := what()) and time.monotonic() < until:
        time.sleep(0.01)
    return there


def _raise(pid: int, number: int) -> None:
    if (w := ax.window(ax.app(pid), number)) is not None:
        ax.put(w, "AXMinimized", False)         # an error when it is not minimised, and that is as well
        ax.put(w, "AXMain", True)
        ax.lift(w)


def _through_accessibility(pid: int, number: int) -> None:
    ax.put(ax.app(pid), "AXHidden", False)
    _raise(pid, number)
    ax.put(ax.app(pid), "AXFrontmost", True)


def _through_window_server(pid: int, number: int) -> None:
    if skylight.to_front(pid, number):
        _raise(pid, number)                     # in this order: the program first, then the window among its others


def _through_appkit(pid: int, number: int) -> None:
    from AppKit import NSRunningApplication
    if app := NSRunningApplication.runningApplicationWithProcessIdentifier_(pid):
        app.activateWithOptions_(0)


# ------------------------------------------------------------------ what has the keys without being in front

OVERVIEWS = {DOCK: (18,), whose.WINDOW_MANAGER: (18, 19)}               # the layers of Mission Control: of the Dock up to macOS 26, then of WindowManager


def mission_control() -> bool:
    """Every window is only a small picture then. On some Macs small pictures of Stage Manager lie on the same layer although nothing is open."""
    screens = [Q.CGDisplayBounds(d).size for d in Q.CGGetActiveDisplayList(16, None, None)[1] or ()]
    return any(s.layer in OVERVIEWS.get(whose.program(s.pid).id, ()) and any(s.rect[2] >= d.width - 1 and s.rect[3] >= d.height - 1 for d in screens)
               for s in on_screen())


def spotlight() -> bool:
    """Or anything else of macOS that has taken the keys and floats above the windows of a program that is still the one in front: the overview of all
    programs, which is a part of Spotlight since macOS 26, and Siri, of which Spotlight is a part since 27."""
    keys = skylight.key_pid()
    return bool(keys) and keys != front_pid() and whose.path(keys).startswith("/System/") and any(
        s.pid == keys and s.layer > NORMAL and s.rect[2] > 200 and s.alpha > 0 for s in on_screen())
