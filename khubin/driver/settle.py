"""Waits until the screen has reacted to a step and has come to rest.

Pictures are compared whole, about thirty times a second; two equal 4K pictures take 2 ms. What keeps moving in one
place (a video, a spinner, a blinking caret) is told apart from a page that is still being built: it is learned and then
left out. Our own bar and the marker at the pointer are left out as well.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

import numpy as np

from .apps import WITHOUT_KEYBOARD
from .own import Own
from .stop import Stop

if TYPE_CHECKING:
    from .system import Rect, Screen

CELL = 60                       # screen px; the screen is judged in squares of this size
MARKER = 64                     # css px around the mouse in which the bar's process draws the AI's arrow and its ring
BESIDE_BAR = 40                 # screen px around our bar that are not judged either: its shadow
ARROW_FLIES = 0.35              # seconds in which the AI's arrow, and its trail, are on their way after the mouse, which goes in one step


@dataclass(frozen=True)
class Patience:
    begin: float                # how long to wait for anything to happen at all
    quiet: float                # how long nothing may move
    most: float


BETWEEN = {                     # between two steps of one answer
    "click": Patience(0.12, 0.05, 0.45), "key": Patience(0.05, 0.03, 0.25), "type": Patience(0.03, 0.02, 0.20),
    "enter": Patience(0.30, 0.10, 1.2), "scroll": Patience(0.05, 0.05, 0.35), "open": Patience(8.0, 0.25, 12.0),
    "url": Patience(1.5, 0.35, 7.0), "wait": Patience(0.0, 0.25, 3.0),
}
FINAL = {                       # before the next picture for the AI. Whoever looks after typing expects a list of suggestions, and
    # that comes in two steps: the box below the field at once, the names when the server has answered, some 0.6 s later
    "click": Patience(0.35, 0.26, 3.0), "key": Patience(0.28, 0.18, 2.5), "type": Patience(0.45, 0.70, 2.0),
    "enter": Patience(0.80, 0.32, 5.0), "scroll": Patience(0.12, 0.14, 1.5), "open": Patience(8.0, 0.40, 12.0),
    "url": Patience(1.8, 0.50, 8.0), "wait": Patience(0.0, 0.40, 6.0),
}
PERHAPS = Patience(2.5, 0.40, 8.0)  # after a click on a program in the dock or on a file: a program may have to start first
WINDOWS_COME_AND_GO = 0.9       # seconds a program may take to close or open a window after the key for it
PERHAPS_A_WINDOW = 0.6          # the same between two steps, after a key like Ctrl+S that often opens none
UNSEEN = 1.5                    # seconds that a new window may take until it can be seen
STARTING = 3.0                  # seconds after its window has come in which a program that is still at work is waited for
MUCH = 0.02                     # share of the screen that changes when something happens; a highlighted icon is less
A_LOT = 0.12                    # the same after a double click on a file: a row that is marked in a wide window is no reaction yet
FEW = 12                        # pixels; more than that is more than a blinking cursor would leave out
CARET = 3                       # css px of width; what blinks in a field into which we have typed is no wider
BUSY = 4.5                      # how long a sign of loading that has just appeared is believed
ENDLESS = 0.3                   # part of the longest wait that is left on a page that did not come to rest last time (a game)
SMALL = 14                      # squares; what moves in no more of them is a turning circle or a progress bar
ALWAYS = 6.0                    # pictures one after the other, about, in which something has moved in a square: it always does
SELDOM = 0.1                    # seconds between two pictures from which on each counts for more: with five a second no square would ever get that warm


class Restless:
    """Squares of the screen that move all the time."""

    def __init__(self) -> None:
        self._heat = np.zeros((0, 0), np.float32)
        self._last = np.zeros((0, 0))                   # when something moved there last
        self._at = 0.0
        self._before = np.zeros((0, 0), bool)

    def _cool(self, now: float) -> None:
        self._heat *= 0.5 ** max(0.0, (now - self._at) / 0.8)           # half of it is forgotten in 0.8 s
        self._at = now

    def remember(self, now: float, moving: np.ndarray) -> None:
        """A step is about to happen: what moves already has nothing to do with it.
        moving: these squares did all the time when somebody last looked. That may be long ago: the AI thinks between two
        pictures, and a lamp that blinks on a page was then taken for the sign that it is loading."""
        self._cool(now)
        self._before = self._heat > 1.5
        if moving.shape == self._before.shape:
            self._before |= moving

    def expect(self, moving: np.ndarray, now: float) -> None:
        """What has moved all the time goes on moving, until it has been seen to rest. So it is no answer to anything."""
        if moving.shape == self._heat.shape:
            self._cool(now)
            self._heat[moving] = np.maximum(self._heat[moving], ALWAYS + 2)
            self._last[moving] = now

    def learn(self, moved: np.ndarray, now: float, weight: float = 1.0) -> bool:
        """True when something moved outside the squares that always do."""
        if moved.shape != self._heat.shape:
            self._heat, self._last, self._before = np.zeros(moved.shape, np.float32), np.zeros(moved.shape), np.zeros(moved.shape, bool)
        self._cool(now)
        always = self._heat > ALWAYS
        if always.sum() > SMALL:                        # large things that drift about go on into the squares beside these
            always = _and_around(always)
        self._heat += moved * weight
        self._last[moved] = now
        return bool((moved & ~always).any())

    def forget(self, since: float) -> None:
        """The screen has come to rest at this moment. What has not moved since then is gone, like the turning circle that stood there until the answer came:
        the next one in the same place means again that something is loading. Not when large things fly about: those come back."""
        if (self._heat > 1.5).sum() <= SMALL:
            self._heat[self._last <= since] = 0

    def going_on(self, now: float) -> np.ndarray:
        """The squares in which something moves and has done so for a while. A button that has lit up is at rest again."""
        return (self._heat > 3.0) & (now - self._last < 0.3)

    def loading(self, now: float) -> bool:
        """Has a small thing begun to move without pause since the step? A spinner, a progress bar, the turning circle
        in a browser's tab: the program says that it is busy. A caret blinks too slowly to count. Nor does what was on the
        move before the step and has only gone on into the next squares, like a line of news."""
        if not self._heat.size or self._before.shape != self._heat.shape:
            return False
        moving, before = self._heat * 0.5 ** max(0.0, (now - self._at) / 0.8) > 3.5, self._before
        while (on := moving & _and_around(before) & ~before).any():
            before = before | on
        return 0 < int((moving & ~before).sum()) <= SMALL and now - self._at < 0.25


def _and_around(squares: np.ndarray) -> np.ndarray:
    out = squares.copy()
    out[:, 1:] |= squares[:, :-1]
    out[:, :-1] |= squares[:, 1:]
    rows = out.copy()
    out[1:] |= rows[:-1]
    out[:-1] |= rows[1:]
    return out


class Work:
    """Whether a program that has just started is still loading: it uses the processor without pause."""

    def __init__(self, pid: int, now: float, used: Callable[[int], float]):
        """used: seconds of the processor that a process has had so far."""
        self._pid, self._until, self._used = pid, now + STARTING, used
        self._seen = [(now, used(pid))]

    def goes_on(self, now: float) -> bool:
        if not self._pid or now > self._until:
            return False
        self._seen.append((now, self._used(self._pid)))
        while len(self._seen) > 2 and now - self._seen[1][0] >= 0.2:
            self._seen.pop(0)
        (then, before), (_, used) = self._seen[0], self._seen[-1]
        return now - then >= 0.1 and used - before >= 0.35 * (now - then)


class Settler:
    def __init__(self, screen: Screen, stop: Stop, own: Own, scale: float, used: Callable[[int], float]):
        """used: see Work."""
        self._screen, self._stop, self._own, self.scale, self._used = screen, stop, own, scale, used
        self._restless = Restless()
        self._before: np.ndarray | None = None
        self.windows: tuple[int, frozenset[int]] = (0, frozenset())
        self.go = ""                                    # "window": a key that closes or changes a window; "perhaps": it may
        self.due = ""                                   # "window": the step has started a program; "perhaps": it may have
        self.acted = time.monotonic()
        self._came_at = 0.0                             # when a window that is due was first seen
        self._first: np.ndarray | None = None           # the screen right before the step
        self._title = ""                                # of the window in front before the step: Files shows the folder there
        self._leaving: dict[int, float] = {}            # windows whose close button was clicked, and until when they may take
        self._new: dict[int, float] = {}                # windows that have come since the step, and when; 0 once they can be seen
        self._starting: Work | None = None              # the program we have started, once its window is there
        self._endless = False                           # the last long wait ended without the screen coming to rest
        self._moving = np.zeros((0, 0), bool)           # the squares in which something still moved when it ended
        self._unjudged: list[tuple[slice, slice]] = []  # the squares around our own bar and arrow, which are not looked at
        self._only_a_caret = False                      # the last thing that moved was no wider than a caret
        self._way: list[Rect] = []                      # where the AI's arrow flies now, after the mouse
        self._flies_until = 0.0
        self._weight = 1.0                              # what a movement counts for, see SELDOM
        self._monitor = screen.where().id               # the one that all of this has been seen on

    def _another_monitor(self) -> None:
        """What was seen on one of them says nothing about another."""
        now = self._screen.where().id
        if now != self._monitor:
            self._monitor, self._restless, self._before, self._endless, self._moving = now, Restless(), None, False, np.zeros((0, 0), bool)

    def about_to(self) -> None:
        """Before a step: remember which windows there are, and how the screen looks."""
        self._another_monitor()
        self.windows = (self._screen.active(), frozenset(self._screen.clients()))
        self._title = self._screen.title_of(self.windows[0])
        self.go, self.due, self._came_at, self._new, self._starting = "", "", 0.0, {}, None
        picture = self._screen.grab()
        if self._first is None or self._first.shape != picture.shape:
            self._first = picture.copy()
        else:
            np.copyto(self._first, picture)
        if self._before is None or self._before.shape != picture.shape:
            self._before = picture.copy()
        else:
            self._keep(self._before, picture, time.monotonic())
        self._restless.remember(time.monotonic(), self._moving)

    def first(self) -> np.ndarray:
        """The screen right before the step, with our bar and our arrow in it. Not to be kept."""
        return self._first

    def done(self) -> None:
        self.acted = time.monotonic()

    def went(self, x0: int, y0: int, x1: int, y1: int) -> None:
        """The mouse has gone from here to there in one step, and our arrow flies after it."""
        r = round(MARKER * self.scale)
        n = round(max(abs(x1 - x0), abs(y1 - y0)) / r)
        if not self._screen.sees_us or not self._own.overlay or not n:
            return                                      # the click that follows its aim goes nowhere, and the arrow may still be on its way
        self._way = [(x0 + (x1 - x0) * i // n - r, y0 + (y1 - y0) * i // n - r, 2 * r, 2 * r) for i in range(n + 1)]
        self._flies_until = time.monotonic() + ARROW_FLIES

    def closing(self, window: int) -> None:
        """Its close button has just been clicked. Not to be seen as still open in the next picture."""
        self._leaving[window] = time.monotonic() + WINDOWS_COME_AND_GO

    def wait(self, after: str, final: bool, generation: int, person: bool = False, limit: float | None = None, starts: bool = False) -> dict:
        """after: what the last step was. person: it was not ours, they have just done something themselves.
        limit: seconds to wait for something to come, and no longer. starts: what they did may have started a program."""
        start = time.monotonic()
        self._another_monitor()
        if person:
            self.about_to()
            self.acted, self.due = start, "perhaps" if starts else ""
        p = self._patience(after, final)
        # The AI may have gone on writing for some seconds after the last step. All the same, somebody has to look now
        # whether the screen is at rest: whoever asks late has not waited in here yet.
        self.acted = max(self.acted, start - p.begin)
        begin, most = (limit, limit) if limit else (p.begin, p.most)
        if limit:
            self._restless.expect(self._moving, start)
        else:
            if final and self._endless and after not in ("open", "url"):
                most *= ENDLESS
            if self.go:
                most = max(most, WINDOWS_COME_AND_GO + p.quiet if final or self.go == "window" else PERHAPS_A_WINDOW)
        changed_at = 0.0                                # the last movement, 0 for none yet
        before = self._before if self._before is not None else self._screen.grab().copy()
        all_is_here = False                             # nothing is on its way to us any more, see Screen.catch_up
        looked = start
        while True:
            self._stop.check(generation)
            now_picture, now = self._screen.grab(), time.monotonic()
            self._weight, looked = min(3.0, max(1.0, (now - looked) / SELDOM)), now
            since = now - self.acted
            waited = now - start if limit else since
            if before.shape != now_picture.shape:
                before, changed_at = now_picture.copy(), now
            elif not np.array_equal(before, now_picture):
                if (share := self._moved(before, now_picture, now)) and not (after == "type" and self._only_a_caret):
                    changed_at = now
                    if share >= (A_LOT if self.due == "perhaps" else MUCH):         # it has reacted: a folder, another tab, all programs side by side
                        self.go, self.due = (s if s == "window" else "" for s in (self.go, self.due))
                self._keep(before, now_picture, now)
            if self.due and self._window_came(now):
                self.due, changed_at = "", time.monotonic()
                front = self._screen.describe(self._screen.active())
                self._starting = Work(front.pid if front else 0, now, self._used)
            elif self.due == "perhaps" and (since >= p.begin or self._screen.title_of(self.windows[0]) != self._title):
                self.due = ""                           # no program: a folder has opened in the same window, or nothing at all
            opening = self._opening(now_picture, now)
            if opening:
                changed_at = now
            if self._starting and self._starting.goes_on(now):
                changed_at = max(changed_at, now - p.quiet * 0.6)
            at_rest = False
            if self.go and since < WINDOWS_COME_AND_GO and self.windows == (self._screen.active(), frozenset(self._screen.clients())):
                pass                                    # the window is still there, or not there yet
            elif self._leaving and self._still_there(now):
                pass
            elif final and since < BUSY and self._restless.loading(now):
                pass
            elif changed_at and not self.due and now - max(changed_at, self.acted) >= p.quiet:
                at_rest = True
            elif not changed_at and waited >= begin and now - start >= min(p.quiet, begin or p.quiet):
                at_rest = True
            if at_rest and (all_is_here or not self._screen.catch_up()):
                break
            all_is_here = at_rest
            if waited >= most and not opening:
                self._over(before, now, final, self._endless or final and not limit)
                return {"settled": False, "changed": bool(changed_at), "ms": round((now - start) * 1000)}
            if not all_is_here:
                self._stop.wait(0.012 if not final else 0.02, generation)
        if changed_at:
            self._restless.forget(changed_at)
        self._over(before, now, final, self._endless and not final)
        return {"settled": True, "changed": bool(changed_at), "ms": round((time.monotonic() - start) * 1000)}

    def _keep(self, before: np.ndarray, picture: np.ndarray, now: float) -> None:
        """What is there now is what the next picture is compared with. Not where our arrow is on its way: what a program has
        done there meanwhile shows when it has passed."""
        start, *way = [np.s_[max(0, y):max(0, y + h), max(0, x):max(0, x + w)] for x, y, w, h in self._way] if now < self._flies_until else [None]
        old = [before[place].copy() for place in way]
        np.copyto(before, picture)
        for place, part in zip(way, old):
            before[place] = part
        if start:
            before[start] = picture[start]              # there the arrow has rested until now

    def _over(self, picture: np.ndarray, now: float, final: bool, endless: bool) -> None:
        self._before, self._endless = picture, endless
        if final:
            self._moving = moving = self._restless.going_on(now)
            if moving.sum() > SMALL:                    # what drifts about goes on below our arrow, where we do not look
                for rows, cols in self._unjudged:
                    if moving[max(0, rows.start - 1):rows.stop + 1, max(0, cols.start - 1):cols.stop + 1].any():
                        moving[rows, cols] = True

    @property
    def moving(self) -> np.ndarray:
        """The squares of the screen in which something moved all the time when the last picture was taken."""
        self._another_monitor()
        return self._moving

    def moves_at(self, x: int, y: int) -> bool:
        """Did something move there all the time when the last picture was taken: a game, a film?"""
        self._another_monitor()
        row, col = y // CELL, x // CELL
        return row < self._moving.shape[0] and col < self._moving.shape[1] and bool(self._moving[row, col])

    def still(self, generation: int, x: int, y: int) -> Callable[[float], None]:
        """Take a picture. The function that comes back waits until something looks different, but not longer than it is told.
        Right around the point x, y the AI's own arrow moves, so there it is asked what the program has drawn: the first
        short stroke of a pen."""
        w, h = self._screen.size()
        r = round(2 * MARKER * self.scale)
        x0, y0 = max(0, x - r), max(0, y - r)
        near = (x0, y0, min(w, x + r) - x0, min(h, y + r) - y0)
        before, drawn = self._screen.grab().copy(), self._screen.programs(self._own, near)

        def changes(seconds: float) -> None:
            until = time.monotonic() + seconds
            while (now := time.monotonic()) < until:
                picture = self._screen.grab()
                if before.shape != picture.shape or self._moved(before, picture, now):
                    return
                if drawn is not None and (seen := self._screen.programs(self._own, near)) is not None and (seen != drawn).sum() > FEW:
                    return
                self._stop.wait(0.012, generation)
        return changes

    def _patience(self, after: str, final: bool) -> Patience:
        if self.due == "perhaps":
            return PERHAPS
        if self.due == "window":
            after = "open"
        elif after == "open":
            after = "click"                             # it was running already, and has only come to the front
        return (FINAL if final else BETWEEN)[after]

    def _opening(self, picture: np.ndarray, now: float) -> bool:
        """Is there a new window in front that cannot be seen yet? The list of windows has it before the screen does."""
        w = next((w for w in self._screen.clients() if w not in self._own.windows), 0)
        if not w or w in self.windows[1]:
            return False
        came = self._new.setdefault(w, now)
        if not came or now - came >= UNSEEN:
            return False
        if self._something_new(w, picture) and self._screen.shows(w, picture, self.scale):
            self._new[w] = 0.0
            return False
        return True

    def _something_new(self, window: int, picture: np.ndarray) -> bool:
        """Not when its place still looks as it did before the step: then one sees what lies behind it (the Explorer of Windows 11, for half a second)."""
        w = self._screen.describe(window)
        if w is None or self._first is None or self._first.shape != picture.shape:
            return True
        (x, y, wide, high), (h, all_) = w.rect, picture.shape
        x0, y0, x1, y1 = max(0, x), max(0, y), min(all_, x + wide), min(h, y + high)
        if x0 >= x1 or y0 >= y1:
            return True
        new = self._first[y0:y1, x0:x1] != picture[y0:y1, x0:x1]
        for bx, by, bw, bh in self.not_ours_to_judge(all_, h):         # our bar changes all the time
            new[max(0, by - y0):max(0, by + bh - y0), max(0, bx - x0):max(0, bx + bw - x0)] = False
        return bool(new.any())

    def _still_there(self, now: float) -> bool:
        open_ones = self._screen.clients()
        self._leaving = {w: until for w, until in self._leaving.items() if now < until and w in open_ones}
        return bool(self._leaving)

    def _window_came(self, now: float) -> bool:
        """Is the window there that we are waiting for, and does it have the keyboard? GNOME sometimes opens a window behind
        the others. Then it is brought forward: the person asked for this program, and the next words are meant for it."""
        front, known = self.windows
        at = self._screen.active()
        if at and at != front and at not in self._own.windows and self._screen.is_shown(at):         # shown: the Explorer has the keyboard up to 2 s before its window comes to the screen
            shown = self._screen.clients()
            if at not in known and any(w in known and w not in self._own.windows for w in shown[:shown.index(at) if at in shown else 0]):
                self._screen.activate(at)               # Chrome takes the keyboard by itself, but GNOME has put it below the window that had it
            return True
        new = [w for w in self._screen.clients() if w not in known and w not in self._own.windows and not self._screen.is_splash(w)]
        if not new:
            self._came_at = 0.0
            return False
        if self.due == "perhaps":
            return True
        self._came_at = self._came_at or now
        if now - self._came_at < WITHOUT_KEYBOARD:
            return False
        self._screen.activate(new[0])
        return True

    def _moved(self, a: np.ndarray, b: np.ndarray, now: float) -> float:
        """How much of the screen differs, as a share of it; 0 when only what moves all the time does."""
        h, w = a.shape
        rows, cols = (h + CELL - 1) // CELL, (w + CELL - 1) // CELL
        # Every second line is enough: nothing a program draws at this resolution is a single line high.
        different = a[::2] != b[::2]
        lines = np.flatnonzero(different.any(axis=1))
        squares = np.zeros((rows, cols), bool)
        if lines.size:
            starts = np.arange(0, w, CELL)
            by_square = np.logical_or.reduceat(different[lines], starts, axis=1)
            np.logical_or.at(squares, lines * 2 // CELL, by_square)
        self._unjudged = [np.s_[y // CELL:(y + rh + CELL - 1) // CELL, x // CELL:(x + rw + CELL - 1) // CELL] for x, y, rw, rh in self.not_ours_to_judge(w, h)]
        for place in self._unjudged:
            squares[place] = False
        # Every second line, so half the height. A caret may stand where four squares meet.
        self._only_a_caret = 0 < squares.sum() <= 4 and all(
            different[r * CELL // 2:(r + 1) * CELL // 2, c * CELL:(c + 1) * CELL].any(axis=0).sum() <= CARET * self.scale for r, c in np.argwhere(squares))
        return float(squares.mean()) if squares.any() and self._restless.learn(squares, now, self._weight) else 0.0

    def not_ours_to_judge(self, w: int, h: int) -> list[Rect]:
        """Where our bar and our arrow are now in a picture."""
        if not self._screen.sees_us:
            return []
        m = BESIDE_BAR
        out = [(max(0, x - m), max(0, y - m), rw + 2 * m, rh + 2 * m) for x, y, rw, rh in self._own.shapes(self._screen) if -rw < x < w and -rh < y < h]
        if self._own.overlay:
            p, r = self._screen.pointer(), round(MARKER * self.scale)
            if -r < p.x < w + r and -r < p.y < h + r:   # it may be on another monitor
                out.append((max(0, p.x - r), max(0, p.y - r), 2 * r, 2 * r))
            if time.monotonic() < self._flies_until:
                out += [(max(0, x), max(0, y), rw + min(0, x), rh + min(0, y)) for x, y, rw, rh in self._way if x + rw > 0 and y + rh > 0]
        return out
