"""The screen through Windows' own magnifier: old and called deprecated, but on Windows 10 the only way to leave out windows without anybody else
missing them. Others have measured 12 to 45 ms for 1920x1080 on Windows 10 22H2. WebRTC used it with one monitor only ("crashes sometimes" with
several) and has given it up. It is here to be measured; nothing in the program uses it."""
from __future__ import annotations

import ctypes as C

import numpy as np
from more_win32 import MAGCALLBACK, MagImageHeader

from wincap.com import P
from wincap.mirror import Refused
from wincap.monitors import Monitor
from wincap.win32 import RECT, WNDPROC, W, WindowClass, last_error

LAYERED, CHILD_VISIBLE, EXCLUDE = 0x80000, 0x50000000, 0


class Magnifier:
    """Everything here has to happen on one thread."""

    def __init__(self, monitor: Monitor):
        self.monitor = m = monitor
        self.trouble, self.header = "", ""
        self._came = np.zeros((0, 0), np.uint32)
        if not W.MagInitialize():
            raise Refused(f"MagInitialize: error {last_error()}")
        self._procedure, self._callback = WNDPROC(lambda *a: W.DefWindowProcW(*a)), MAGCALLBACK(self._scaled)
        module = W.GetModuleHandleW(None)
        kind = WindowClass(cbSize=C.sizeof(WindowClass), lpfnWndProc=self._procedure, hInstance=module, lpszClassName="WincapMagnifierHost")
        W.RegisterClassExW(C.byref(kind))
        # The host is never shown. The magnifier in it has the size of the monitor, so that nothing is scaled.
        self._host = W.CreateWindowExW(LAYERED, "WincapMagnifierHost", None, 0, 0, 0, 0, 0, None, None, module, None)
        self._glass = W.CreateWindowExW(0, "Magnifier", None, CHILD_VISIBLE, 0, 0, m.width, m.height, self._host, None, module, None)
        if not self._glass or not W.MagSetImageScalingCallback(self._glass, self._callback):
            error = last_error()
            self.close()
            raise Refused(f"no magnifier: error {error}")

    def picture(self, without: list[int]) -> np.ndarray:
        """The monitor as it is now, without these windows of whatever program."""
        m, windows = self.monitor, (P * max(1, len(without)))(*without)
        if not W.MagSetWindowFilterList(self._glass, EXCLUDE, len(without), windows):
            raise Refused(f"MagSetWindowFilterList: error {last_error()}")
        self._came = np.zeros((0, 0), np.uint32)
        if not W.MagSetWindowSource(self._glass, RECT(m.left, m.top, m.left + m.width, m.top + m.height)):       # calls _scaled before it returns
            raise Refused(f"MagSetWindowSource: error {last_error()}")
        if not self._came.size:
            raise Refused(f"no picture came {self.trouble}")
        return self._came

    def _scaled(self, window: int, source: int, header: MagImageHeader, target: int, target_header: MagImageHeader, unclipped: RECT, clipped: RECT,
                dirty: int) -> int:
        try:
            self.header = f"{header.width}x{header.height} stride {header.stride} offset {header.offset} size {header.cbSize} format {header.format.Data1:08X}"
            # The picture begins `offset` bytes into the memory, but that is not larger for it: the last few pixels are not there.
            room = np.zeros(header.stride * header.height, np.uint8)
            there = min(room.size, header.cbSize - header.offset)
            C.memmove(room.ctypes.data, source + header.offset, there)
            self._came = room.view(np.uint32).reshape(header.height, header.stride // 4)[:, :header.width] | np.uint32(0xFF000000)
        except Exception as e:                      # an exception would get lost inside Windows
            self.trouble = f"{type(e).__name__}: {e}"
        return 1

    def close(self) -> None:
        if self._host:
            W.DestroyWindow(self._host)             # before MagUninitialize
        W.MagUninitialize()
