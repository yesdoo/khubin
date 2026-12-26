"""Moving, clicking, dragging and scrolling. The same calls as the class for X11 (tandem/driver/mouse.py).

All places are points of the whole desktop, as in CGDisplayBounds and in the accessibility interface: 0,0 is the upper left corner of the
main screen, y grows downwards, and a screen to the left of it or above has negative places. (AppKit counts from the lower left corner.)
"""
from __future__ import annotations

import math
import time
from contextlib import AbstractContextManager
from typing import Callable, Protocol, Sequence

import Quartz as Q

from ..stop import Refused, Stop
from . import quartz
from .keyboard import Keyboard
from .quartz import DOWN, DRAGGED, LEFT, MIDDLE, RIGHT, UP, Point

TRAVEL = {"slow": 0.35, "normal": 0.11, "fast": 0.03}       # seconds for a way across the screen
REST = {"slow": 0.05, "normal": 0.016, "fast": 0.010}       # on the target, before the button goes down
STEP = 1 / 120
HOLD = 0.028                    # how long a click keeps the button down
BETWEEN = 0.080                 # between the clicks of a double click; the system allows 500 ms unless the person has changed it
ARRIVE = 0.060                  # until the window server has worked off a movement
ECHO = 0.25                     # until our own press has come back through the watcher's tap
NOTCH = 50                      # points that one notch of the wheel moves a page
BUTTONS = {"left": LEFT, "right": RIGHT, "middle": MIDDLE}
CORNER = 4                      # points: closer to a corner of the screen the pointer may set off a hot corner, such as Quick Note


class Own(Protocol):
    """Our own windows; they belong to the process with the bar."""

    def aside(self, x: float, y: float) -> AbstractContextManager[None]:
        """For the length of the block a click at this point goes through our windows."""

    def bring_forward(self, x: float, y: float) -> None:
        """The window at this place comes to the front, if it is not there yet. A first click into any other window only does that, and
        most buttons take no notice of it."""


