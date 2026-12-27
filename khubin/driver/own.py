"""Khubin's own windows. The AI neither sees them nor clicks on them, and what happens in them is no takeover."""
from __future__ import annotations

import threading
from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING, Callable, Iterable, Iterator, Sequence

import numpy as np

from .stop import Refused

if TYPE_CHECKING:
    from .system import Rect, Screen

GETS_OUT_OF_THE_WAY = 0.5       # seconds that our own ui may take for that


class Own:
    def __init__(self) -> None:
        self.windows: frozenset[int] = frozenset()
        self.bars: tuple[int, ...] = ()
        self.overlay = 0
        self.last_front = 0             # the program that had the keyboard before one of ours took it

    def set(self, windows: Iterable[int], bars: Iterable[int], overlay: int) -> None:
        self.bars = tuple(b for b in bars if b)
        self.overlay = overlay or 0
        self.windows = frozenset(w for w in (*windows, *self.bars, self.overlay) if w)

    def is_at(self, screen: Screen, x: int, y: int) -> bool:
        """Is one of our ordinary windows there, the settings for instance? They are for the person only. The bar and the
        drawings do not count: what goes to them is meant for the program below."""
        floating = {*self.bars, self.overlay}
        ordinary = self.windows - floating
        top = screen.top_at(x, y, floating) if ordinary else 0
        return bool(top) and (top in ordinary or top in {screen.frame(w) for w in ordinary})      # GNOME draws a frame around it

    def have_keyboard(self, screen: Screen) -> bool:
        """Does one of our windows get the keys at this very moment? GNOME says so only some milliseconds later."""
        return screen.gets_keys(self.windows)

    def front(self, screen: Screen) -> int:
        """The program window in front, as if ours were not there; 0 when the desktop itself has the keyboard."""
        now = screen.active()
        if now not in self.windows:
            return now
        theirs = [w for w in screen.clients() if w not in self.windows and screen.is_shown(w)]
        return self.last_front if self.last_front in theirs else next(iter(theirs), 0)

    def shapes(self, screen: Screen) -> list[Rect]:
        """Where our bar can be seen (its window is larger than what it shows)."""
        return [r for bar in self.bars for r in screen.shape(bar)]

    @contextmanager
    def aside(self, screen: Screen, x: int, y: int) -> Iterator[None]:
        """For the length of the block a click at this point goes through our windows to what is below them."""
        with ExitStack() as moved:
            for _ in range(4):
                top = screen.top_at(x, y)
                if top not in self.windows:
                    break
                moved.enter_context(screen.let_through((top,)))
            yield

    def bring_forward(self, screen: Screen, x: int, y: int) -> None:
        """Before a click through one of ours: the window below comes to the front, as it would with the click. GNOME keeps a click on
        any other window until it has done that, and only then lets it go on. By that time ours would be in its place again. On a Mac
        before every click."""
        if screen.top_at(x, y) not in self.windows and not screen.first_click_is_lost:
            return
        top = screen.top_at(x, y, self.windows)
        below = next((w for w in screen.clients() if top in (w, screen.frame(w))), 0)
        if below and below != screen.active():
            screen.activate(below, 0.3)

    def give_back(self, screen: Screen) -> None:
        """If one of ours has the keyboard, the program that had it before gets it again."""
        if screen.active() in self.windows and (front := self.front(screen)):
            screen.activate(front)


class Unseen:
    """For the Screen of a system that leaves our own windows out of its pictures by itself: there is nothing to take out."""
    sees_us = first_click_is_lost = False

    def without(self, own: Own, picture: np.ndarray, scale: float) -> list[Rect]:
        return []

    def without_drawings(self, own: Own, picture: np.ndarray, part: np.ndarray, rect: Rect) -> None:
        pass

    def with_drawings(self, own: Own) -> np.ndarray | None:
        """A system that can show them to the AI says so itself."""
        return None

    def hidden(self, own: Own, rect: Rect) -> np.ndarray:
        return np.zeros(((rect[3] + 1) // 2, (rect[2] + 1) // 2), bool)

    def programs(self, own: Own, rect: Rect) -> None:
        return None

    def shape(self, id: int) -> Sequence[Rect]:
        return []


class Aside:
    """Asks our own ui, through the core, to let clicks pass. For a system on which only the process of a window may do that."""

    def __init__(self, tell: Callable[..., None]):
        self._tell = tell
        self._news = threading.Condition()
        self._asked = self._answered = 0

    def __call__(self, on: bool) -> None:
        n = self._ask(on)
        with self._news:
            in_time = self._news.wait_for(lambda: self._answered >= n, GETS_OUT_OF_THE_WAY)
        if on and not in_time:                          # the click would press something of ours
            self._ask(False)                            # when it is only slow, it would let the mouse through from then on
            raise Refused("own_window", "our own window does not let the mouse through")

    def _ask(self, on: bool) -> int:
        with self._news:
            self._asked += 1
            n = self._asked
        self._tell("aside", n=n, on=on)
        return n

    def done(self, n: int) -> None:
        """The ui has done it. From another thread."""
        with self._news:
            self._answered = max(self._answered, n)
            self._news.notify_all()
