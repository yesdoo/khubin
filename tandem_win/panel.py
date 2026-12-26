"""The settings: an ordinary window that can be moved, resized and closed.

Its page is loaded when the window opens and thrown away when it closes, because it is rarely needed and a page takes tens of
megabytes. The window itself exists from the start, so that its id never changes: the driver has to know which windows are ours.
"""
from __future__ import annotations

import ctypes as C
from typing import Callable

from . import front
from . import win32 as w
from .com import RECT
from .loop import Loop, Rect, Window, monitor
from .shortcut import Recorder
from .webview2 import INK, Page, Runtime

CAPTION, LETTERS = 0x1C1512, 0xF7F5F4       # our ink and our white, as Windows writes colours: blue, green, red
LAST_WORDS = 250                            # ms the page has to hand over what is typed but not saved yet


class Panel(Window):
    SIZE, SMALLEST = (900, 680), (520, 420)     # css px

    def __init__(self, loop: Loop, runtime: Runtime, receive: Callable[[str, dict], None], fill: Callable[[], None]):
        """receive: what the page says. fill: called when the page is there and has to be told everything."""
        super().__init__("Tandem", w.WS_OVERLAPPEDWINDOW | w.WS_CLIPCHILDREN, w.WS_EX_APPWINDOW, "TandemPanel")
        self._loop, self._runtime, self._receive, self._fill = loop, runtime, receive, fill
        self.page: Page | None = None
        self._leaving = 0                   # the timer that ends the page after the window was closed
        self._placed = False
        self.recorder = Recorder(self._recorded, loop.call)
        self.look(w.DWMWA_USE_IMMERSIVE_DARK_MODE, 1)       # the frame like the page. The colours need Windows 11
        self.look(w.DWMWA_CAPTION_COLOR, CAPTION)
        self.look(w.DWMWA_TEXT_COLOR, LETTERS)

    def send(self, event: str, /, **p: object) -> None:
        """Nothing to do when the window is closed: the page is told everything when it opens again."""
        if self.page:
            self.page.send(event, **p)

    def open(self, title: str) -> None:
        """The person asked for this window, but by a click into the bar, which never takes the keyboard."""
        w.SetWindowTextW(self.hwnd, title)
        if self._leaving:
            self._loop.cancel(self._leaving)
            self._leaving = 0
        if self.page is None:
            self.page = Page("settings", self._runtime, self.hwnd, self._receive, self._fill, self._loop.call, colour=INK)
            self._fill()
        if not self._placed:                # in the middle of the screen, once; after that it opens where it was left
            self._placed, m = True, monitor()
            wide, high = (min(round(v * m.scale), most) for v, most in zip(self.SIZE, (m.free.w, m.free.h)))
            self.move(Rect(m.free.x + (m.free.w - wide) // 2, m.free.y + (m.free.h - high) // 2, wide, high))
        w.ShowWindow(self.hwnd, w.SW_RESTORE if w.IsIconic(self.hwnd) else w.SW_SHOWNORMAL)
        self._fit()
        front.to_front(self.hwnd)

    def close(self) -> None:
        self.record(False)
        self.send("closing")
        w.ShowWindow(self.hwnd, w.SW_HIDE)
        if self.page and not self._leaving:
            self._leaving = self._loop.after(LAST_WORDS, self._forget)

    def _forget(self) -> bool:
        self._leaving = 0
        if self.page:
            self.page.close()
            self.page = None
        return False

    def _fit(self) -> None:
        if self.page:
            r = RECT()
            w.GetClientRect(self.hwnd, C.byref(r))
            self.page.resize(r.right, r.bottom, self.scale)
            self.page.show(self.visible and not w.IsIconic(self.hwnd))

    # ---- recording a shortcut

    def record(self, on: bool) -> None:
        if not on:
            self.recorder.stop()
        elif not self.recorder.start():
            self._recorded([], "", "hotkey_busy")
        self._tell_core()

    def _tell_core(self) -> None:
        """The driver hears the keys too: while we record they are no wish to open the bar."""
        self._receive("recording", {"on": self.recorder.on})

    def _recorded(self, held: list[str], done: str, problem: str) -> None:
        self.send("recorded", held=held, done=done, problem=problem, on=self.recorder.on)
        if not self.recorder.on:            # done; the keys may still be on their way to the core
            self._loop.after(400, self._tell_core)

    # ---- messages

    def on_message(self, message: int, wide: int, long: int) -> int | None:
        if message == w.WM_CLOSE:
            self.close()
            return 0
        if message == w.WM_SIZE:
            self._fit()
        elif message == w.WM_MOVE and self.page:
            self.page.moved()
        elif message == w.WM_DPICHANGED:    # Windows says where the window should be in the new scale
            r = RECT.from_address(long)
            self.move(Rect(r.left, r.top, r.right - r.left, r.bottom - r.top))
            return 0
        elif message == w.WM_GETMINMAXINFO:
            smallest = w.MINMAXINFO.from_address(long).ptMinTrackSize
            smallest.x, smallest.y = (round(v * self.scale) for v in self.SMALLEST)
            return 0
        elif message == w.WM_SETFOCUS and self.page:
            self._loop.call(self.page.focus)
        elif message == w.WM_ACTIVATE and w.low(wide) == w.WA_INACTIVE and self.recorder.on:
            self.recorder.stop()            # they have gone to another window, and what they write there must not vanish
            self._recorded([], "", "")
        return None