class Mouse:
    def __init__(self, hands: quartz.Hands, stop: Stop, keyboard: Keyboard, own: Own):
        self._hands, self._stop, self._keyboard, self._own = hands, stop, keyboard, own
        self._held: tuple[int, int, int] | None = None      # button, number of the click, how many-th click
        self._at: Point = (0.0, 0.0)
        self._sent_at = -math.inf

    # ---- moving

    def at(self) -> Point:
        """The window server needs some milliseconds for a movement: until then its own answer is the old place."""
        return self._at if time.monotonic() - self._sent_at < ARRIVE else quartz.pointer()

    def _to(self, x: float, y: float) -> None:
        before = self.at()
        way = (x - before[0], y - before[1])
        if self._held:
            button, number, nth = self._held
            self._hands.mouse(DRAGGED[button], (x, y), button, number, nth, way)
        else:
            self._hands.mouse(Q.kCGEventMouseMoved, (x, y), way=way)
        self._at, self._sent_at = (x, y), time.monotonic()

    def _arrived(self, x: float, y: float, generation: int) -> None:
        """Clicks go to where the event says, but some programs ask where the pointer is."""
        until = time.monotonic() + ARRIVE
        while time.monotonic() < until:
            p = quartz.pointer()
            if abs(p[0] - x) < 1 and abs(p[1] - y) < 1:
                return
            self._stop.wait(0.002, generation)

    def move(self, x: float, y: float, speed: str, generation: int, seconds: float | None = None) -> None:
        """Travel to a point, slowly at both ends like a hand."""
        self._stop.check(generation)
        start_at = self.at()
        way = math.hypot(x - start_at[0], y - start_at[1])
        t = seconds if seconds is not None else TRAVEL[speed] * (0.35 + 0.65 * min(1.0, way / 800))
        start, steps = time.monotonic(), max(2, round(t / STEP)) if t and way >= 1 else 1
        for i in range(1, steps):
            if (p := (time.monotonic() - start) / t) >= 1:      # macOS rounds short waits up: count by the clock, not by steps
                break
            s = p * p * p * (10 - 15 * p + 6 * p * p)
            self._to(start_at[0] + (x - start_at[0]) * s, start_at[1] + (y - start_at[1]) * s)
            self._stop.wait(start + t * i / steps - time.monotonic(), generation)
        self._stop.check(generation)
        self._to(x, y)

    def go(self, x: float, y: float, speed: str, generation: int) -> None:
        """To something that is to be pressed or looked at."""
        self.move(x, y, speed, generation, None if speed == "slow" else 0.0)
        self._arrived(x, y, generation)

    # ---- buttons

    def _press(self, button: int, x: float, y: float, nth: int = 1) -> None:
        self._held = button, self._hands.next_number(), nth
        self._hands.mouse(DOWN[button], (x, y), button, self._held[1], nth)

    def _let_go(self, x: float, y: float) -> None:
        if self._held:
            (button, number, nth), self._held = self._held, None
            self._hands.mouse(UP[button], (x, y), button, number, nth)

    def _came_back(self) -> None:
        if not self._hands.echo.wait("button", ECHO):
            raise Refused("blind", "macOS has thrown the click away, or the watcher does not see anything any more")

    def click(self, x: float, y: float, button: str, times: int, mods: Sequence[str], speed: str, generation: int, sure: Callable[[], None] | None = None) -> None:
        """sure: raises when something else has come there while we were on our way. Asked right before the button goes down."""
        self._keyboard.free(generation)
        self._own.bring_forward(x, y)
        self.go(x, y, speed, generation)
        self._stop.wait(REST[speed], generation)
        with self._keyboard.modifiers(mods, generation):
            if sure:
                sure()
            for nth in range(1, times + 1):
                if nth > 1:
                    self._stop.wait(BETWEEN, generation)
                with self._own.aside(x, y):
                    self._stop.check(generation)
                    try:
                        self._press(BUTTONS[button], x, y, nth)
                        self._came_back()               # only then does the window server need our windows out of the way no longer
                        time.sleep(HOLD)                # not to be interrupted: a press must become a whole click
                    finally:
                        self._let_go(x, y)

    def drag(self, x: float, y: float, x2: float, y2: float, speed: str, generation: int, still: Callable[[], Callable[[float], None]]) -> None:
        """Press, travel, let go. `still` takes a picture of the screen and returns a function that waits, at most so many seconds, until
        something looks different: programs start a drag only after some movement, and what is let go before is not dropped anywhere."""
        self._keyboard.free(generation)
        self._own.bring_forward(x, y)
        self.go(x, y, speed, generation)
        self._stop.wait(max(REST[speed], 0.03), generation)
        try:
            with self._own.aside(x, y):
                self._stop.check(generation)
                self._press(LEFT, x, y)
                self._came_back()
            self._stop.wait(0.06, generation)
            changes = still()
            way = math.hypot(x2 - x, y2 - y) or 1
            nudge = min(12, way / 2)
            self.move(x + (x2 - x) / way * nudge, y + (y2 - y) / way * nudge, speed, generation, 0.05)
            changes(1.0)
            self.move(x2, y2, speed, generation, max(0.18, TRAVEL[speed] * 1.6))
            for aside in (1, 0):                        # the last movements tell the target where it will be let go
                self._stop.wait(0.05, generation)
                self._to(x2 - aside, y2)
            self._stop.wait(0.08, generation)
        finally:
            self._let_go(*self.at())

    def scroll(self, direction: str, notches: int, speed: str, generation: int) -> None:
        """Turn the wheel where the pointer is. The setting for natural scrolling counts for real devices only: our "down" is always down."""
        dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[direction]
        together, pause = {"slow": (1, 0.05), "normal": (1, 0.012), "fast": (2, 0.008)}[speed]
        self._keyboard.free(generation)
        for done in range(0, notches, together):
            self._stop.check(generation)
            points = NOTCH * min(together, notches - done)
            self._hands.wheel(dy * points, dx * points, self.at())
            self._stop.wait(pause, generation)

    def release(self) -> None:
        self._let_go(*self.at())


def on_a_screen(x: float, y: float) -> Point:
    """The nearest place that lies on a screen, and not in its outermost corner."""
    best, least = (x, y), math.inf
    for display in Q.CGGetActiveDisplayList(16, None, None)[1]:
        b = Q.CGDisplayBounds(display)
        left, top, right, bottom = b.origin.x, b.origin.y, b.origin.x + b.size.width - 1, b.origin.y + b.size.height - 1
        px, py = min(max(x, left), right), min(max(y, top), bottom)
        far = math.hypot(px - x, py - y)
        if min(px - left, right - px) < CORNER and min(py - top, bottom - py) < CORNER:
            px = left + CORNER if px - left < CORNER else right - CORNER
        if far < least:
            best, least = (px, py), far
    return best
