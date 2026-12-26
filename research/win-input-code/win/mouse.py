"""Moving, clicking, dragging and scrolling on Windows. The same hand as in driver/mouse.py: only what goes out is different.

Every place goes out as a pixel of the whole desktop (never as a way: Windows would speed that up), and every button together
with its place, in one piece.
"""
from __future__ import annotations

import ctypes as C
import math
import time
from contextlib import contextmanager, suppress
from typing import Any, Callable, Iterator, Sequence

from tandem.driver.stop import Refused, Stop

from .api import (DWORD, MOUSEEVENTF_HWHEEL, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_RIGHTDOWN,
                  MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_WHEEL, MOUSEWHEEL_ROUTING_MOUSE_POS, SM_CXVIRTUALSCREEN, SM_SWAPBUTTON, SPI_GETMOUSEWHEELROUTING, WHEEL_DELTA,
                  cursor, user32)
from .keyboard import Keyboard
from .send import Sender, mouse, moved

TRAVEL = {"slow": 0.35, "normal": 0.11, "fast": 0.03}       # seconds for a way across the screen
REST = {"slow": 0.05, "normal": 0.016, "fast": 0.010}       # on the target, before the button goes down
STEP = 1 / 125
HOLD = 0.022                    # how long a click keeps the button down
BETWEEN = 0.055                 # between the clicks of a double click; Windows allows 500 ms, or 200 when set to the quickest
ARRIVE = 0.1                    # seconds until Windows has worked off a movement; programs that look at every event delay it
FLAGS = {"left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP), "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
         "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)}
WHEEL = {"up": (MOUSEEVENTF_WHEEL, WHEEL_DELTA), "down": (MOUSEEVENTF_WHEEL, -WHEEL_DELTA),
         "right": (MOUSEEVENTF_HWHEEL, WHEEL_DELTA), "left": (MOUSEEVENTF_HWHEEL, -WHEEL_DELTA)}


class Mouse:
    def __init__(self, sender: Sender, stop: Stop, keyboard: Keyboard, own: Any):
        """own: our own windows. `aside(x, y)` lets clicks through them for the length of a block, `bring_forward(x, y)` brings the
        program below them to the front."""
        self._sender, self._stop, self._keyboard, self._own = sender, stop, keyboard, own
        self._down: list[str] = []

    # ---- moving

    def _to(self, x: int, y: int) -> None:
        self._sender.send(moved(x, y))

    def _arrived(self, x: int, y: int, generation: int) -> None:
        """A game may hold the pointer in its window, and between two screens of different height there is nothing."""
        until = time.monotonic() + ARRIVE
        while (at := cursor()) != (x, y):
            if time.monotonic() > until:
                self._stop.check(generation)            # the person has pushed it
                self._sender.seen()                     # or Windows has thrown it away
                raise Refused("off_screen", f"the mouse does not get to {x} {y}, it stays at {at}")
            self._stop.wait(0.002, generation)

    def move(self, x: int, y: int, speed: str, generation: int, seconds: float | None = None) -> None:
        """Travel to a point, slowly at both ends like a hand."""
        at = cursor() or (x, y)
        way = math.hypot(x - at[0], y - at[1])
        width = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
        t = seconds if seconds is not None else TRAVEL[speed] * (0.35 + 0.65 * min(1.0, way / (0.4 * width)))
        start, steps = time.monotonic(), max(2, round(t / STEP)) if t and way >= 1 else 1
        for i in range(1, steps):
            p = i / steps
            s = p * p * p * (10 - 15 * p + 6 * p * p)
            self._to(round(at[0] + (x - at[0]) * s), round(at[1] + (y - at[1]) * s))
            self._stop.wait(start + t * p - time.monotonic(), generation)
        self._stop.check(generation)
        self._to(x, y)

    def go(self, x: int, y: int, speed: str, generation: int) -> None:
        """To something that is to be pressed or looked at."""
        self.move(x, y, speed, generation, None if speed == "slow" else 0.0)
        self._arrived(x, y, generation)

    # ---- buttons

    def _flag(self, button: str, pressed: bool) -> int:
        """Windows wants the button of the device. For the left-handed it exchanges left and right afterwards."""
        if user32.GetSystemMetrics(SM_SWAPBUTTON):
            button = {"left": "right", "right": "left"}.get(button, button)
        return FLAGS[button][0 if pressed else 1]

    def _button(self, button: str, pressed: bool, at: tuple[int, int] | None = None) -> None:
        """`at`: go to this place first, in the same breath: a hand may be pushing the mouse at this very moment."""
        if pressed:
            self._down.append(button)                   # before it goes out: whatever happens then, it is let go
        self._sender.send(*([moved(*at)] if at else []), mouse(self._flag(button, pressed)))
        if not pressed and button in self._down:
            self._down.remove(button)

    @contextmanager
    def _pressed(self, button: str, generation: int, at: tuple[int, int], back: tuple[int, int] | None = None) -> Iterator[None]:
        """Down for the length of the block, and up again whatever happens in it; `back`: up at this place. Our own windows stay out of
        the way until then: Windows gives the release to whatever is below the mouse, unless the program has asked for it."""
        with self._own.aside(*at):
            self._stop.check(generation)
            try:
                self._button(button, True, at)
                yield
            finally:
                if button in self._down:
                    self._button(button, False, back)

    def click(self, x: int, y: int, button: str, times: int, mods: Sequence[str], speed: str, generation: int, sure: Callable[[], None] | None = None) -> None:
        """sure: raises when something else has come there while we were on our way. Asked right before the button goes down."""
        self._let_go()                                  # what a UAC prompt has kept us from letting go
        self._keyboard.free(generation)
        self.go(x, y, speed, generation)
        self._stop.wait(REST[speed], generation)
        with self._keyboard.modifiers(mods, generation):
            if sure:
                sure()
            self._own.bring_forward(x, y)
            for i in range(times):
                if i:
                    self._stop.wait(BETWEEN, generation)
                with self._pressed(button, generation, (x, y), (x, y)):
                    time.sleep(HOLD)                    # not to be interrupted: a press must become a whole click
                    self._sender.seen()                 # it is long back by now

    def drag(self, x: int, y: int, x2: int, y2: int, speed: str, generation: int, still: Callable[[], Callable[[float], None]]) -> None:
        """Press, travel, let go; see driver/mouse.py. Windows begins a drag after 4 pixels (SM_CXDRAG), Explorer and browsers a
        moment later, in a loop of their own that only looks at movements."""
        self._let_go()
        self._keyboard.free(generation)
        self.go(x, y, speed, generation)
        self._stop.wait(max(REST[speed], 0.03), generation)
        self._own.bring_forward(x, y)
        with self._pressed("left", generation, (x, y)):
            self._stop.wait(0.06, generation)
            self._sender.seen()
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

    # ---- wheel

    def scroll(self, direction: str, notches: int, speed: str, generation: int) -> None:
        """Turn the wheel where the pointer is. Each notch is an event of its own: some programs look only at the sign."""
        together, pause = {"slow": (1, 0.05), "normal": (3, 0.016), "fast": (8, 0.008)}[speed]
        self._keyboard.free(generation)
        for done in range(0, notches, together):
            self._stop.check(generation)
            self._sender.send(*(mouse(*WHEEL[direction]) for _ in range(min(together, notches - done))))
            self._stop.wait(pause, generation)
            self._sender.seen()

    @staticmethod
    def wheel_follows_pointer() -> bool:
        """The person can switch off "scroll inactive windows when hovering over them". Then only the window in front turns, and
        whoever wants to scroll another one has to bring it forward first."""
        routing = DWORD()
        return not user32.SystemParametersInfoW(SPI_GETMOUSEWHEELROUTING, 0, C.byref(routing), 0) or routing.value == MOUSEWHEEL_ROUTING_MOUSE_POS

    def _let_go(self) -> None:
        for button in self._down[:]:
            self._button(button, False)

    def release(self) -> None:
        """However an action has ended, nothing stays pressed; see Keyboard.release."""
        with suppress(Refused):
            self._let_go()
