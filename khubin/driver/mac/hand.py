"""The mouse. The process number on every event tells Watch that it was us."""
from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from typing import TYPE_CHECKING

import Quartz as Q

from . import quartz
from .quartz import DOWN, DRAGGED, LEFT, MIDDLE, RIGHT, UP, Point

if TYPE_CHECKING:
    from .screen import Screen

BUTTONS = {"left": LEFT, "right": RIGHT, "middle": MIDDLE}
WHEEL = {"up": (-1, 0), "down": (1, 0), "left": (0, -1), "right": (0, 1)}
NOTCH = 50                      # points that one notch of the wheel moves a page
CORNER = 4                      # points: closer to a corner of the screen the pointer may set something off: a new note, or the lock


class Hand:
    """See Hand in driver/system.py."""

    def __init__(self, screen: Screen):
        self._screen, self.hands = screen, screen.hands()
        self._held: tuple[int, int, int] | None = None                  # button, number of the click, how many-th click
        self._at: Point = (0, 0)                                        # where the drag has got to

    def to(self, x: int, y: int) -> None:
        self._go(self._point(x, y))

    def button(self, name: str, pressed: bool, at: tuple[int, int] | None = None, count: int = 1) -> None:
        button, place = BUTTONS[name], self._point(*at) if at else quartz.pointer()
        if at and not quartz.near(place, quartz.pointer()):
            self._go(place)
        number = self.hands.next_number() if pressed or not self._held else self._held[1]
        self._held, self._at = (button, number, count) if pressed else None, place
        if pressed:                             # asked now: a list of suggestions is gone as soon as it is clicked
            w = self._screen.describe(self._screen.top_at(*at)) if at and button == LEFT else None
            self.hands.clicked = w and (place, w.pid)
        self.hands.mouse((DOWN if pressed else UP)[button], place, button, number, count)
        quartz.until(lambda: Q.CGEventSourceButtonState(quartz.SESSION, button) == pressed)

    def wheel(self, direction: str, notches: int) -> None:
        down, right = WHEEL[direction]
        for _ in range(notches):
            self.hands.wheel(down * NOTCH, right * NOTCH, quartz.pointer())

    def alone(self) -> AbstractContextManager[None]:
        """Nobody can hold the mouse of a Mac still. That is why a press goes where it is told to, wherever the pointer is."""
        return nullcontext()

    def _go(self, place: Point) -> None:
        before = self._at if self._held else quartz.pointer()
        if self._held:                          # whole points on a drag, so that the distances add up to the way: programs count by them
            button, number, nth = self._held
            self._at = place = round(place[0]), round(place[1])
            self.hands.mouse(DRAGGED[button], place, button, number, nth, (place[0] - round(before[0]), place[1] - round(before[1])))
        else:
            self.hands.mouse(Q.kCGEventMouseMoved, place, way=(round(place[0]) - round(before[0]), round(place[1]) - round(before[1])))
        quartz.until(lambda: quartz.near(quartz.pointer(), place))

    def _point(self, px: int, py: int) -> Point:
        m = self._screen.where()
        x, y = m.desktop(px, py)
        left, top, right, bottom = m.x, m.y, m.x + m.w - 1, m.y + m.h - 1
        x, y = min(max(x, left), right), min(max(y, top), bottom)               # a click beside the screen goes nowhere
        if min(x - left, right - x) < CORNER and min(y - top, bottom - y) < CORNER:
            x = left + CORNER if x - left < CORNER else right - CORNER
        return x, y
