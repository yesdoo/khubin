"""Pictures through GDI: the old way, which works nearly everywhere, also where no graphics card says that a monitor is its own.

It copies the whole monitor each time to see whether anything has changed, and may make the mouse pointer flicker. So it comes last."""
from __future__ import annotations

import ctypes as C
import time

import numpy as np

from .com import P
from .mirror import Locked, Lost, Mirror, Refused
from .monitors import Monitor, desktop_is_ours
from .win32 import BitmapInfo, W, last_error

SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
AT_MOST = 1 / 20                # seconds between two pictures


class Gdi:
    name = "gdi"
    leaves_out = False
    factory = None
    # Without CAPTUREBLT a window that has asked to be left out of pictures comes out black; with it, one sees what lies below.
    how = SRCCOPY | CAPTUREBLT

    def __init__(self, monitor: Monitor):
        self.monitor = m = monitor
        self._screen = W.GetDC(None)                    # all monitors together, in real pixels
        self._memory = W.CreateCompatibleDC(self._screen)
        info, bits = BitmapInfo(biSize=40, biWidth=m.width, biHeight=-m.height, biPlanes=1, biBitCount=32), P()       # upright, not upside down
        self._before = None
        self._bitmap = W.CreateDIBSection(self._memory, C.byref(info), 0, C.byref(bits), None, 0)
        if not self._bitmap or not bits.value:
            self.close()
            raise Refused(f"no memory for a picture: {last_error()}")
        self._before = W.SelectObject(self._memory, self._bitmap)
        self._pixels = np.ndarray((m.height, m.width), np.uint32, (C.c_char * (4 * m.width * m.height)).from_address(bits.value))
        self._next = 0.0

    def update(self, mirror: Mirror) -> bool:
        if (now := time.perf_counter()) < self._next:
            return False
        self._next = max(self._next, now) + AT_MOST
        n = mirror.n
        self.now(mirror)
        return mirror.n != n

    def now(self, mirror: Mirror) -> None:
        """The screen as it is at this moment."""
        m = self.monitor
        if not W.BitBlt(self._memory, 0, 0, m.width, m.height, self._screen, m.left, m.top, self.how):
            error = last_error()
            raise Lost(f"BitBlt: error {error}") if desktop_is_ours() else Locked(f"BitBlt: error {error}")
        W.GdiFlush()                                    # only now is all of it in our memory
        np.bitwise_or(self._pixels, 0xFF000000, out=self._pixels)
        if mirror.n and np.array_equal(self._pixels, mirror.pixels):
            return                                      # nobody else tells us that nothing has happened
        np.copyto(mirror.pixels, self._pixels)
        mirror.changed(None, time.perf_counter())

    def close(self) -> None:
        self._pixels = np.zeros((0, 0), np.uint32)          # what it showed is about to go
        if self._bitmap:
            if self._before:
                W.SelectObject(self._memory, self._before)
            W.DeleteObject(self._bitmap)
        if self._memory:
            W.DeleteDC(self._memory)
        if self._screen:
            W.ReleaseDC(None, self._screen)
        self._bitmap = self._memory = self._screen = None
