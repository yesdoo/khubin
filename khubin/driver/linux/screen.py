"""The screen in use as the driver sees it: pictures from the camera, windows from the X server and the window manager."""
from __future__ import annotations

import ctypes as C
from contextlib import contextmanager
from typing import TYPE_CHECKING, Container, Iterator, Sequence

import numpy as np

from ..system import Monitor, Pointer, Rect
from . import monitors, windows, x11
from .camera import Camera
from .monitors import View
from .windows import Window

if TYPE_CHECKING:
    from ..own import Own


class Screen:
    """See Screen in driver/system.py. `d` is its connection, which Hand, Keyboard and Watch use as well."""
    sees_us, first_click_is_lost = True, False

    def __init__(self, with_us: bool = False):
        """with_us: they always are."""
        self.d = View()
        self._camera = Camera(self.d)

    def close(self) -> None:
        self._camera.close()

    # ---- the screen in use

    def monitors(self) -> list[Monitor]:
        return monitors.monitors(self.d)

    def use(self, monitor: Monitor) -> None:
        monitors.use(self.d, monitor)

    def where(self) -> Monitor:
        return monitors.used() or self.monitors()[0]

    def size(self) -> tuple[int, int]:
        return self.d.size()

    def pointer(self) -> Pointer:
        return self.d.pointer()

    # ---- pictures

    def grab(self) -> np.ndarray:
        return self._camera.grab()

    def part(self, rect: Rect) -> np.ndarray:
        return self._camera.part(rect)

    def catch_up(self) -> bool:
        return False                            # the X server answers with what is there

    def with_drawings(self, own: Own) -> None:
        return None

    def without(self, own: Own, picture: np.ndarray, scale: float) -> list[Rect]:
        return self._camera.without(own, picture, scale)

    def without_drawings(self, own: Own, picture: np.ndarray, part: np.ndarray, rect: Rect) -> None:
        self._camera.without_drawings(own, picture, part, rect)

    def hidden(self, own: Own, rect: Rect) -> np.ndarray:
        return self._camera.hidden(own, rect)

    def programs(self, own: Own, rect: Rect) -> np.ndarray | None:
        return self._camera.programs(own, rect)

    def shows(self, id: int, picture: np.ndarray, scale: float) -> bool:
        return self._camera.shows(id, picture, scale)

    # ---- the windows of programs

    def clients(self) -> list[int]:
        return windows.clients(self.d)

    def windows(self) -> list[Window]:
        return windows.windows(self.d)

    def describe(self, id: int) -> Window | None:
        return windows.describe(self.d, id)

    def title_of(self, id: int) -> str:
        return windows.title_of(self.d, id)

    def is_shown(self, id: int) -> bool:
        return windows.is_shown(self.d, id)

    def active(self) -> int:
        return windows.active(self.d)

    def activate(self, id: int, wait: float = 1.0) -> bool:
        return windows.activate(self.d, id, wait)

    def top_at(self, x: int, y: int, skip: Container[int] = ()) -> int:
        return windows.top_at(self.d, x, y, skip)

    def client_at(self, x: int, y: int) -> int:
        return windows.client_in(self.d, windows.top_at(self.d, x, y), x, y)

    def frame(self, id: int) -> int:
        return self.d.toplevel(id)

    def is_desktop(self, id: int) -> bool:
        return self._is_of_type(id, "_NET_WM_WINDOW_TYPE_DESKTOP")

    def is_splash(self, id: int) -> bool:
        return self._is_of_type(id, "_NET_WM_WINDOW_TYPE_SPLASH")

    def _is_of_type(self, id: int, type_: str) -> bool:
        return self.d.atom(type_) in self.d.numbers(id, "_NET_WM_WINDOW_TYPE")

    def on_dock(self, x: int, y: int) -> bool:
        return windows.on_dock(self.d, x, y)

    def closed_by(self, x: int, y: int, scale: float) -> int:
        return windows.closed_by(self.d, x, y, scale)

    def reachable(self, id: int) -> bool:
        return True

    # ---- our own windows

    def gets_keys(self, ids: Container[int]) -> bool:
        """GNOME says who has the keyboard only some milliseconds later."""
        d, at, revert = self.d, C.c_ulong(), C.c_int()
        x11.X.XGetInputFocus(d.p, C.byref(at), C.byref(revert))
        window = at.value                       # often a part of a window
        while window not in (0, 1, d.root):
            if window in ids:
                return True
            window = d.parent(window)
        return False

    def shape(self, id: int) -> list[Rect]:
        a = self.d.attributes(id)
        if a is None or a.map_state != x11.VIEWABLE:
            return []
        at = self.d.origin(id) or (a.x, a.y)
        return [(at[0] + r[0], at[1] + r[1], r[2], r[3]) for r in windows.input_shape(self.d, id)]

    @contextmanager
    def let_through(self, ids: Sequence[int]) -> Iterator[None]:
        d, before = self.d, []
        for window in ids:
            before.append((window, windows.input_shape(d, window)))
            x11.EXT.XShapeCombineRectangles(d.p, window, x11.SHAPE_INPUT, 0, 0, None, 0, x11.SHAPE_SET, 0)
            d.sync()
        try:
            yield
        finally:
            for window, shape in before:
                if windows.input_shape(d, window):
                    continue                    # it has shown something else since then, and has said itself what takes clicks
                rects = (x11.Rectangle * len(shape))(*[x11.Rectangle(*r) for r in shape])
                x11.EXT.XShapeCombineRectangles(d.p, window, x11.SHAPE_INPUT, 0, 0, rects, len(shape), x11.SHAPE_SET, 0)
            d.sync()
