"""Windows to take pictures of, in a process of their own, as our ui is one: a red one, the program, and on it, side by side, green ones made
in the ways in which a bar could be made. Commands come as lines of JSON on stdin, the answers go to stdout."""
from __future__ import annotations

import ctypes as C
import json
import sys
import threading
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]

from more_win32 import Blend, PaintStruct  # noqa: E402
from wincap.com import P, U32  # noqa: E402
from wincap.curtain import BAR, Curtain  # noqa: E402
from wincap.monitors import prepare  # noqa: E402
from wincap.win32 import POINT, RECT, WNDPROC, BitmapInfo, Msg, W, WindowClass, last_error  # noqa: E402

RED, GREEN, WHITE = 0x3030C8, 0x30C830, 0xFFFFFF                    # 0x00BBGGRR
POPUP, TOPMOST, TOOL, NOACTIVATE, LAYERED, NOREDIRECTION, TRANSPARENT = 0x80000000, 0x8, 0x80, 0x08000000, 0x80000, 0x200000, 0x20
GWL_EXSTYLE, LWA_ALPHA, ULW_ALPHA, SW_HIDE, SW_SHOWNOACTIVATE = -20, 2, 2, 0, 4
WM_PAINT, WM_TIMER, WM_CLOSE = 0x000F, 0x0113, 0x0010
LEFT, TOP, WIDTH, HEIGHT, BAR_W, BAR_H, STEP = 80, 80, 640, 300, 80, 40, 140
PATCH = (10, 200, 90, 280)                                          # the place in the red window that can blink
KINDS = ["plain", "layered", "per_pixel_alpha", "layered_later"]


def place(how: str) -> tuple[int, int, int, int]:
    """Where a green window stands: left, top, width, height."""
    return LEFT + 40 + KINDS.index(how) * STEP, TOP + 40, BAR_W, BAR_H


