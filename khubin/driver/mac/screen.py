"""The screen in use: its pictures and its windows, in px. See Screen in driver/system.py."""
from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, Callable, Container, Iterator, Sequence

import numpy as np

from ..own import Own, Unseen
from ..stop import Refused
from ..system import Monitor, Pointer, Rect, Window
from . import monitors, quartz, skylight, whose, windows
from .windows import Shown

if TYPE_CHECKING:
    from . import camera
    from .quartz import Hands

ARROWHEAD = 80                  # css px around the mouse in which nothing drawn counts: there is only the AI's own arrow, with its trail
STEPS_ASIDE = 0.2               # seconds
FAINT = 24                      # of 255: less than that can hardly be seen


class Ours:
    """What our own ui has told, see System in driver/system.py."""
    aside: Callable[[bool], None] = staticmethod(lambda on: None)
    has_keyboard = 0            # the window of ours that has it


_in_use: Monitor | None = None


class Screen(Unseen):
    first_click_is_lost = True

    def __init__(self, with_us: bool = False) -> None:
        self._with_us, self._picture, self._hands = with_us, None, None
        self._passing: frozenset[int] = frozenset()

    def close(self) -> None:
        self._picture = None                            # the memory belongs to the window server

    def hands(self) -> Hands:
        """One for the mouse and the keyboard together: what is held stands on the events of both."""
        self._hands = self._hands or quartz.Hands()
        return self._hands

    # ---- the screen in use

    def monitors(self) -> list[Monitor]:
        return monitors.monitors()

    def use(self, monitor: Monitor) -> None:
        global _in_use
        _in_use = monitor

    def where(self) -> Monitor:
        if _in_use is None:
            self.use(monitors.monitors()[0])
        return _in_use

    def size(self) -> tuple[int, int]:
        return monitors.pixels(monitors.as_it_is(self.where()))

    def pointer(self) -> Pointer:
        return Pointer(*self.where().px(*quartz.pointer()))

    # ---- pictures

    def _camera(self) -> camera.Camera:
        from . import camera                            # it takes a while to load, and the process of the watch never looks
        return camera.camera(self._with_us, self.where())

    def grab(self) -> np.ndarray:
        self._picture = self._camera().picture()        # it stays as it is until we have the next one
        return self._picture

    def catch_up(self) -> bool:
        self._camera().catch_up()
        return True

    def part(self, rect: Rect) -> np.ndarray:
        x, y, w, h = rect
        self._camera().caught_up()
        return self._camera().picture()[y:y + h, x:x + w].copy()

    def with_drawings(self, own: Own) -> np.ndarray | None:
        glass = next((s for s in windows.on_screen() if own.overlay and s.number == own.overlay), None)
        if glass is None or self._with_us:
            return None
        small = self._camera().only(own.overlay, glass.rect[2:])
        if small is None:
            return None
        there = (small >> 24) > FAINT
        k = small.shape[1] / glass.rect[2]
        (x, y), r = quartz.pointer(), ARROWHEAD * k
        x, y = (x - glass.rect[0]) * k, (y - glass.rect[1]) * k
        there[max(0, int(y - r)):max(0, int(y + r)), max(0, int(x - r)):max(0, int(x + r))] = False
        return self._camera().with_window(own.overlay) if there.any() else None

    def shows(self, id: int, picture: np.ndarray, scale: float) -> bool:
        s = next((s for s in windows.on_screen() if s.number == id), None)
        return s is None or s.alpha > 0.9               # they fade in

    # ---- the windows of programs

    def _px(self, r: windows.Rect) -> Rect:
        (x0, y0), (x1, y1) = self.where().px(r[0], r[1]), self.where().px(r[0] + r[2], r[1] + r[3])
        return x0, y0, x1 - x0, y1 - y0

    def _window(self, s: Shown) -> Window:
        p = whose.program(s.pid)
        title = s.title or windows.of_whole(s, windows.of_programs()).title
        return Window(s.number, title, p.name, s.pid, self._px(s.rect), tuple(n for n in (p.id, p.folder) if n))

    def clients(self) -> list[int]:
        return [s.number for s in windows.of_programs()]

    def windows(self) -> list[Window]:
        return [self._window(s) for s in windows.of_programs()]

    def describe(self, id: int) -> Window | None:
        s = windows.anywhere(id) if id else None
        return s and self._window(s)

    def title_of(self, id: int) -> str:
        return next((s.title for s in windows.on_screen() if s.number == id), "")

    def is_shown(self, id: int) -> bool:
        return any(s.number == id for s in windows.on_screen())

    def active(self) -> int:
        return Ours.has_keyboard or windows.active()

    def activate(self, id: int, wait: float = 1.0) -> bool:
        if Ours.has_keyboard and id != Ours.has_keyboard:
            Ours.aside(True)                            # gives it back; and is there again at once, for it must not be deaf for longer
            Ours.aside(False)
        return windows.is_front(id) or windows.activate(id, wait)

    def top_at(self, x: int, y: int, skip: Container[int] = ()) -> int:
        return windows.top_at(*self.where().desktop(x, y), _Both(skip, self._passing))

    def client_at(self, x: int, y: int) -> int:
        top = self.top_at(x, y)
        return top if top in self.clients() else 0

    def frame(self, id: int) -> int:
        return id

    def is_desktop(self, id: int) -> bool:
        return False                                    # it is in no list of windows here

    def is_splash(self, id: int) -> bool:
        return False                                    # nobody can tell

    def on_dock(self, x: int, y: int) -> bool:
        return windows.on_dock(*self.where().desktop(x, y))

    def closed_by(self, x: int, y: int, scale: float) -> int:
        return windows.closed_by(*self.where().desktop(x, y))

    def reachable(self, id: int) -> bool:
        """What macOS itself asks, for a permission or a password, is for the person alone."""
        s = windows.anywhere(id)
        return s is None or whose.program(s.pid).id not in whose.ONLY_FOR_THE_PERSON

    # ---- our own windows

    def gets_keys(self, ids: Container[int]) -> bool:
        return self.active() in ids

    @contextmanager
    def let_through(self, ids: Sequence[int]) -> Iterator[None]:
        Ours.aside(True)
        # Our ui has done it, but the window server is told of it a little later. By then the mouse is where the click will be.
        if not quartz.until(lambda: (skylight.window_at(*quartz.pointer()) or (0, 0))[0] not in ids, STEPS_ASIDE):
            Ours.aside(False)
            raise Refused("own_window", "our own window still takes the mouse")
        before, self._passing = self._passing, self._passing | frozenset(ids)
        try:
            yield
        finally:
            self._passing = before
            Ours.aside(False)


class _Both:
    def __init__(self, a: Container[int], b: Container[int]):
        self._a, self._b = a, b

    def __contains__(self, id: object) -> bool:
        return id in self._a or id in self._b
