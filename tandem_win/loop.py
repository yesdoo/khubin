"""The message loop, timers, and a window of our own to build on. What GLib and Gtk.Window do on Linux.

Everything that shows something lives on one thread, because WebView2 and Windows both insist on it. Other threads (the one that
hears the core) hand over what they have with Loop.call.
"""
from __future__ import annotations

import ctypes as C
import sys
import traceback
from collections import deque
from typing import Any, Callable, NamedTuple

from . import win32 as w
from .com import POINT, RECT

RUN = w.WM_APP + 1                          # something waits in Loop.call
CLASSES = {"TandemWindow": None, "TandemPanel": 0x1C1512}      # name: the colour behind the page (blue, green, red), None for nothing


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int


class Monitor(NamedTuple):
    whole: Rect                             # real pixels, as everything that Windows is told
    free: Rect                              # without the taskbar
    scale: float                            # real pixels per css px


_windows: dict[int, "Window"] = {}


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


_procedure_pointer = w.WNDPROC(_procedure)  # Windows keeps the address only, so we keep the object
_registered = False


def _register() -> None:
    global _registered
    if _registered:
        return
    for name, colour in CLASSES.items():
        c = w.WNDCLASSEXW(cbSize=C.sizeof(w.WNDCLASSEXW), lpfnWndProc=_procedure_pointer, hInstance=w.GetModuleHandleW(None),
                          hCursor=w.LoadCursorW(None, w.IDC_ARROW), lpszClassName=name)
        if colour is not None:
            c.hbrBackground = w.CreateSolidBrush(colour)
        if not w.RegisterClassExW(C.byref(c)):
            raise C.WinError(w.last_error())
    _registered = True


class Window:
    """A top-level window. on_message() returns None for everything that Windows shall deal with itself."""

    def __init__(self, title: str, style: int, ex: int, kind: str = "TandemWindow"):
        _register()
        self.hwnd: int = w.CreateWindowExW(ex, kind, title, style, 0, 0, 0, 0, None, None, w.GetModuleHandleW(None), None)
        if not self.hwnd:
            raise C.WinError(w.last_error())
        _windows[self.hwnd] = self

    def on_message(self, message: int, wide: int, long: int) -> int | None:
        return None

    @property
    def scale(self) -> float:
        return (w.GetDpiForWindow(self.hwnd) or 96) / 96

    @property
    def visible(self) -> bool:
        return bool(w.IsWindowVisible(self.hwnd))

    def rect(self) -> Rect:
        r = RECT()
        w.GetWindowRect(self.hwnd, C.byref(r))
        return Rect(r.left, r.top, r.right - r.left, r.bottom - r.top)

    def move(self, r: Rect, *, on_top: bool = False) -> None:
        """Move and resize without taking the keyboard. on_top: above all other windows that stay on top, too."""
        w.SetWindowPos(self.hwnd, w.HWND_TOPMOST if on_top else None, *r, w.SWP_NOACTIVATE | w.SWP_NOOWNERZORDER | (0 if on_top else w.SWP_NOZORDER))

    def raise_(self) -> None:
        w.SetWindowPos(self.hwnd, w.HWND_TOPMOST, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOACTIVATE | w.SWP_NOOWNERZORDER)

    def style(self, on: int = 0, off: int = 0) -> None:
        """Change the extended style while the window lives."""
        now = w.GetWindowLongPtrW(self.hwnd, w.GWL_EXSTYLE)
        new = (now | on) & ~off
        if new != now:
            w.SetWindowLongPtrW(self.hwnd, w.GWL_EXSTYLE, new)
            w.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, w.SWP_NOMOVE | w.SWP_NOSIZE | w.SWP_NOZORDER | w.SWP_NOACTIVATE | w.SWP_FRAMECHANGED)

    def look(self, attribute: int, value: int) -> None:
        """An attribute of the window manager. Older versions of Windows do not know all of them, and that is no harm."""
        v = C.c_uint32(value)
        w.DwmSetWindowAttribute(self.hwnd, attribute, C.byref(v), C.sizeof(v))


