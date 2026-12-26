"""A window of our own to build on."""
from __future__ import annotations

import ctypes as C
import traceback

from ..system import INK, Rect
from . import win32 as w
from .com import RECT


def paint(hex_: str) -> int:
    """"#12151C" as Windows writes colours: blue, green, red."""
    return int(hex_[5:7] + hex_[3:5] + hex_[1:3], 16)


CLASSES = {"Khubin": None, "KhubinPanel": paint(INK)}       # name: the colour behind the page, None for nothing
_windows: dict[int, "Window"] = {}


@w.WNDPROC
def _procedure(hwnd: int, message: int, wide: int, long: int) -> int:
    window = _windows.get(hwnd)
    if window is not None:
        try:
            answer = window.on_message(message, wide, long)
            if answer is not None:
                return answer
        except Exception:                   # one bad message must not end the loop
            traceback.print_exc()
    return w.DefWindowProcW(hwnd, message, wide, long)


def register() -> None:
    for name, colour in CLASSES.items():
        c = w.WNDCLASSEXW(cbSize=C.sizeof(w.WNDCLASSEXW), lpfnWndProc=_procedure, hInstance=w.GetModuleHandleW(None), hCursor=w.LoadCursorW(None, w.IDC_ARROW),
                          lpszClassName=name)
        if colour is not None:
            c.hbrBackground = w.CreateSolidBrush(colour)
        if not w.RegisterClassExW(C.byref(c)):
            raise w.error()


class Window:
    """A top-level window. on_message returns None for everything that Windows shall deal with itself."""

    def __init__(self, title: str, style: int, ex: int, kind: str = "Khubin"):
        self.id: int = w.CreateWindowExW(ex, kind, title, style, 0, 0, 0, 0, None, None, w.GetModuleHandleW(None), None)
        if not self.id:
            raise w.error()
        _windows[self.id] = self

    def on_message(self, message: int, wide: int, long: int) -> int | None:
        return None

    def on_screen(self) -> bool:
        return bool(w.IsWindowVisible(self.id))

    def rect(self) -> Rect:
        r = RECT()
        w.GetWindowRect(self.id, C.byref(r))
        return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)

    def put(self, r: Rect) -> None:
        """Move and resize without taking the keyboard, in px of the whole desktop."""
        w.SetWindowPos(self.id, None, *r, w.SWP_NOACTIVATE | w.SWP_NOOWNERZORDER | w.SWP_NOZORDER)

    def raise_(self) -> None:
        """Above all others that stay on top, too."""
        w.SetWindowPos(self.id, w.HWND_TOPMOST, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE | w.SWP_NOOWNERZORDER)

    def style(self, on: int = 0, off: int = 0) -> None:
        """Change the extended style while the window lives. It is so when this returns."""
        now = w.GetWindowLongPtrW(self.id, w.GWL_EXSTYLE)
        new = (now | on) & ~off
        if new != now:
            w.SetWindowLongPtrW(self.id, w.GWL_EXSTYLE, new)
            w.SetWindowPos(self.id, None, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOZORDER | w.SWP_NOACTIVATE | w.SWP_FRAMECHANGED)

    def look(self, attribute: int, value: int) -> None:
        """An attribute of the window manager. Older versions of Windows do not know all of them, and that is no harm."""
        v = C.c_uint32(value)
        w.DwmSetWindowAttribute(self.id, attribute, C.byref(v), C.sizeof(v))


def region(rects: list[Rect]) -> int:
    """These rectangles, from top to bottom, as a region of Windows."""
    rects = sorted(rects, key=lambda r: (r.y, r.x))
    data = bytes(w.RGNDATAHEADER(C.sizeof(w.RGNDATAHEADER), w.RDH_RECTANGLES, len(rects), len(rects) * C.sizeof(RECT),
                                 RECT(min(r.x for r in rects), min(r.y for r in rects), max(r.x + r.w for r in rects), max(r.y + r.h for r in rects))))
    data += b"".join(bytes(RECT(r.x, r.y, r.x + r.w, r.y + r.h)) for r in rects)
    return w.ExtCreateRegion(None, len(data), data)


def cut(hwnd: int, shapes: list[list[Rect]]) -> None:
    """Leave only these shapes of the window: outside of them it does not exist, neither for the eye nor for a mouse, a finger or a remote desktop.
    No shapes: nothing is left. (Without any region the whole window would be there.)"""
    whole = w.CreateRectRgn(0, 0, 0, 0)
    for shape in filter(None, shapes):
        part = region(shape)
        w.CombineRgn(whole, whole, part, w.RGN_OR)
        w.DeleteObject(part)
    if not w.SetWindowRgn(hwnd, whole, True):               # from now on it belongs to Windows
        w.DeleteObject(whole)
