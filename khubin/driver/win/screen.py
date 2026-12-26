"""The screen in use as the driver sees it: its windows, and its pictures.

Windows 11 leaves our own windows out of our pictures by itself (capture/session.py). Elsewhere they are in there, `sees_us` is true, and it is as on
X11: the shared part does not judge the places where they are, and for a picture for the AI and for the place of a click the curtain is
drawn before them for a moment (curtain.py). Which of the two it is shows with the first picture, and may change while the resolution does.
"""
from __future__ import annotations

import ctypes as C
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Container, Iterator, Sequence

import numpy as np

from ..own import Unseen
from ..settle import MARKER
from ..system import Monitor, Pointer, Rect, Window
from . import forward, programs, reach, windows
from .api import POINT, user32
from .capture.eye import Eye, eye
from .capture.mirror import Mirror
from .capture.monitors import Display, describe, display_at, displays
from .curtain import BAR, DRAWINGS, Cord, cord_of

if TYPE_CHECKING:
    from ..own import Own

RUN_BOX = 12298                 # the number of the field in the box that Win+R opens. It belongs to the Explorer, and what is written there is a command
EDGE = 3                        # css px around our bar: its soft edge

_used: Monitor | None = None    # the screen in use, for all of this process
_our_ui: Any = None             # its Own, once somebody has shown it to us: it always knows the windows of the moment


