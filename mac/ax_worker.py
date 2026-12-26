"""Answers a11y.py from processes of their own: which controls a window has, what is at a point, what has the keyboard.

    python -m mac.ax_worker lists       snapshot
    python -m mac.ax_worker places      at, focused

There are two of them for three reasons. A long reading does not hold up the short questions. A program that hangs holds up
only one, which may be killed at any moment: nothing is kept here but shortcuts. And each asks macOS from its main thread
alone: Apple nowhere says that its accessibility calls may be used from several threads.

Lines of JSON in and out, the same as for the Linux worker:
    {"id": 7, "m": "at", "p": {"x": 900, "y": 700, "skip": [1234]}, "until": <time.monotonic()>}
    {"id": 7, "ok": true, "r": {"value": {...}, "bus": true}}       bus: may we look into other programs at all?

Between questions it looks which program is in front. A new one is asked for its role at once: with that Chrome, Edge,
Firefox and all Electron programs begin to describe their pages, which takes them a moment. Nothing else has to be switched
on. AXManualAccessibility and AXEnhancedUserInterface are left alone on purpose: the first puts Visual Studio Code into its
mode for screen readers, the second disturbs the moving of windows.

It does so only while Khubin is in use: until AWAKE seconds after the last question or `wake`. Since macOS 27.3 a sign in the menu bar
says that a program controls others, and reading counts as that; it must not light up whenever the person merely goes from one program
to the next. A browser, once asked, goes on describing all of its pages for as long as it runs, which costs time and memory.

A process keeps what macOS has told it about the permission when it was started. So this one asks once, and ends when a permission has
changed (or, without one, after a while): a11y.py starts another, and that gets the new answer.
"""
from __future__ import annotations

import json
import os
import select
import sys
import time
import traceback
from typing import Any, Callable

import objc

from . import ax_api as ax
from . import known, permission, windows
from .ax_tree import Clock, Reader
from .windows import MENU_BAR, Shown

PAUSE = 0.25            # seconds between two looks at which program is in front
A_MOMENT = 0.1          # until a program that has just come forward is looked at ahead of any question
AHEAD = 1.0             # that look may take this long, but it ends as soon as a question comes
AWAKE = 60.0            # seconds after the last question in which the next one is prepared for
NOT_YET = 30.0          # seconds after which a reader without permission makes room for one that asks macOS anew: right after the Mac has
                        # started the answer can be "no" for a while, and nobody tells when that is over
TRIES = 60              # a program that is still starting does not answer yet
SMALLEST_POPUP = 16     # points


class Worker:
    def __init__(self, lists: bool, asked: Callable[[], bool]):
        self.lists, self.asked = lists, asked
        self.pid, self.since, self.tries, self.ahead = 0, 0.0, 0, False
        scope = permission.scope_here()
        self.allowed, self.may_look_ahead = scope != "none", scope == "all"     # with "some" macOS may ask the person about each program
        self.last_asked = -AWAKE
        self.last: Reader | None = None                 # for the probe: how many questions the last one took

    # ---------------------------------------------------------------- between questions

    def idle(self) -> None:
        now = time.monotonic()
        if not self.may_look_ahead or now - self.last_asked > AWAKE:
            return
        pid = windows.front_pid()
        if pid != self.pid:
            self.pid, self.since, self.tries, self.ahead = pid, now, 0, False
        if not pid:
            return
        if 0 <= self.tries < TRIES:
            self.tries += 1
            ax.patience(0.5)
            try:
                if ax.get(ax.app(pid), "AXRole"):
                    self.tries = -1                     # done: it knows now that somebody wants to know
            except (ax.NoAnswer, ax.NotAllowed):
                pass
        elif self.lists and not self.ahead and now - self.since > A_MOMENT:
            self.ahead = True                           # the first reading of a window takes the longest: programs keep what they have made
            ax.patience(0.5)
            self.snapshot(Clock(now + AHEAD, self.asked), windows.active(), 60, [])

    # ---------------------------------------------------------------- questions

    def wake(self, clock: Clock) -> bool:
        """The person has just opened the bar or begins to speak: look at the program in front now, so that it is ready when they have
        said what they want."""
        return True

    def snapshot(self, clock: Clock, xid: int, limit: int, skip: list[int]) -> list[dict]:
        shown = windows.on_screen()
        front = next((s for s in shown if s.number == xid), None)
        pid = front.pid if front else windows.front_pid()
        id_, _, folder = windows.program(pid)
        app, screen, more = ax.app(pid), _around(windows.screens()), []
        window = ax.window(app, xid, front.rect) if front else None
        if window is None:
            more += ax.some(app, "AXChildren", 0, 20) or []             # the icons on the desktop, when the Finder is in front
            if dock := next((s.pid for s in shown if windows.program(s.pid)[0] == known.DOCK), 0):
                more += ax.some(ax.app(dock), "AXChildren", 0, 5) or []
        r = self.last = Reader(ax, clock, known.sort_of(id_, folder))
        return r.snapshot(app, window, popups_of(shown, front, pid, skip), covering(shown, front, screen, skip), screen, limit, more,
                          any(s.layer == MENU_BAR and s.rect[3] < 60 for s in shown))

    def at(self, clock: Clock, x: int, y: int, skip: list[int]) -> dict:
        shown = windows.on_screen()
        number = windows.top_at(x, y, skip, shown)
        hit = next((s for s in shown if s.number == number), None)
        id_, name, folder = windows.program(hit.pid) if hit else ("", "", "")
        r = self.last = Reader(ax, clock, known.sort_of(id_, folder))
        if hit and (found := r.at(ax.app(hit.pid), x, y)):
            return {**found, "app": name, "window": _title(shown, hit)}
        # The menu bar is drawn by the window server but belongs to the program in front, the inside of a Save dialog may belong to
        # another program than its window, and the desktop with its icons is not in the list. macOS finds these; it could also find
        # our own drawing on top.
        el = ax.at(ax.everything(), x, y)
        pid = ax.pid_of(el) if el is not None else 0
        found = r.describe(el) if pid and pid not in {s.pid for s in shown if s.number in skip} else {}
        front = windows.main_of(shown, pid)
        return {**found, "app": windows.program(pid)[1], "window": front.title if front else ""} if found else {}

    def focused(self, clock: Clock, skip: list[int]) -> dict:
        shown = windows.on_screen()
        pid, ours = windows.keyboard_pid(), {s.pid for s in shown if s.number in skip}
        if pid in ours:                                 # our own bar has the keyboard; the program behind it gets it back
            pid = next((s.pid for s in windows.of_programs(shown, skip) if s.pid not in ours), 0)
        if not pid:
            return {}
        id_, name, folder = windows.program(pid)
        r = self.last = Reader(ax, clock, known.sort_of(id_, folder))
        found = r.focused(ax.app(pid))
        front = windows.main_of(shown, pid)
        return {**found, "app": name, "window": front.title if front else ""} if found else {}


