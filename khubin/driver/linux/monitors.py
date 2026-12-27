"""The monitors of this computer, and which of them is in use.

The X server draws all of them into one large picture, the root window, and counts from the corner of that. The driver looks at
one monitor and counts from its corner. With a single one both are the same, and then nothing here changes anything.
"""
from __future__ import annotations

import ctypes as C

from ..system import Monitor, Pointer, Rect, inside
from .x11 import RANDR, Attributes, Display

_used: Monitor | None = None            # by every connection of this process
_whole = (0, 0)                         # how large the root window was when that one was chosen


class View(Display):
    """A connection that counts from the upper left corner of the monitor in use."""

    def rect(self) -> Rect:
        """Where that is on the root window right now: xrandr, a new monitor or a remote session change it at any time."""
        w, h = super().size()
        if _used is None or not _used.id:
            return 0, 0, w, h
        if (w, h) != _whole:
            found = monitors(self)
            use(self, next((m for m in found if m.id == _used.id), found[0]))
        m = _used
        return m.x, m.y, m.w, m.h

    def size(self) -> tuple[int, int]:
        return self.rect()[2:]

    def on_root(self, x: int, y: int) -> tuple[int, int]:
        m = _used                           # another thread may choose another one in between
        return (x + m.x, y + m.y) if m else (x, y)

    def _here(self, x: int, y: int) -> tuple[int, int]:
        m = _used
        return (x - m.x, y - m.y) if m else (x, y)

    def attributes(self, window: int) -> Attributes | None:
        """Its place is right only for a window directly below the root. That of any other is told by `origin`."""
        a = super().attributes(window)
        if a is not None:
            a.x, a.y = self._here(a.x, a.y)
        return a

    def origin(self, window: int) -> tuple[int, int] | None:
        at = super().origin(window)
        return at and self._here(*at)

    def pointer(self) -> Pointer:
        return Pointer(*self._here(*super().pointer()))


def monitors(d: Display) -> list[Monitor]:
    """All of them, the main one first. What is shown on two at the same time counts once: the picture is the same."""
    w, h = Display.size(d)
    scale, count, found = scale_of(d), C.c_int(), []
    if infos := RANDR.XRRGetMonitors(d.p, d.root, 1, C.byref(count)):
        found = [Monitor(m.name, m.x, m.y, m.width, m.height, scale) for m in sorted(infos[:count.value], key=lambda m: not m.primary)]
        RANDR.XRRFreeMonitors(infos)
    found = [m for i, m in enumerate(found) if not any(_within(m, other) and (i > j or not _within(other, m)) for j, other in enumerate(found) if j != i)]
    return found if len(found) > 1 else [Monitor(0, 0, 0, w, h, scale)]


def _within(a: Monitor, b: Monitor) -> bool:
    return a.x >= b.x and a.y >= b.y and a.x + a.w <= b.x + b.w and a.y + a.h <= b.y + b.h


def use(d: Display, monitor: Monitor) -> None:
    global _used, _whole
    _whole, _used = Display.size(d), monitor


def used() -> Monitor | None:
    return _used


def free_area(d: Display) -> list[int]:
    """What maximised windows cover on the monitor in use, as [x, y, width, height] from its corner; [] when nobody tells."""
    area = d.numbers(d.root, "_NET_WORKAREA")[:4]
    if _used is None or not _used.id:
        return area                         # this one is about all monitors together
    now = (d.numbers(d.root, "_NET_CURRENT_DESKTOP") or [0])[0]
    each = d.numbers(d.root, f"_GTK_WORKAREAS_D{now}")
    for x, y, w, h in zip(*(each[i::4] for i in range(4))):
        if inside((_used.x, _used.y, _used.w, _used.h), x, y):
            return [x - _used.x, y - _used.y, w, h]
    return []


_scale = 0.0


def scale_of(d: Display) -> float:
    """Screen px per css px, as far as one can tell from the size of the letters; somebody may have enlarged them. Our own
    windows know it exactly, see `own`. X11 has one for all monitors."""
    global _scale
    if not _scale:
        _scale = _guess(d)
    return _scale


def _guess(d: Display) -> float:
    for line in d.text(d.root, "RESOURCE_MANAGER").splitlines():
        if line.startswith("Xft.dpi:"):
            try:
                return max(1.0, round(float(line.split(":", 1)[1]) / 96 * 4) / 4)
            except ValueError:
                break
    return 2.0 if Display.size(d)[0] >= 3200 else 1.0