class Screen(Unseen):
    """See Screen in driver/system.py."""
    aside: ClassVar[Callable[[bool], None]] = staticmethod(lambda on: None)     # what System.prepare was given

    def __init__(self, with_us: bool = False) -> None:
        self.sees_us = with_us                          # until the first picture has been taken, see _look_at
        self._with_us = with_us
        self._mirror: Mirror | None = None
        self._pixels, self._n = np.zeros((0, 0), np.uint32), -1
        self._covered: np.ndarray | None = None         # which pixels of the last picture we have given, in half size, show something of ours

    def close(self) -> None:
        self._mirror, self._pixels = None, np.zeros((0, 0), np.uint32)

    # ---- the screen in use

    def monitors(self) -> list[Monitor]:
        there = displays()
        if not there:
            raise OSError("there is no monitor at this moment")
        return [Monitor(d.handle if len(there) > 1 else 0, d.left, d.top, d.width, d.height, d.scale) for d in there]

    def use(self, monitor: Monitor) -> None:
        global _used
        _used = monitor

    def where(self) -> Monitor:
        return _used or self.monitors()[0]

    def _display(self) -> Display:
        m = self.where()
        found = describe(m.id) or describe(display_at(int(m.x), int(m.y)))
        if found is None:
            raise OSError("there is no monitor at this moment")
        return found

    def size(self) -> tuple[int, int]:
        d = self._display()
        return d.width, d.height

    def pointer(self) -> Pointer:
        p = POINT()
        user32.GetCursorPos(C.byref(p))
        return Pointer(*self.where().px(p.x, p.y))

    def _here(self, r: Rect) -> Rect:
        return (*self.where().px(r[0], r[1]), r[2], r[3])

    # ---- pictures

    def _look_at(self, fresh: bool = False) -> Eye:
        """Bring the eye up to date that this Screen looks through."""
        handle = self._display().handle
        e = eye(handle)
        e.ours = tuple(w for w in (*_our_ui.bars, _our_ui.overlay) if w) if _our_ui else ()
        e.update(fresh)
        if self._with_us and e.clean:
            e = eye(handle, everything=True)
            e.update(fresh)
        self.sees_us = not e.clean or self._with_us
        return e

    def _meet(self, own: Own) -> None:
        """Nobody tells a Screen what is ours before it is asked for something that has to do with it. From then on all of them know."""
        global _our_ui
        _our_ui = own

    def grab(self) -> np.ndarray:
        e, self._covered = self._look_at(), None
        with e.lock:
            if e.mirror is not self._mirror or self._pixels.shape != e.mirror.pixels.shape:
                self._mirror, self._pixels = e.mirror, e.mirror.pixels.copy()
            elif e.mirror.n != self._n:
                e.mirror.copy_since(self._n, self._pixels)
            self._n = e.mirror.n
        return self._pixels

    def catch_up(self) -> bool:
        self._look_at(fresh=True)
        return True

    def part(self, rect: Rect) -> np.ndarray:
        x, y, w, h = rect
        e, self._covered = self._look_at(fresh=True), None
        if not self.sees_us or not _our_ui or not (kinds := self._ours_in(rect)):
            with e.lock:
                return e.mirror.pixels[y:y + h, x:x + w].copy()
        clean = self._behind(e, kinds)
        if clean is not None:
            return clean[y:y + h, x:x + w].copy()
        with e.lock:
            picture = e.mirror.pixels.copy()
        self._covered = self._cover(picture)
        return picture[y:y + h, x:x + w].copy()

    def with_drawings(self, own: Own) -> np.ndarray | None:
        self._meet(own)
        if not own.overlay or not user32.IsWindowVisible(own.overlay):
            return None
        return self._look_at().with_window(own.overlay)

    def without(self, own: Own, picture: np.ndarray, scale: float) -> list[Rect]:
        """What it returns has to be compared with care: where our drawings are, for they stay in the picture for the AI."""
        first = _our_ui is not own
        self._meet(own)
        e = self._look_at() if first else eye(self._display().handle)
        if not self.sees_us:
            if first:
                with e.lock:
                    np.copyto(picture, e.mirror.pixels)
            return []
        kinds, clean = self._ours_in((0, 0, picture.shape[1], picture.shape[0])), None
        if not kinds:
            return []
        cord = self._cord()
        if cord and e.away():
            e.back(cord, wait=True)                     # the last click has taken the drawings away as well, and here the AI is to see them
        try:
            if kinds & BAR and (behind := self._behind(e, BAR)) is not None:
                np.copyto(picture, behind)
                kinds &= ~BAR
            if kinds & DRAWINGS and (clean := self._behind(e, DRAWINGS | BAR)) is not None:
                kinds &= ~DRAWINGS
        finally:
            if cord:
                e.back(cord)
        if kinds & BAR:
            _paint_over(picture, self._places(BAR))
        if clean is None:
            self._covered = self._cover(picture) if kinds else None
        else:
            different = picture != clean
            h, w = different.shape
            self._covered = np.pad(different, ((0, h % 2), (0, w % 2))).reshape((h + 1) // 2, 2, (w + 1) // 2, 2).any(axis=(1, 3))
        return [(0, 0, picture.shape[1], picture.shape[0])] if self._covered is not None else []

    def without_drawings(self, own: Own, picture: np.ndarray, part: np.ndarray, rect: Rect) -> None:
        self._meet(own)
        x, y, w, h = rect
        if self.sees_us and self._ours_in(rect) & DRAWINGS and (clean := self._behind(eye(self._display().handle), DRAWINGS | BAR)) is not None:
            np.copyto(part, clean[y:y + h, x:x + w])

    def hidden(self, own: Own, rect: Rect) -> np.ndarray:
        """Asked about the picture, or the part of one, that this Screen has given last."""
        self._meet(own)
        x, y, w, h = rect
        if self._covered is None:
            return super().hidden(own, rect)
        return self._covered[y // 2:(y + h + 1) // 2, x // 2:(x + w + 1) // 2].copy()

    def shows(self, id: int, picture: np.ndarray, scale: float) -> bool:
        """Has it drawn anything yet? Five lines across it are looked at: the title, the buttons at the bottom, and three in between. (While it is
        still growing out of the ground the picture changes all the time, which settle.py sees by itself.)"""
        if not windows.is_shown(id) or (r := windows.visible_rect(id)) is None:
            return True                                 # it has gone again
        if windows.class_of(id) == "ApplicationFrameWindow" and windows.program_of(id) == windows.process_of(id):
            return False                                # a store program: its frame shows a picture of its icon until the program itself is in there
        left, top, w, h = self._here(r)
        x0, y0, x1, y1 = max(0, left), max(0, top), min(picture.shape[1], left + w), min(picture.shape[0], top + h)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return True                                 # there is nothing to see of it here
        high, edge = y1 - y0, min(round(22 * scale), (y1 - y0) // 2)
        lines = (picture[y0 + row, x0:x1] for row in (edge, high * 3 // 10, high // 2, high * 7 // 10, high - 1 - edge))
        return any(line.min() != line.max() for line in lines)

    # ---- where our own windows are in the pictures

    def _places(self, kind: int) -> list[tuple[slice, slice]]:
        """Where they can be seen on this monitor. Our drawings lie over all of it."""
        w, h = self.size()
        if kind == DRAWINGS:
            return [np.s_[0:h, 0:w]] if _our_ui.overlay and user32.IsWindowVisible(_our_ui.overlay) else []
        edge, out = round(EDGE * self.where().scale), []
        for x, y, rw, rh in (r for bar in _our_ui.bars for r in self.shape(bar)):
            x0, y0, x1, y1 = max(0, x - edge), max(0, y - edge), min(w, x + rw + edge), min(h, y + rh + edge)
            if x0 < x1 and y0 < y1:
                out.append(np.s_[y0:y1, x0:x1])
        return out

    def _ours_in(self, rect: Rect) -> int:
        """The kinds of our windows that can be seen in this place."""
        x, y, w, h = rect
        in_it: Callable[[tuple[slice, slice]], bool] = lambda p: p[0].start < y + h and y < p[0].stop and p[1].start < x + w and x < p[1].stop
        return sum(kind for kind in (BAR, DRAWINGS) if any(map(in_it, self._places(kind))))

    def _cord(self) -> Cord | None:
        window = next(iter(_our_ui.bars), 0) or _our_ui.overlay
        return cord_of(window) if window else None

    def _behind(self, e: Eye, kinds: int) -> np.ndarray | None:
        cord = self._cord()
        return e.behind(cord, kinds, [p for kind in (BAR, DRAWINGS) if kinds & kind for p in self._places(kind)]) if cord else None

    def _cover(self, picture: np.ndarray) -> np.ndarray:
        """What can be told of it without the help of our ui: the bar, and the AI's arrow at the mouse."""
        h, w = picture.shape
        cover, r, p = np.zeros(((h + 1) // 2, (w + 1) // 2), bool), round(MARKER * self.where().scale), self.pointer()
        arrow = [np.s_[max(0, p.y - r):max(0, p.y + r), max(0, p.x - r):max(0, p.x + r)]] if self._places(DRAWINGS) else []
        for rows, cols in (*self._places(BAR), *arrow):
            cover[rows.start // 2:(rows.stop + 1) // 2, cols.start // 2:(cols.stop + 1) // 2] = True
        return cover

    # ---- the windows of programs

    def clients(self) -> list[int]:
        return windows.clients()

    def windows(self) -> list[Window]:
        return [w for h in windows.clients() if (w := self.describe(h))]

    def describe(self, id: int) -> Window | None:
        if not id or not user32.IsWindow(id) or (rect := windows.visible_rect(id)) is None:
            return None
        cls, (app, names) = windows.class_of(id), programs.called(id)
        if cls in windows.DESKTOP:
            app = "Windows"                             # the Explorer runs the taskbar too, and that is no window with files
        elif cls == "#32770" and app == "File Explorer" and user32.GetDlgItem(id, RUN_BOX):
            app = "Run"
        return Window(id, windows.title_of(id), app, windows.program_of(id), self._here(rect), names)

    def title_of(self, id: int) -> str:
        return windows.title_of(id)

    def is_shown(self, id: int) -> bool:
        return windows.is_shown(id)

    def active(self) -> int:
        return windows.active()

    def activate(self, id: int, wait: float = 1.0) -> bool:
        return forward.activate(id, wait)

    def top_at(self, x: int, y: int, skip: Container[int] = ()) -> int:
        return windows.top_at(*map(round, self.where().desktop(x, y)), skip)

    def client_at(self, x: int, y: int) -> int:
        found = self.top_at(x, y)
        return found if found and windows.is_program(found) else 0

    def frame(self, id: int) -> int:
        return id

    def is_desktop(self, id: int) -> bool:
        return windows.class_of(id) in windows.ICONS

    def is_splash(self, id: int) -> bool:
        return windows.is_splash(id)

    def on_dock(self, x: int, y: int) -> bool:
        return windows.class_of(self.top_at(x, y)) in windows.TASKBARS

    def closed_by(self, x: int, y: int, scale: float) -> int:
        return windows.closed_by(*map(round, self.where().desktop(x, y)), scale)

    def reachable(self, id: int) -> bool:
        return reach.reachable(id)

    # ---- our own windows

    def gets_keys(self, ids: Container[int]) -> bool:
        return windows.front() in ids

    def shape(self, id: int) -> list[Rect]:
        return [self._here(r) for r in windows.shape(id)]

    @contextmanager
    def let_through(self, ids: Sequence[int]) -> Iterator[None]:
        """Another process may not cut a window: our ui does it."""
        self.aside(True)
        try:
            yield
        finally:
            self.aside(False)


def _paint_over(picture: np.ndarray, places: list[tuple[slice, slice]]) -> None:
    """Better the colour of the surroundings than something that the AI takes for a window."""
    rows, cols = (slice(min(p[i].start for p in places), max(p[i].stop for p in places)) for i in (0, 1))
    around = picture[max(0, rows.start - 1), cols] if rows.start else picture[min(picture.shape[0] - 1, rows.stop), cols]
    values, counts = np.unique(around, return_counts=True)
    picture[rows, cols] = values[counts.argmax()]
