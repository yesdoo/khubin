"""The picture of one monitor in ordinary memory, and when it has changed where."""
from __future__ import annotations

from collections import deque

import numpy as np

from .gpu import Rect


class Lost(Exception):
    """This way of taking pictures has broken off or does not work just now: another resolution, a monitor unplugged, the graphics driver started
    anew, four other programs that do the same. Begin again, now or a little later."""


class Refused(Exception):
    """This way is not to be had here at all, and that will not change: this Windows does not have it."""


class Locked(Exception):
    """The lock screen or the question for the administrator is up. Nobody gets a picture until it has gone."""


class Mirror:
    def __init__(self, width: int, height: int):
        self.pixels = np.zeros((height, width), np.uint32)          # 0xFFRRGGBB
        self.n = 0                                                  # number of the last change
        self.at = 0.0       # when it came (time.perf_counter; on Windows time.monotonic goes in steps of 16 ms up to Python 3.12)
        self._log: deque[tuple[int, list[Rect] | None]] = deque(maxlen=64)

    def changed(self, rects: list[Rect] | None, at: float) -> None:
        """rects: where, None for everywhere."""
        self.n, self.at = self.n + 1, at
        self._log.append((self.n, rects))

    def since(self, n: int) -> list[Rect] | None:
        """Where something is different from the picture number n; None when that may be anywhere."""
        if n == self.n:
            return []
        if not self._log or self._log[0][0] > n + 1:
            return None
        out: list[Rect] = []
        for number, rects in self._log:
            if number > n:
                if rects is None:
                    return None
                out += rects
        return out if len(out) <= 256 else None

    def copy_since(self, n: int, into: np.ndarray) -> None:
        rects = self.since(n)
        if rects is None:
            np.copyto(into, self.pixels)
        for l, t, r, b in rects or ():
            into[t:b, l:r] = self.pixels[t:b, l:r]
