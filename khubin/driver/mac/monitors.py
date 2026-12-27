"""Which monitors there are. macOS knows them by a number that is never 0; we say 0 when it is the only one."""
from __future__ import annotations

import Quartz as Q

from ..system import Monitor


def _ids() -> list[int]:
    """The main one first. It is there even when it sleeps."""
    main = Q.CGMainDisplayID()
    wrong, ids, count = Q.CGGetActiveDisplayList(16, None, None)
    return sorted(ids[:count] if not wrong and count else [main], key=lambda i: i != main)


def _measured(display: int, id: int) -> Monitor:
    """How many px a point has is said by the mode: 2 on a Retina display, and "More Space" shows more px than the panel has."""
    b, mode = Q.CGDisplayBounds(display), Q.CGDisplayCopyDisplayMode(display)
    density = Q.CGDisplayModeGetPixelWidth(mode) / b.size.width if mode and b.size.width else 1.0
    return Monitor(id, b.origin.x, b.origin.y, b.size.width, b.size.height, density, density)


def monitors() -> list[Monitor]:
    ids = _ids()
    return [_measured(i, i if len(ids) > 1 else 0) for i in ids]


def display_of(m: Monitor) -> int:
    """The main one in the place of one that has been unplugged."""
    ids = _ids()
    return m.id if m.id in ids else ids[0]


def as_it_is(m: Monitor) -> Monitor:
    """The same one right now: it may have got another resolution or another place."""
    return _measured(display_of(m), m.id)


def pixels(m: Monitor) -> tuple[int, int]:
    return round(m.w * m.density), round(m.h * m.density)
