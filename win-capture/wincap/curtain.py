"""For a Windows that has no list of windows to leave out (10, and 11 without the updates of 2026): our windows are taken out of ALL
pictures for the moment in which we take ours.

Only the process that made a window may do that. So the ui has a `Curtain` on a thread of its own, and the driver draws it with a message.
On the monitor nothing is to be seen of it. Whoever looks through AnyDesk or a shared screen sees our bar blink at each picture for the AI;
if it stayed drawn they would never see the bar at all.
"""
from __future__ import annotations

import ctypes as C
import threading
from contextlib import contextmanager
from typing import Callable, Iterable, Iterator

from .com import U32, P
from .win32 import WNDPROC, Msg, W, WindowClass, last_error

WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0, 0x11      # 0x11 needs Windows 10 2004 (19041); before that it means "black"
WM_DRAW, WM_QUIT_US, WM_TIMER = 0x8001, 0x8002, 0x0113
BAR, DRAWINGS = 1, 2
ALIVE = 0x100
AT_MOST_MS = 600                                # whatever happens to the driver, our bar is not to stay invisible to anybody
HWND_MESSAGE = -3
ABORT_IF_HUNG_AND_BLOCK = 0x0003


class Curtain(threading.Thread):
    """In the ui. windows: tells which window handles there are of a kind, BAR or DRAWINGS."""

    def __init__(self, windows: Callable[[int], Iterable[int]]):
        super().__init__(name="curtain", daemon=True)
        self._windows, self._ready, self.handle, self.trouble = windows, threading.Event(), 0, ""

    def start(self) -> None:
        super().start()
        self._ready.wait(5)                     # `handle` goes to the driver, together with the handles of the bar and the drawings

    def run(self) -> None:
        self._procedure = WNDPROC(self._message)                        # has to live as long as the window
        module = W.GetModuleHandleW(None)
        kind = WindowClass(cbSize=C.sizeof(WindowClass), lpfnWndProc=self._procedure, hInstance=module, lpszClassName="Tandem.Curtain")
        W.RegisterClassExW(C.byref(kind))
        self.handle = W.CreateWindowExW(0, "Tandem.Curtain", None, 0, 0, 0, 0, 0, HWND_MESSAGE, None, module, None) or 0
        self._ready.set()
        message = Msg()
        while self.handle and W.GetMessageW(C.byref(message), None, 0, 0) > 0:
            W.DispatchMessageW(C.byref(message))

    def end(self) -> None:
        if self.handle:
            W.PostMessageW(self.handle, WM_QUIT_US, 0, 0)

    def _message(self, window: int, message: int, w: int, l: int) -> int:
        if message == WM_DRAW:
            failed = sum(k for k in (BAR, DRAWINGS) if w & k and not self._switch(k, bool(l)))
            W.SetTimer(window, 1, AT_MOST_MS, None) if l or failed else W.KillTimer(window, 1)
            return ALIVE | failed
        if message == WM_TIMER:
            # The driver has not drawn it back; or a window was hidden just then, and has to be asked again when it is seen.
            if all([self._switch(kind, False) for kind in (BAR, DRAWINGS)]):
                W.KillTimer(window, 1)
            return 0
        if message == WM_QUIT_US:
            W.PostQuitMessage(0)
            return 0
        return W.DefWindowProcW(window, message, w, l)

    def _switch(self, kind: int, out: bool) -> bool:
        good, want = True, WDA_EXCLUDEFROMCAPTURE if out else WDA_NONE
        for window in self._windows(kind):
            now = U32()
            if not W.GetWindowDisplayAffinity(window, C.byref(now)) or now.value == want:
                continue                        # it is no window any more, or needs nothing
            if not W.IsWindowVisible(window):
                # Windows paints a hidden window as a blank rectangle when it is asked for this, even when it is asked to be ordinary.
                good = good and out
                continue
            if not W.SetWindowDisplayAffinity(window, want):
                good, self.trouble = False, f"window {window:#x}: error {last_error()}"
        return good


class Cord:
    """In the driver: draws the curtain in the ui."""

    def __init__(self, handle: int):
        self.handle = handle

    def pull(self, kinds: int, out: bool) -> int | None:
        """The kinds of windows with which it did not work, None when nobody has answered."""
        answer = C.c_size_t()
        if not W.SendMessageTimeoutW(self.handle, WM_DRAW, kinds, int(out), ABORT_IF_HUNG_AND_BLOCK, 200, C.byref(answer)) or not answer.value & ALIVE:
            return None
        return answer.value & ~ALIVE

    @contextmanager
    def drawn(self) -> Iterator[Callable[[int], bool]]:
        """The function that is given draws it before one kind of windows more. All are seen again afterwards."""
        drawn = 0

        def draw(kinds: int) -> bool:
            nonlocal drawn
            drawn |= kinds
            return self.pull(kinds, True) == 0
        try:
            yield draw
        finally:
            if drawn:
                self.pull(drawn, False)
