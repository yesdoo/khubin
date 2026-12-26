"""A few pixels of the screen, to see whether our windows really look as they should.

WebView2 renews itself every few weeks without asking, and in 2026 see-through pages suddenly had an opaque background: in the preview of
145, and by one report in 154. A window over the whole screen that turns opaque would be a disaster, so we look instead of trusting.
"""
from __future__ import annotations

import ctypes as C

from . import win32 as w
from ..system import Rect

Colour = tuple[int, int, int]


def look(area: Rect, columns: int = 1, rows: int = 1, layered: bool = True) -> list[Colour]:
    """columns x rows pixels, evenly spread over this part of the screen (real pixels), row by row. [] when the screen cannot be
    read, as while it is locked.

    layered: with CAPTUREBLT. By Microsoft's words layered windows, and the glass is one, are left out without it. Both servers and
    Windows 11 have them in the picture all the same; Windows 10 has not been tried. But the flag "makes the cursor blink", notes RustDesk
    in its code, so whoever looks at a window that is not layered does without."""
    screen = w.GetDC(None)
    memory = w.CreateCompatibleDC(screen)
    header = w.BITMAPINFOHEADER(biSize=C.sizeof(w.BITMAPINFOHEADER), biWidth=columns, biHeight=-rows, biPlanes=1, biBitCount=32)
    bits = C.c_void_p()
    bitmap = w.CreateDIBSection(screen, C.byref(header), w.DIB_RGB_COLORS, C.byref(bits), None, 0)
    try:
        if not bitmap or not bits.value:
            return []
        before = w.SelectObject(memory, bitmap)
        w.SetStretchBltMode(memory, w.COLORONCOLOR)         # takes pixels as they are and mixes none
        good = w.StretchBlt(memory, 0, 0, columns, rows, screen, area.x, area.y, area.w, area.h, w.SRCCOPY | (w.CAPTUREBLT if layered else 0))
        w.GdiFlush()
        data = C.string_at(bits.value, 4 * columns * rows)
        w.SelectObject(memory, before)
        return [(data[i + 2], data[i + 1], data[i]) for i in range(0, len(data), 4)] if good else []
    finally:
        w.DeleteObject(bitmap)
        w.DeleteDC(memory)
        w.ReleaseDC(None, screen)


def alike(a: Colour, b: Colour, most: int = 12) -> bool:
    return all(abs(p - q) <= most for p, q in zip(a, b))
