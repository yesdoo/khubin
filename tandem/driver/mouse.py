"""Moving, clicking, dragging and scrolling through XTEST.

To what it is to press the pointer goes in one step. When it travelled, it passed other things on its way, and what these opened
came to lie below the click: from "Sales" to an entry of the menu beside it the way leads over "Purchases", whose menu then
took the place of the other. The person can follow our own arrowhead, which flies. Only a slow hand and a drag travel.
Buttons are pressed only once it has rested on the target for a moment.
"""
from __future__ import annotations

import math
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Sequence

from .keyboard import Keyboard
from .ledger import Ledger
from .stop import Stop
from .windows import Own
from .x11 import TST, X, Display

TRAVEL = {"slow": 0.35, "normal": 0.11, "fast": 0.03}       # seconds for a way across the screen
REST = {"slow": 0.05, "normal": 0.016, "fast": 0.010}       # on the target, before the button goes down
STEP = 1 / 125
HOLD = 0.022                    # how long a click keeps the button down
BETWEEN = 0.055                 # between the clicks of a double click; systems allow 400 ms and more
BUTTONS = {"left": 1, "middle": 2, "right": 3}
WHEEL = {"up": 4, "down": 5, "left": 6, "right": 7}


class Mouse:
    def __init__(self, d: Display, ledger: Ledger, stop: Stop, keyboard: Keyboard, own: Own):
        self._d, self._ledger, self._stop, self._keyboard, self._own = d, ledger, stop, keyboard, own
        self._down: list[int] = []

    # ---- moving

    def _to(self, x: int, y: int) -> None:
        self._ledger.sent(("move", x, y))
        TST.XTestFakeMotionEvent(self._d.p, -1, x, y, 0)
        self._d.sync()
        self._ledger.delivered()

    def move(self, x: int, y: int, speed: str, generation: int, seconds: float | None = None) -> None:
        """Travel to a point, slowly at both ends like a hand."""
        at = self._d.pointer()
        way = math.hypot(x - at.x, y - at.y)
        if way < 1:
            self._to(x, y)                              # still tell the program below that the pointer is here
            return
        width = self._d.size()[0]
        t = seconds if seconds is not None else TRAVEL[speed] * (0.35 + 0.65 * min(1.0, way / (0.4 * width)))
        start, steps = time.monotonic(), max(2, round(t / STEP)) if t else 1
        for i in range(1, steps):
            p = i / steps
            s = p * p * p * (10 - 15 * p + 6 * p * p)
            self._to(round(at.x + (x - at.x) * s), round(at.y + (y - at.y) * s))
            self._stop.wait(start + t * p - time.monotonic(), generation)
        self._stop.check(generation)
        self._to(x, y)

    def go(self, x: int, y: int, speed: str, generation: int) -> None:
        """To something that is to be pressed or looked at."""
        self.move(x, y, speed, generation, None if speed == "slow" else 0.0)

    # ---- buttons

    @contextmanager
    def _alone(self, generation: int, at: tuple[int, int] | None = None) -> Iterator[None]:
        """Hold the X server for a moment: nobody else's mouse or key gets in between, nobody has stopped us before it
        begins, and our own windows let through what goes to this place, for no longer than this."""
        d = self._d
        X.XGrabServer(d.p)
        try:
            p = d.pointer()                             # a round trip: from here on we are alone
            self._stop.check(generation)
            with self._own.aside(d, *(at or (p.x, p.y))):
                yield
        finally:
            X.XUngrabServer(d.p)
            d.flush()

    def _button(self, number: int, pressed: bool, at: tuple[int, int] | None = None) -> None:
        """`at`: go to this place first, in the same breath: a hand may be pushing the mouse at this very moment."""
        if at:
            self._ledger.sent(("move", *at))
            TST.XTestFakeMotionEvent(self._d.p, -1, *at, 0)
        self._ledger.sent(("button", number, pressed))
        TST.XTestFakeButtonEvent(self._d.p, number, int(pressed), 0)
        self._d.sync()
        self._ledger.delivered()
        if pressed:
            self._down.append(number)
        elif number in self._down:
            self._down.remove(number)

    def _click(self, number: int, generation: int, at: tuple[int, int]) -> None:
        self._own.bring_forward(self._d, *at)
        try:
            with self._alone(generation, at):
                self._button(number, True, at)
            time.sleep(HOLD)                            # not to be interrupted: a press must become a whole click
        finally:
            if number in self._down:
                self._button(number, False, at)

    def click(self, x: int, y: int, button: str, times: int, mods: Sequence[str], speed: str, generation: int, sure: Callable[[], None] | None = None) -> None:
        """sure: raises when something else has come there while we were on our way. Asked right before the button goes down."""
        self._keyboard.free(generation)
        self.go(x, y, speed, generation)
        self._stop.wait(REST[speed], generation)
        with self._keyboard.modifiers(mods, generation):
            if sure:
                sure()
            for i in range(times):
                if i:
                    self._stop.wait(BETWEEN, generation)
                self._click(BUTTONS[button], generation, (x, y))

    def drag(self, x: int, y: int, x2: int, y2: int, speed: str, generation: int,
             still: Callable[[], Callable[[float], None]]) -> None:
        """Press, travel, let go. `still` takes a picture of the screen and returns a function that waits, at most so many
        seconds, until something looks different.

        Programs start a drag only after some movement, and a web page needs a moment for it: what is let go before it has
        begun is not dropped anywhere. So it begins with a small movement, and goes on when the thing has left its place.
        """
        self._keyboard.free(generation)
        self.go(x, y, speed, generation)
        self._stop.wait(max(REST[speed], 0.03), generation)
        self._own.bring_forward(self._d, x, y)
        try:
            with self._alone(generation, (x, y)):
                self._button(1, True, (x, y))
            self._stop.wait(0.06, generation)
            changes = still()
            way = math.hypot(x2 - x, y2 - y) or 1
            nudge = min(24, way / 2)
            self.move(round(x + (x2 - x) / way * nudge), round(y + (y2 - y) / way * nudge), speed, generation, 0.05)
            changes(1.0)
            self.move(x2, y2, speed, generation, max(0.18, TRAVEL[speed] * 1.6))
            for aside in (2, 0):                        # the last movements tell the target where it will be let go
                self._stop.wait(0.05, generation)
                self._to(x2 - aside, y2)
            self._stop.wait(0.08, generation)
        finally:
            if 1 in self._down:
                self._button(1, False)

    def scroll(self, direction: str, notches: int, speed: str, generation: int) -> None:
        """Turn the wheel where the pointer is. A few notches go out together: programs add them up, while waiting for a
        busy server after every single one takes longer than the scrolling."""
        number = WHEEL[direction]
        together, pause = {"slow": (1, 0.05), "normal": (3, 0.016), "fast": (8, 0.008)}[speed]
        self._keyboard.free(generation)
        for done in range(0, notches, together):
            with self._alone(generation):
                for _ in range(min(together, notches - done)):
                    for pressed in (True, False):
                        self._ledger.sent(("button", number, pressed))
                        TST.XTestFakeButtonEvent(self._d.p, number, int(pressed), 0)
                self._d.sync()
                self._ledger.delivered()
            self._stop.wait(pause, generation)

    def release(self) -> None:
        for number in self._down[:]:
            self._button(number, False)
