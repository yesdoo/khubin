"""Sees when a window has been painted anew: the sign that a program has worked off what it was sent."""
from __future__ import annotations

import ctypes as C
import select
import time

from ..stop import Stop
from .x11 import DAMAGE, DAMAGE_NON_EMPTY, INT, X, Display, XEvent


class Repaints:
    """Watches one window. Every compositing window manager depends on these events, so they can be relied on.
    The connection must not be used for any other events."""

    def __init__(self, d: Display, window: int):
        self._d = d
        self._id = 0
        base, error = INT(), INT()
        if window and DAMAGE.XDamageQueryExtension(d.p, C.byref(base), C.byref(error)):
            self._event = base.value
            with d.trap() as errors:
                made = DAMAGE.XDamageCreate(d.p, window, DAMAGE_NON_EMPTY)
            self._id = 0 if errors else made        # the window may have closed just now

    def seen(self) -> bool:
        """Has the window been painted since the last time this was asked?"""
        d, event, painted = self._d, XEvent(), False
        while X.XPending(d.p):
            X.XNextEvent(d.p, C.byref(event))
            painted |= bool(self._id) and event.type == self._event and event.damage.damage == self._id
        if painted:
            DAMAGE.XDamageSubtract(d.p, self._id, 0, 0)     # only then does the server tell us again
            d.flush()
        return painted

    def wait(self, seconds: float, stop: Stop, generation: int) -> bool:
        """Wait for the next painting, at most this long."""
        until = time.monotonic() + seconds
        while not self.seen():
            left = until - time.monotonic()
            if left <= 0:
                return False
            stop.check(generation)
            select.select([self._d.fd], [], [], min(left, 0.01))
        return True

    def close(self) -> None:
        if self._id:
            with self._d.trap():                    # the window may be gone, and its damage object with it
                DAMAGE.XDamageDestroy(self._d.p, self._id)
            self._id = 0
