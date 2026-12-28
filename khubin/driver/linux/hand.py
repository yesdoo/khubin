"""The mouse, through XTEST. Everything is written down in the ledger before it goes out, by which Watch knows that it was us."""
from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator

from .ledger import ledger
from .x11 import TST, X

if TYPE_CHECKING:
    from .screen import Screen

BUTTONS = {"left": 1, "middle": 2, "right": 3}
WHEEL = {"up": 4, "down": 5, "left": 6, "right": 7}


class Hand:
    """See Hand in driver/system.py."""

    def __init__(self, screen: Screen):
        self._d = screen.d

    def to(self, x: int, y: int) -> None:
        self._go(x, y)
        self._deliver()

    def button(self, name: str, pressed: bool, at: tuple[int, int] | None = None, count: int = 1) -> None:
        """count: X11 tells a double click by its time."""
        if at:
            self._go(*at)
        self._press(BUTTONS[name], pressed)
        self._deliver()

    def wheel(self, direction: str, notches: int) -> None:
        for _ in range(notches):
            for pressed in (True, False):
                self._press(WHEEL[direction], pressed)
        self._deliver()

    @contextmanager
    def alone(self) -> Iterator[None]:
        """Hold the X server."""
        X.XGrabServer(self._d.p)
        try:
            yield
        finally:
            X.XUngrabServer(self._d.p)
            self._d.flush()

    def _go(self, x: int, y: int) -> None:
        x, y = self._d.on_root(x, y)
        ledger.sent(("move", x, y))
        TST.XTestFakeMotionEvent(self._d.p, -1, x, y, 0)

    def _press(self, number: int, pressed: bool) -> None:
        ledger.sent(("button", number, pressed))
        TST.XTestFakeButtonEvent(self._d.p, number, int(pressed), 0)

    def _deliver(self) -> None:
        self._d.sync()
        ledger.delivered()