class Loop(Window):
    """A hidden window that hears what is said to no window in particular, and runs what others want to have run here.

    It is an ordinary top-level window that is never shown, no "message-only" one: those do not hear when the taskbar has been
    started again, when a monitor came or went, or when a setting changed."""

    def __init__(self) -> None:
        super().__init__("Tandem", w.WS_POPUP, w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE)
        self._jobs: deque[tuple[Callable[..., Any], tuple[Any, ...]]] = deque()
        self._timers: dict[int, Callable[[], Any]] = {}
        self._next = 1
        self.listeners: list[Callable[[int, int, int], Any]] = []       # they hear every message of this window

    # ---- from any thread

    def call(self, act: Callable[..., Any], *args: Any) -> None:
        self._jobs.append((act, args))
        w.PostMessageW(self.hwnd, RUN, 0, 0)

    def quit(self) -> None:
        self.call(w.PostQuitMessage, 0)

    # ---- on our own thread

    def after(self, ms: int, act: Callable[[], Any]) -> int:
        """Run act after so many ms (Windows counts in steps of about 16), and again and again as long as it returns something
        true. Returns a number for cancel()."""
        timer, self._next = self._next, self._next + 1
        self._timers[timer] = act
        w.SetTimer(self.hwnd, timer, max(1, ms), None)
        return timer

    def cancel(self, timer: int) -> None:
        if self._timers.pop(timer, None):
            w.KillTimer(self.hwnd, timer)

    def run(self) -> None:
        m = w.MSG()
        while w.GetMessageW(C.byref(m), None, 0, 0) > 0:
            w.TranslateMessage(C.byref(m))
            w.DispatchMessageW(C.byref(m))

    def on_message(self, message: int, wide: int, long: int) -> int | None:
        if message == RUN:
            if self._jobs:
                act, args = self._jobs.popleft()
                act(*args)
            return 0
        if message == w.WM_TIMER:
            act = self._timers.get(wide)
            if act is None:                 # it was cancelled while its message was already on the way
                return 0
            try:
                again = act()
            except Exception:
                traceback.print_exc()
                again = False
            if not again:
                self.cancel(wide)
            return 0
        for hear in self.listeners:
            hear(message, wide, long)
        return None


# ---------------------------------------------------------------- facts about the screen


def prepare() -> None:
    """Before the first window: real pixels on every monitor, and COM for this thread."""
    real = w.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    w.SetProcessDpiAwarenessContext(real)                               # refused when the manifest of Tandem.exe has settled it already
    if not w.AreDpiAwarenessContextsEqual(w.GetThreadDpiAwarenessContext(), real):
        log("this process does not count in real pixels: all places on the screen will be wrong")
    w.SetCurrentProcessExplicitAppUserModelID("TandemDesktop.Tandem")   # as Tandem.exe and the installer have it
    hr = w.CoInitializeEx(None, w.COINIT_APARTMENTTHREADED)
    if hr < 0:
        raise OSError(f"CoInitializeEx failed with 0x{hr & 0xFFFFFFFF:08X}")


def monitor(at: tuple[int, int] | None = None) -> Monitor:
    """The first monitor, or the one at this place."""
    handle = w.MonitorFromPoint(POINT(*(at or (0, 0))), w.MONITOR_DEFAULTTONEAREST if at else w.MONITOR_DEFAULTTOPRIMARY)
    info = w.MONITORINFO(cbSize=C.sizeof(w.MONITORINFO))
    w.GetMonitorInfoW(handle, C.byref(info))
    x, y = C.c_uint32(96), C.c_uint32(96)
    w.GetDpiForMonitor(handle, w.MDT_EFFECTIVE_DPI, C.byref(x), C.byref(y))
    return Monitor(*(Rect(r.left, r.top, r.right - r.left, r.bottom - r.top) for r in (info.rcMonitor, info.rcWork)), x.value / 96)


def animations_on() -> bool:
    """Settings > Accessibility > Visual effects > Animation effects. The pages follow the same setting by themselves."""
    on = C.c_int32(1)
    w.SystemParametersInfoW(w.SPI_GETCLIENTAREAANIMATION, 0, C.byref(on), 0)
    return bool(on.value)


def mouse() -> tuple[int, int, bool]:
    """Where it is, in real pixels, and whether its main button is down."""
    p = POINT()
    w.GetCursorPos(C.byref(p))
    button = w.VK_RBUTTON if w.GetSystemMetrics(w.SM_SWAPBUTTON) else w.VK_LBUTTON
    return p.x, p.y, bool(w.GetAsyncKeyState(button) & 0x8000)


def copy(text: str) -> bool:
    data = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
    memory = w.GlobalAlloc(w.GMEM_MOVEABLE, len(data))
    C.memmove(w.GlobalLock(memory), data, len(data))
    w.GlobalUnlock(memory)
    if w.OpenClipboard(None):               # somebody else may have it open at this moment
        try:
            w.EmptyClipboard()
            if w.SetClipboardData(w.CF_UNICODETEXT, memory):
                return True                 # from now on the memory belongs to the clipboard
        finally:
            w.CloseClipboard()
    w.GlobalFree(memory)
    return False


def log(text: str) -> None:
    print(f"ui: {text}", file=sys.stderr, flush=True)
