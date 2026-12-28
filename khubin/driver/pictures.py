"""Pictures for the AI and for the phone: making them smaller, JPEG, and the last few to compare with before a click."""
from __future__ import annotations

import io
import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable, Iterable

import numpy as np
from PIL import Image

from .system import Monitor, Rect, inside

KEEP = 4                        # pictures remembered for comparing before a click

_bands = ThreadPoolExecutor(4, thread_name_prefix="shrink")     # Pillow lets go of Python's lock while it computes


def _in_bands(source: Image.Image, size: tuple[int, int], make: Callable[[Image.Image, int, int], Image.Image]) -> Image.Image:
    """Build a picture of this size from four strips made at the same time."""
    out = Image.new(source.mode, size)
    edges = [round(size[1] * i / 4) for i in range(5)]
    for top, strip in zip(edges, _bands.map(lambda i: make(source, edges[i], edges[i + 1]), range(4))):
        out.paste(strip, (0, top))
    return out


def shrunk(pixels: np.ndarray, most: tuple[int, int]) -> tuple[Image.Image, np.ndarray]:
    """The picture in at most this size, and its half-size version for later comparison."""
    h, w = pixels.shape
    whole = Image.frombuffer("RGBX", (w, h), np.ascontiguousarray(pixels), "raw", "RGBX", 0, 1)     # really BGRX: turned round below
    half = _in_bands(whole, ((w + 1) // 2, (h + 1) // 2), lambda im, a, b: im.reduce(2, (0, 2 * a, w, min(h, 2 * b)))) if h >= 16 else whole.reduce(2)
    f = max(w / most[0], h / most[1], 1.0)
    size = (round(w / f), round(h / f))
    small = whole if size == (w, h) else half if f >= 2 else whole
    if small.size != size:
        ky, bilinear = small.height / size[1], Image.Resampling.BILINEAR
        small = _in_bands(small, size, lambda im, a, b: im.resize((size[0], b - a), bilinear, (0, a * ky, im.width, b * ky))) if size[1] >= 16 \
            else small.resize(size, bilinear)
    return Image.frombuffer("RGB", size, small.tobytes(), "raw", "BGRX", 0, 1), np.asarray(half)


def jpeg(image: Image.Image, quality: int) -> bytes:
    out = io.BytesIO()
    image.save(out, "JPEG", quality=quality)
    return out.getvalue()


@dataclass
class Shot:
    """A picture the AI was shown, or a part of one."""
    n: int
    k: float                                # screen px per picture px
    size: tuple[int, int]
    origin: tuple[int, int] = (0, 0)        # screen px
    half: np.ndarray | None = None
    hidden: tuple[tuple[tuple[int, int], np.ndarray], ...] = ()     # in `half`: where our bar and our drawings were
    windows: tuple[tuple[int, Rect], ...] = ()                      # of the programs, topmost first
    where: Monitor = Monitor(0, 0, 0, 0, 0, 1.0)                    # the monitor on which it was taken

    def screen(self, x: float, y: float) -> tuple[int, int]:
        return round(self.origin[0] + (x + 0.5) * self.k), round(self.origin[1] + (y + 0.5) * self.k)

    def window_at(self, x: int, y: int) -> int:
        return window_at(self.windows, x, y)

    def picture(self, x: float, y: float) -> tuple[int, int]:
        return round((x - self.origin[0]) / self.k), round((y - self.origin[1]) / self.k)


def window_at(windows: Iterable[tuple[int, Rect]], x: int, y: int) -> int:
    """The topmost of these windows at a point of the screen, 0 for none."""
    return next((w for w, r in windows if inside(r, x, y)), 0)


class Album:
    """The last few pictures, by number. Used by several threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._shots: OrderedDict[int, Shot] = OrderedDict()
        self._n = 0
        self.last: Shot | None = None       # the last picture of the whole screen

    def add(self, **what) -> Shot:
        with self._lock:
            self._n += 1
            shot = self._shots[self._n] = Shot(self._n, **what)
            if shot.half is not None:
                self.last = shot
                whole = [n for n, s in self._shots.items() if s.half is not None]
                for n in whole[:-KEEP]:
                    self._shots[n].half, self._shots[n].hidden = None, ()       # still good for its coordinates
            while len(self._shots) > 200:
                self._shots.popitem(last=False)
            return shot

    def before(self, shot: Shot) -> list[Shot]:
        """Earlier pictures of this monitor, as a whole, that are still remembered, the latest first."""
        with self._lock:
            return [s for n, s in reversed(self._shots.items()) if n < shot.n and s.half is not None and s.where.id == shot.where.id]

    def get(self, n: int) -> Shot | None:
        with self._lock:
            return self._shots.get(n)
