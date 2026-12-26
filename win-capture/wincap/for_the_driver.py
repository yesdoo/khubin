"""The questions that the shared part of the driver puts to a camera, with the names they have on Linux (tandem/driver/capture.py, repaints.py).

settle.py and same.py can stay as they are with this, but for one thing: before settle.py believes that the screen is at rest, and before a click,
`refresh` has to be called, because a picture may still be under way. (On Linux it has nothing to do.) service.py takes both pictures of `look`
instead of taking the bar out of one: the first is shrunk for the AI, and of the second, in which nothing of ours is to be seen, the half size is
kept for comparing. Nothing in it is hidden.
All places are counted from the corner of the monitor: left, top, width, height.
"""
from __future__ import annotations

import ctypes as C

import numpy as np

from .com import U32
from .mirror import Mirror
from .screen import Camera, Own, Place, Screen
from .win32 import RECT, W

EXTENDED_FRAME_BOUNDS, CLOAKED = 9, 14          # DWMWA_...
DRAWING_EDGE = 6                                # px around what we have drawn that count as part of it


def visible_rect(window: int, screen: Screen) -> Place | None:
    """What one sees of a window, on this monitor: without the invisible border by which it is resized. None when it cannot be seen."""
    r, cloaked, m = RECT(), U32(), screen.monitor
    W.DwmGetWindowAttribute(window, CLOAKED, C.byref(cloaked), 4)       # on another virtual desktop, or an app that sleeps
    if cloaked.value or not W.IsWindowVisible(window) or W.DwmGetWindowAttribute(window, EXTENDED_FRAME_BOUNDS, C.byref(r), C.sizeof(r)):
        return None
    l, t, right, b = max(r.left - m.left, 0), max(r.top - m.top, 0), min(r.right - m.left, m.width), min(r.bottom - m.top, m.height)
    return (l, t, right - l, b - t) if right > l and b > t else None


class DriverCamera(Camera):
    def without_ours(self, own: Own, rect: Place) -> np.ndarray:
        """A place as it is now without anything of ours, for `zoom`. The curtain is drawn only when something of ours is there."""
        if self.screen.clean or not self.hidden(own, rect).any():
            self.refresh()
            return self.part(rect)
        x, y, w, h = rect
        return self.look()[1][y:y + h, x:x + w].copy()

    def programs(self, own: Own, rect: Place) -> np.ndarray | None:
        """A place as the programs' windows have drawn it, without anything of ours. None when it cannot be told apart."""
        picture = self.part(rect)
        return picture if self.screen.clean else None

    def hidden(self, own: Own, rect: Place) -> np.ndarray:
        """Which pixels of a place, in half size, lie below our bar or our drawings. None of them when a session leaves these out."""
        x, y, w, h = rect
        spots = np.zeros(((h + 1) // 2, (w + 1) // 2), bool)
        for left, top, width, height in () if self.screen.clean else (*own.shown, *own.drawn):
            l, t = left - self.screen.monitor.left - x - DRAWING_EDGE, top - self.screen.monitor.top - y - DRAWING_EDGE
            r, b = l + width + 2 * DRAWING_EDGE, t + height + 2 * DRAWING_EDGE
            spots[max(0, t) // 2:max(0, b + 1) // 2, max(0, l) // 2:max(0, r + 1) // 2] = True
        return spots

    def shows(self, window: int, screen: np.ndarray, scale: float) -> bool:
        """Has a program's new window drawn anything yet? Five lines across it are looked at: the title, the buttons at the bottom, and
        three in between. (While it is still growing out of the ground the picture changes all the time, which settle.py sees by itself.)"""
        if (r := visible_rect(window, self.screen)) is None or r[2] < 8 or r[3] < 8:
            return True                         # it has gone again, or there is nothing to see of it
        x, y, w, h = r
        edge = min(round(22 * scale), h // 2)
        lines = [screen[y + row, x:x + w] for row in (edge, h * 3 // 10, h // 2, h * 7 // 10, h - 1 - edge)]
        return any(line.min() != line.max() for line in lines)


class Repaints:
    """Sees when a window has been painted anew: the sign that a program has worked off what it was sent."""

    def __init__(self, camera: Camera, window: int):
        self._screen, self._window = camera.screen, window
        self._mirror: Mirror | None = None
        self._n = 0
        self.seen()

    def seen(self) -> bool:
        """Has something changed where the window is since the last time this was asked?"""
        s = self._screen
        with s.lock:
            s.update()
            same, before = s.mirror is self._mirror, self._n
            self._mirror, self._n = s.mirror, s.mirror.n
            changes = s.mirror.since(before) if same else None
        if changes == [] or (r := visible_rect(self._window, s)) is None:
            return False
        return changes is None or any(l < r[0] + r[2] and r[0] < right and t < r[1] + r[3] and r[1] < b for l, t, right, b in changes)
