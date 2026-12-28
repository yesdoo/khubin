"""Pictures through GDI: the old way, which works nearly everywhere, also where no graphics card says that a monitor is its own.

It copies the whole monitor each time to see whether anything has changed, waits for Windows to put the screen together (16 ms or more, as measured
on GitHub's machines), and may make the mouse pointer flicker. So it comes last."""
from __future__ import annotations

import ctypes as C
import time

import numpy as np

from ..api import PTR, error, gdi32, user32
from ..reach import desktop_is_ours
from .layouts import BitmapInfo
from .mirror import Locked, Lost, Mirror
from .monitors import Display

SRCCOPY, CAPTUREBLT = 0x00CC0020, 0x40000000
AT_MOST = 1 / 20                # seconds between two pictures


class Gdi:
    name = "gdi"
    leaves_out = False
    factory = None
    # CAPTUREBLT is for windows with transparency. Server 2022, 2025 and Windows 11 give the same pictures without it; Windows 10 has not been tried.
    how = SRCCOPY | CAPTUREBLT

    def __init__(self, monitor: Display):
        self.monitor = m = monitor
        screen = user32.GetDC(None)
        self._memory = gdi32.CreateCompatibleDC(screen)
        user32.ReleaseDC(None, screen)
        info, bits = BitmapInfo(biSize=40, biWidth=m.width, biHeight=-m.height, biPlanes=1, biBitCount=32), PTR()       # upright, not upside down
        self._before = None
        self._bitmap = gdi32.CreateDIBSection(self._memory, C.byref(info), 0, C.byref(bits), None, 0)
        if not self._bitmap or not bits.value:
            why = error()
            self.close()
            raise Lost(f"no memory for a picture: {why}")
        self._before = gdi32.SelectObject(self._memory, self._bitmap)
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
        m, screen = self.monitor, user32.GetDC(None)         # all monitors together. Only the thread that has taken it may give it back
        done, why = gdi32.BitBlt(self._memory, 0, 0, m.width, m.height, screen, m.left, m.top, self.how), error()
        user32.ReleaseDC(None, screen)
        if not done:
            raise Lost(f"BitBlt: error {why}") if desktop_is_ours() else Locked(f"BitBlt: error {why}")
        gdi32.GdiFlush()                                    # only now is all of it in our memory
        np.bitwise_or(self._pixels, 0xFF000000, out=self._pixels)
        if mirror.n and np.array_equal(self._pixels, mirror.pixels):
            return                                      # nobody else tells us that nothing has happened
        np.copyto(mirror.pixels, self._pixels)
        mirror.changed(None, time.perf_counter())

    def close(self) -> None:
        self._pixels = np.zeros((0, 0), np.uint32)          # what it showed is about to go
        if self._bitmap:
            if self._before:
                gdi32.SelectObject(self._memory, self._before)
            gdi32.DeleteObject(self._bitmap)
        if self._memory:
            gdi32.DeleteDC(self._memory)
        self._bitmap = self._memory = None