class Stage:
    def __init__(self) -> None:
        self.colours: dict[int, int] = {}
        self.brushes = {c: W.CreateSolidBrush(c) for c in (RED, GREEN, WHITE)}
        self.blink, self.tick = "", False
        self.said: dict[str, list[int]] = {}                        # what Windows said while the windows were made
        self._procedure = WNDPROC(self._message)
        kind = WindowClass(cbSize=C.sizeof(WindowClass), lpfnWndProc=self._procedure, hInstance=W.GetModuleHandleW(None), lpszClassName="WincapStage")
        W.RegisterClassExW(C.byref(kind))
        usual = TOPMOST | TOOL | NOACTIVATE
        self.program = self._window("program", usual, (LEFT, TOP, WIDTH, HEIGHT), RED)
        self.bars = {how: self._window(how, usual | (LAYERED if how in ("layered", "per_pixel_alpha") else 0), place(how), GREEN) for how in KINDS}
        W.SetLayeredWindowAttributes(self.bars["layered"], 0, 255, LWA_ALPHA)
        self._per_pixel(self.bars["per_pixel_alpha"])
        # The order that works on Windows Server 2022: first leave the window out, then make it a layered one through which one can click.
        later = self.bars["layered_later"]
        W.SetWindowDisplayAffinity(later, 0x11)
        W.SetWindowLongPtrW(later, GWL_EXSTYLE, W.GetWindowLongPtrW(later, GWL_EXSTYLE) | LAYERED | TRANSPARENT)
        W.SetLayeredWindowAttributes(later, 0, 255, LWA_ALPHA)
        for window in (self.program, *self.bars.values()):
            W.ShowWindow(window, SW_SHOWNOACTIVATE)
        W.SetWindowDisplayAffinity(later, 0)
        # Only to hear what the call says about them: nothing of these can be seen.
        self.unseen = {"layered_without_attributes": self._window("x", usual | LAYERED, (LEFT, TOP + 200, 9, 9), GREEN),
                       "no_redirection": self._window("y", usual | NOREDIRECTION, (LEFT + 20, TOP + 200, 9, 9), GREEN)}
        for window in self.unseen.values():
            W.ShowWindow(window, SW_SHOWNOACTIVATE)
        self.curtain = Curtain(lambda kind: [self.bars["plain" if kind == BAR else "layered_later"]])
        self.curtain.start()
        W.SetTimer(self.program, 1, 16, None)

    def _window(self, title: str, ex: int, where: tuple[int, int, int, int], colour: int) -> int:
        handle = W.CreateWindowExW(ex, "WincapStage", title, POPUP, *where, None, None, W.GetModuleHandleW(None), None)
        if not handle:
            raise OSError(f"no window {title}: error {last_error()}")
        self.colours[handle] = colour
        return handle

    def _per_pixel(self, window: int) -> None:
        screen, bits = W.GetDC(None), P()
        memory, info = W.CreateCompatibleDC(screen), BitmapInfo(biSize=40, biWidth=BAR_W, biHeight=-BAR_H, biPlanes=1, biBitCount=32)
        bitmap = W.CreateDIBSection(memory, C.byref(info), 0, C.byref(bits), None, 0)
        (U32 * (BAR_W * BAR_H)).from_address(bits.value or 0)[:] = [0xFF30C830] * (BAR_W * BAR_H)
        before, size, zero, blend = W.SelectObject(memory, bitmap), POINT(BAR_W, BAR_H), POINT(0, 0), Blend(0, 0, 255, 1)
        done = W.UpdateLayeredWindow(window, None, None, C.byref(size), memory, C.byref(zero), 0, C.byref(blend), ULW_ALPHA)
        self.said["UpdateLayeredWindow"] = [done, last_error()]
        W.SelectObject(memory, before)
        W.DeleteObject(bitmap)
        W.DeleteDC(memory)
        W.ReleaseDC(None, screen)

    def _message(self, window: int, message: int, w: int, l: int) -> int:
        if message == WM_PAINT and window in self.colours:
            paint, all_of_it, patch = PaintStruct(), RECT(0, 0, WIDTH, HEIGHT), RECT(*PATCH)
            dc = W.BeginPaint(window, C.byref(paint))
            blinks = self.blink == "bar" and window == self.bars["plain"]
            W.FillRect(dc, C.byref(all_of_it), self.brushes[WHITE if blinks and self.tick else self.colours[window]])
            if self.blink == "program" and window == self.program:
                W.FillRect(dc, C.byref(patch), self.brushes[WHITE if self.tick else GREEN])
            W.EndPaint(window, C.byref(paint))
            return 0
        if message == WM_TIMER and self.blink:
            self.tick, patch = not self.tick, RECT(*PATCH)
            W.InvalidateRect(self.program, C.byref(patch), 0) if self.blink == "program" else W.InvalidateRect(self.bars["plain"], None, 0)
            return 0
        if message == WM_CLOSE:
            W.PostQuitMessage(0)
            return 0
        return W.DefWindowProcW(window, message, w, l)

    def command(self, c: dict) -> object:
        """Comes on a thread that has made none of the windows, as the curtain does. That has to work too."""
        if "hello" in c:
            return {"program": self.program, "bars": self.bars, "unseen": self.unseen, "curtain": self.curtain.handle, "said": self.said}
        if "blink" in c:
            self.blink = c["blink"]
            for window in (self.program, self.bars["plain"]):
                W.InvalidateRect(window, None, 0)
            return True
        window, now = {**self.bars, **self.unseen}[c["window"]], U32()
        if "show" in c:
            return W.ShowWindow(window, SW_SHOWNOACTIVATE if c["show"] else SW_HIDE)
        done, error = W.SetWindowDisplayAffinity(window, c["affinity"]), last_error()
        W.GetWindowDisplayAffinity(window, C.byref(now))
        return {"done": bool(done), "error": 0 if done else error, "now": now.value}


def main() -> None:
    prepare()
    stage = Stage()

    def read() -> None:
        for line in sys.stdin:
            print(json.dumps(stage.command(json.loads(line))), flush=True)
        W.PostMessageW(stage.program, WM_CLOSE, 0, 0)

    threading.Thread(target=read, daemon=True).start()
    message = Msg()
    while W.GetMessageW(C.byref(message), None, 0, 0) > 0:
        W.DispatchMessageW(C.byref(message))


if __name__ == "__main__":
    main()
