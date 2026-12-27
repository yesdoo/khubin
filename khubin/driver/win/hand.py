"""Moves and presses with the mouse.

Every place goes out as a pixel of the whole desktop (never as a way: Windows would speed that up), and every button together
with its place, in one piece.
"""
from __future__ import annotations

import ctypes as C
import time
from contextlib import nullcontext
from typing import TYPE_CHECKING, ContextManager

from ..stop import Refused
from ..system import inside
from .api import (MOUSEEVENTF_HWHEEL, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP, MOUSEEVENTF_RIGHTDOWN,
                  MOUSEEVENTF_RIGHTUP, MOUSEEVENTF_WHEEL, POINT, RECT, SM_SWAPBUTTON, WHEEL_DELTA, user32)
from .reach import beyond
from .send import mouse, moved, sender

if TYPE_CHECKING:
    from .screen import Screen

ARRIVE = 0.1                    # seconds until Windows has worked off a movement; programs that look at every event delay it
FLAGS = {"left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP), "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
         "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)}
WHEEL = {"up": (MOUSEEVENTF_WHEEL, WHEEL_DELTA), "down": (MOUSEEVENTF_WHEEL, -WHEEL_DELTA),
         "right": (MOUSEEVENTF_HWHEEL, WHEEL_DELTA), "left": (MOUSEEVENTF_HWHEEL, -WHEEL_DELTA)}


class Hand:
    """See Hand in driver/system.py."""

    def __init__(self, screen: Screen) -> None:
        self._screen = screen

    def _place(self, x: int, y: int) -> tuple[int, int]:
        left, top = self._screen.where().desktop(x, y)
        return round(left), round(top)

    def to(self, x: int, y: int) -> None:
        there = self._place(x, y)
        sender().send(moved(*there))
        since = time.monotonic()
        while (at := _pointer()) != there:
            if time.monotonic() - since > ARRIVE:
                sender().seen()                         # raises when Windows has thrown it away
                if not _may_go(*there):
                    raise Refused("off_screen", f"the program in front holds the mouse in its window, at {at}")
                return                                  # somebody else moves it as well: the watch tells who
            time.sleep(0.0005)

    def button(self, name: str, pressed: bool, at: tuple[int, int] | None = None, count: int = 1) -> None:
        """count: Windows tells a double click by its time and place. The button is that of the device: for the left-handed Windows exchanges
        left and right afterwards."""
        if user32.GetSystemMetrics(SM_SWAPBUTTON):
            name = {"left": "right", "right": "left"}.get(name, name)
        where = [moved(*self._place(*at))] if at else []
        if pressed and beyond(user32.WindowFromPoint(POINT(*(self._place(*at) if at else _pointer() or (0, 0)))) or 0):
            raise Refused("out_of_reach", "this part of the window runs with more rights than we have")
        sender().send(*where, mouse(FLAGS[name][0 if pressed else 1]))
        if pressed:
            sender().seen()                             # a release may not fail: there is nothing better to do then

    def wheel(self, direction: str, notches: int) -> None:
        """Each notch is an event of its own: some programs look only at the sign."""
        sender().send(*(mouse(*WHEEL[direction]) for _ in range(notches)))
        sender().seen()

    def alone(self) -> ContextManager[None]:
        """What goes out in one call stays together anyhow, and more than a press with its place nobody needs."""
        return nullcontext()


def _pointer() -> tuple[int, int] | None:
    """None when Windows does not say, for instance while the lock screen is there."""
    p = POINT()
    return (p.x, p.y) if user32.GetCursorPos(C.byref(p)) else None


def _may_go(x: int, y: int) -> bool:
    r = RECT()
    return not user32.GetClipCursor(C.byref(r)) or inside((r.left, r.top, r.right - r.left, r.bottom - r.top), x, y)
