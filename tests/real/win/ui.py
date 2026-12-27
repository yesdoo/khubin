"""A stand-in for our own ui: the bar, cut out of its window, the sheet with the drawings, and the curtain. python -m tests.real.win.ui"""
from __future__ import annotations

import ctypes as C
import json
import sys
import threading

from khubin.driver.win.api import MSG, WNDCLASSEXW, WNDPROC, kernel32, user32
from khubin.driver.win.curtain import BAR, Curtain
from khubin.driver.win.process import begin

BAR_AT = (330, 0, 360, 120)         # x, y, w, h on the desktop
SEEN = (20, 6, 320, 64)             # what of it is cut out: green
RING = (560, 400, 120, 120)         # what is drawn: magenta
CLICK_THROUGH, LAYERED, TOPMOST, TOOL, NO_ACTIVATE = 0x20, 0x80000, 0x8, 0x80, 0x08000000
WM_ORDER = 0x8001


def main() -> None:
    begin()
    gdi, u = C.WinDLL("gdi32"), C.WinDLL("user32")
    for f, takes in ((gdi.CreateSolidBrush, [C.c_uint32]), (gdi.CreateRectRgn, [C.c_int] * 4)):
        f.argtypes, f.restype = takes, C.c_void_p
    u.SetWindowRgn.argtypes, u.SetLayeredWindowAttributes.argtypes = [C.c_void_p, C.c_void_p, C.c_int], [C.c_void_p, C.c_uint32, C.c_ubyte, C.c_uint32]
    u.ShowWindow.argtypes, u.SetWindowLongPtrW.argtypes = [C.c_void_p, C.c_int], [C.c_void_p, C.c_int, C.c_ssize_t]
    orders: list[dict] = []

    def say(**m) -> None:
        print(json.dumps(m), flush=True)

    def message(window: int, what: int, w: int, l: int) -> int:
        if what == 0x201:
            say(clicked="bar" if window == bar else "drawings")
        elif what == WM_ORDER and orders:
            obey(orders.pop(0))
        return user32.DefWindowProcW(window, what, w, l)

    def obey(m: dict) -> None:
        if "aside" in m:
            style = user32.GetWindowLongPtrW(bar, -20)
            u.SetWindowLongPtrW(bar, -20, style | CLICK_THROUGH | LAYERED if m["aside"] else style & ~CLICK_THROUGH)
        for name, window in (("bar", bar), ("drawings", sheet)):
            if name in m:
                u.ShowWindow(window, 4 if m[name] else 0)
        say(done=m)

    procedure, instance = WNDPROC(message), kernel32.GetModuleHandleW(None)

    def window(name: str, colour: int, styles: int, place: tuple, region: tuple) -> int:
        kind = WNDCLASSEXW(cbSize=C.sizeof(WNDCLASSEXW), lpfnWndProc=procedure, hInstance=instance, lpszClassName=name,
                           hbrBackground=gdi.CreateSolidBrush(colour))
        user32.RegisterClassExW(C.byref(kind))
        w = user32.CreateWindowExW(TOPMOST | TOOL | NO_ACTIVATE | styles, name, name, 0x80000000, *place, None, None, instance, None)
        u.SetWindowRgn(w, gdi.CreateRectRgn(region[0], region[1], region[0] + region[2], region[1] + region[3]), 1)
        return w

    bar = window("Test.Bar", 0x00FF00, LAYERED, BAR_AT, SEEN)
    sheet = window("Test.Sheet", 0xFF00FF, LAYERED | CLICK_THROUGH, (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1) - 1), RING)
    for w in (bar, sheet):
        u.SetLayeredWindowAttributes(w, 0, 255, 2)
    u.ShowWindow(bar, 4)
    curtain = Curtain(lambda kind: [bar] if kind == BAR else [sheet])
    curtain.start()
    say(bar=bar, sheet=sheet, curtain=curtain.handle)

    def hear() -> None:
        for line in sys.stdin:
            orders.append(json.loads(line))
            user32.PostMessageW(bar, WM_ORDER, 0, 0)
    threading.Thread(target=hear, daemon=True).start()
    msg = MSG()
    while user32.GetMessageW(C.byref(msg), None, 0, 0) > 0:
        user32.DispatchMessageW(C.byref(msg))


if __name__ == "__main__":
    main()