def popups_of(shown: list[Shown], front: Shown | None, pid: int, skip: list[int]) -> list[windows.Rect]:
    """Menus, popovers, lists of suggestions: what a program shows above its window in front, topmost first."""
    above = shown[:shown.index(front)] if front else [s for s in shown if s.layer not in windows.OURS_TO_USE]
    return [s.rect for s in above if s.pid == pid and s.number not in skip and s.layer != MENU_BAR and min(s.rect[2:]) >= SMALLEST_POPUP][:6]


def covering(shown: list[Shown], front: Shown | None, screen: windows.Rect, skip: list[int]) -> list[windows.Rect]:
    """What other programs have in front of the window. One that is as large as the screen is left out: that is a drawing through
    which one sees and clicks, or the Dock, whose window may be so large."""
    above = shown[:shown.index(front)] if front else []
    return [s.rect for s in above if s.pid != front.pid and s.number not in skip and 0 <= s.layer < MENU_BAR and s.alpha > 0.3
            and s.rect[2] * s.rect[3] < 0.5 * screen[2] * screen[3]]


def _title(shown: list[Shown], hit: Shown) -> str:
    """A sheet or a menu has no title; the window below it has."""
    front = windows.main_of(shown, hit.pid)
    return hit.title or (front.title if front else "")


def _around(rects: list[windows.Rect]) -> windows.Rect:
    """One box around all screens."""
    x0, y0 = min(r[0] for r in rects), min(r[1] for r in rects)
    return x0, y0, max(r[0] + r[2] for r in rects) - x0, max(r[1] + r[3] for r in rects) - y0


# ------------------------------------------------------------------ the process


def main() -> int:
    from khubin.wire import Conn
    conn, fd, waiting, born = Conn(), sys.stdin.fileno(), b"", time.monotonic()
    permission.Watch(lambda: os._exit(0)).start()       # first, so that nothing is missed between the question and the watch
    worker = Worker("lists" in sys.argv[1:], lambda: bool(select.select([fd], [], [], 0)[0]))
    methods = {"snapshot": worker.snapshot, "at": worker.at, "focused": worker.focused, "wake": worker.wake}

    def answer(m: dict) -> Any:
        worker.last_asked, clock = time.monotonic(), Clock(m["until"])
        if clock.over() or not worker.allowed:
            return None                                 # nobody waits for it any more, or there is nothing to be had
        ax.patience(clock.left())
        try:
            return methods[m["m"]](clock, **m["p"])
        except (ax.NoAnswer, ax.NotAllowed):
            return None
        except Exception:                               # one strange window must not end the reader
            traceback.print_exc()
            return None

    conn.event("ready", bus=worker.allowed)
    while worker.allowed or time.monotonic() - born < NOT_YET:
        # Without a run loop nobody else throws away what macOS has lent us. Whatever is made in here goes at its end.
        with objc.autorelease_pool():
            if not worker.asked() and not select.select([fd], [], [], PAUSE)[0]:
                try:
                    worker.idle()
                except (ax.NoAnswer, ax.NotAllowed):
                    pass
                continue
            data = os.read(fd, 1 << 16)
            if not data:
                return 0
            *lines, waiting = (waiting + data).split(b"\n")
            for line in lines:
                if line.strip():
                    m = json.loads(line)
                    conn.answer(m["id"], {"value": answer(m), "bus": worker.allowed})
    return 0


if __name__ == "__main__":
    sys.exit(main())
