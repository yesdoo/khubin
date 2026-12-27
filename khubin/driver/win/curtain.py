"""For a Windows that has no list of windows to leave out (10, 11 without the updates of 2026, servers): our windows are taken out of ALL
pictures for the moment in which we take ours.

Only the process that has made a window may do that. So our ui starts a `Curtain`, and the driver draws it with a message (`Cord`). On the
monitor nothing is to be seen of it. Whoever looks through AnyDesk or a shared screen sees our bar blink at each picture for the AI; if it
stayed drawn they would never see the bar at all.

    curtain = Curtain(lambda kind: [bar] if kind == BAR else [glass])       # in the ui, once both windows are there
    curtain.start()

The driver finds it by itself, by the name of its class and the process of the bar.
"""
from __future__ import annotations

import ctypes as C
import sys
import threading
from typing import Callable, Iterable

from .api import DWORD, HWND_MESSAGE, MSG, ULONG_PTR, WM_APP, WM_TIMER, WNDCLASSEXW, WNDPROC, error, kernel32, user32

WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0, 0x11      # 0x11 needs Windows 10 2004 (19041); before that it means "black"
CLASS = "Khubin.Curtain"
WM_DRAW, WM_LEAVE = WM_APP + 1, WM_APP + 2
BAR, DRAWINGS = 1, 2
ALIVE = 0x100
AT_MOST = 600                                   # ms. Whatever happens to the driver, our bar is not to stay invisible to anybody
ABORT_IF_HUNG_AND_BLOCK = 0x3


class Curtain(threading.Thread):
    """In the ui. windows: tells which window handles there are of a kind, BAR or DRAWINGS."""

    def __init__(self, windows: Callable[[int], Iterable[int]]):
        super().__init__(name="curtain", daemon=True)
        self._windows, self._ready, self.handle, self._out = windows, threading.Event(), 0, 0

    def start(self) -> None:
        super().start()
        self._ready.wait(5)

    def run(self) -> None:
        self._procedure = WNDPROC(self._message)                        # has to live as long as the window
        module = kernel32.GetModuleHandleW(None)
        user32.RegisterClassExW(C.byref(WNDCLASSEXW(cbSize=C.sizeof(WNDCLASSEXW), lpfnWndProc=self._procedure, hInstance=module, lpszClassName=CLASS)))
        self.handle = user32.CreateWindowExW(0, CLASS, None, 0, 0, 0, 0, 0, HWND_MESSAGE, None, module, None) or 0
        self._ready.set()
        message = MSG()
        while self.handle and user32.GetMessageW(C.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(C.byref(message))

    def end(self) -> None:
        if self.handle:
            user32.PostMessageW(self.handle, WM_LEAVE, 0, 0)

    def _message(self, window: int, message: int, w: int, l: int) -> int:
        if message == WM_DRAW:
            failed = sum(k for k in (BAR, DRAWINGS) if w & k and not self._switch(k, bool(l)))
            self._out = self._out | w if l else self._out & ~w | failed
            user32.SetTimer(window, 1, AT_MOST, None) if self._out else user32.KillTimer(window, 1)
            return ALIVE | failed
        if message == WM_TIMER:
            # The driver has not drawn it back; or a window was hidden just then, and has to be asked again when it is seen.
            self._out = sum(k for k in (BAR, DRAWINGS) if self._out & k and not self._switch(k, False))
            if not self._out:
                user32.KillTimer(window, 1)
            return 0
        if message == WM_LEAVE:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(window, message, w, l)

    def _switch(self, kind: int, out: bool) -> bool:
        good, want = True, WDA_EXCLUDEFROMCAPTURE if out else WDA_NONE
        for window in self._windows(kind):
            now = DWORD()
            if not user32.GetWindowDisplayAffinity(window, C.byref(now)) or now.value == want:
                continue                        # it is no window any more, or needs nothing
            if not user32.IsWindowVisible(window):
                # Windows paints a hidden window as a blank rectangle when it is asked for this, even when it is asked to be ordinary.
                good = good and out
                continue
            if not user32.SetWindowDisplayAffinity(window, want):
                good = False
                print(f"curtain: window {window:#x} stays in the pictures: error {error()}", file=sys.stderr)
        return good


class Cord:
    """In the driver: draws the curtain in the ui."""

    def __init__(self, handle: int):
        self.handle = handle

    def pull(self, kinds: int, out: bool) -> bool:
        """False when it did not work for one of them, or nobody has answered."""
        answer = ULONG_PTR()
        return bool(user32.SendMessageTimeoutW(self.handle, WM_DRAW, kinds, int(out), ABORT_IF_HUNG_AND_BLOCK, 200, C.byref(answer))) and answer.value == ALIVE


def cord_of(bar: int) -> Cord | None:
    """That of the process to which our bar belongs. Another window of this name may belong to anybody."""
    ours, its, h = DWORD(), DWORD(), 0
    user32.GetWindowThreadProcessId(bar, C.byref(ours))
    while h := user32.FindWindowExW(HWND_MESSAGE, h or None, CLASS, None) or 0:
        user32.GetWindowThreadProcessId(h, C.byref(its))
        if its.value == ours.value:
            return Cord(h)
    return None
