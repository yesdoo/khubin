"""The message loop, timers, and what is asked of Windows around our windows: the free part of the screen, the mouse, the clipboard, the icon."""
from __future__ import annotations

import ctypes as C
import math
import threading
import time
import traceback
from collections import deque
from pathlib import Path
from typing import Any, Callable, NamedTuple

from ...host import cache_dir
from ...host.win import APP
from ..system import Area, Pointer, Rect, log
from . import com
from . import win32 as w
from .com import RECT
from .front import Front
from .tray import Tray
from .view import View
from .webview2 import Runtime
from .window import Window, register

ICON = Path(__file__).resolve().parents[1] / "icons/khubin.ico"
RUN = w.WM_APP + 1                          # something waits in `soon`
TICK = 15                                   # ms: Windows counts in steps of 15.6, and with 16 it would ring only at every second one


class Monitor(NamedTuple):
    whole: Rect                             # px of the whole desktop, over all monitors
    free: Rect                              # without the taskbar
    scale: float


class Timer:
    def __init__(self, kit: Kit, number: int):
        self._kit, self._number = kit, number

    def cancel(self) -> None:
        self._kit.end(self._number)


class Kit(Window):
    """Itself a hidden window, that hears what is said to no window in particular. An ordinary one that is never shown, no "message-only" one: those do
    not hear when the taskbar has been started again, when a monitor came or went, or when a setting changed."""

    def __init__(self) -> None:
        w.SetProcessDpiAwarenessContext(w.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)       # refused when the manifest of the program has settled it
        if not w.AreDpiAwarenessContextsEqual(w.GetThreadDpiAwarenessContext(), w.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            log("this process does not count in px: all places on the screen will be wrong")
        w.SetCurrentProcessExplicitAppUserModelID(APP)
        if (hr := w.CoInitializeEx(None, w.COINIT_APARTMENTTHREADED)) < 0:
            raise RuntimeError(f"no COM: 0x{hr & 0xFFFFFFFF:08X}")
        com.free = w.CoTaskMemFree
        register()
        self._jobs: deque[Callable[[], None]] = deque()
        self._timers: dict[int, Callable[[], bool]] = {}
        self._number = 0
        self._changed: list[Callable[[], None]] = []
        self.listeners: list[Callable[[int, int, int], None]] = []         # they hear every message of this window
        self.others: list[int] = []
        self.bar = 0                                                        # the window of the bar
        self._at: tuple[int, int] | None = None                             # a place on the monitor in use
        self._monitor: Monitor | None = None
        super().__init__("Khubin", w.WS_POPUP, w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE)
        if not self.monitor():
            raise RuntimeError("there is no monitor")
        View.runtime = Runtime(cache_dir() / "WebView2", self.soon, self.after)
        self.front = Front()
        self._tray = Tray(self, self.picture(w.SM_CXSMICON))

    # ---------------------------------------------------------------- the main loop

    def run(self, begin: Callable[[], None]) -> int:
        begin()
        m = w.MSG()
        while w.GetMessageW(C.byref(m), None, 0, 0) > 0:
            w.TranslateMessage(C.byref(m))
            w.DispatchMessageW(C.byref(m))
        self._tray.remove()
        for view in list(View.all):
            view.close()                    # then the browser's processes end at once
        return 0

    def quit(self) -> None:
        self.soon(lambda: w.PostQuitMessage(0))

    def soon(self, f: Callable[[], None]) -> None:
        self._jobs.append(f)
        w.PostMessageW(self.id, RUN, 0, 0)

    def after(self, ms: int, f: Callable[[], None]) -> Timer:
        return self.every(ms, lambda: f() and False)

    def every(self, ms: int, f: Callable[[], bool]) -> Timer:
        self._number += 1
        self._timers[self._number] = f
        w.SetTimer(self.id, self._number, ms if ms > 20 else min(ms, TICK), None)
        return Timer(self, self._number)

    def end(self, number: int) -> None:
        if self._timers.pop(number, None):
            w.KillTimer(self.id, number)

    def on_message(self, message: int, wide: int, long: int) -> int | None:
        if message == RUN:
            for _ in range(len(self._jobs)):    # all of them: Windows throws messages away when 10,000 wait, and then each job would come one late
                if not self._jobs:          # one of them has opened a menu, whose own loop has done the others
                    break
                job = self._jobs.popleft()
                try:
                    job()
                except Exception:           # a mistake in one of them is no reason to forget the others
                    traceback.print_exc()
            return 0
        if message == w.WM_TIMER:
            f = self._timers.get(wide)
            if f is None:                   # it was cancelled while its message was already on the way
                return 0
            again = False
            try:
                again = bool(f())
            finally:
                if not again:
                    self.end(wide)
            return 0
        if message in (w.WM_DISPLAYCHANGE, w.WM_SETTINGCHANGE, w.WM_DPICHANGED):
            self.soon(self.changed)
        for hear in self.listeners:
            hear(message, wide, long)
        return None

    # ---------------------------------------------------------------- the screen

    def use(self, monitor: dict[str, Any]) -> None:
        self._at = round(monitor["x"] + monitor["w"] / 2), round(monitor["y"] + monitor["h"] / 2)

    def on_change(self, f: Callable[[], None]) -> None:
        self._changed.append(f)

    def changed(self) -> None:
        """Our other windows say it too: each of them learns by itself that it has come to a monitor of another scale."""
        for f in self._changed:
            f()

    def monitor(self) -> Monitor | None:
        """The one in use. The last answer while there is none for a moment."""
        handle = self._at and w.MonitorFromPoint(w.POINT(*self._at), w.MONITOR_DEFAULTTONULL) or w.MonitorFromPoint(w.POINT(0, 0), w.MONITOR_DEFAULTTOPRIMARY)
        info, x, y = w.MONITORINFO(cbSize=C.sizeof(w.MONITORINFO)), C.c_uint32(), C.c_uint32()
        if w.GetMonitorInfoW(handle, C.byref(info)) and not w.GetDpiForMonitor(handle, w.MDT_EFFECTIVE_DPI, C.byref(x), C.byref(y)):
            whole, free = (Rect(r.left, r.top, r.right - r.left, r.bottom - r.top) for r in (info.rcMonitor, info.rcWork))
            self._monitor = Monitor(whole, free, x.value / 96)
        return self._monitor

    def area(self) -> Area:
        """In whole css px, as a page counts: one that is only partly there at the right or at the bottom is one."""
        m = self.monitor()
        whole = Rect(0, 0, math.ceil(m.whole.w / m.scale), math.ceil(m.whole.h / m.scale))
        x, y = (math.ceil(v / m.scale) for v in (m.free.x - m.whole.x, m.free.y - m.whole.y))
        right, bottom = int((m.free.x + m.free.w - m.whole.x) / m.scale), int((m.free.y + m.free.h - m.whole.y) / m.scale)
        return Area(whole, Rect(x, y, min(right, whole.w) - x, min(bottom, whole.h) - y))

    def scale(self) -> float:
        return self.monitor().scale

    def pointer(self) -> Pointer:
        p, m = w.POINT(), self.monitor()
        w.GetCursorPos(C.byref(p))
        button = w.VK_RBUTTON if w.GetSystemMetrics(w.SM_SWAPBUTTON) else w.VK_LBUTTON
        return Pointer((p.x - m.whole.x) / m.scale, (p.y - m.whole.y) / m.scale, bool(w.GetAsyncKeyState(button) & 0x8000))

    def animates(self) -> bool:
        """Settings > Accessibility > Visual effects > Animation effects. The pages follow the same setting by themselves."""
        on = C.c_int32(1)
        w.SystemParametersInfoW(w.SPI_GETCLIENTAREAANIMATION, 0, C.byref(on), 0)
        return bool(on.value)

    # ---------------------------------------------------------------- everything else

    def copy(self, text: str) -> None:
        data = text.encode("utf-16-le", "surrogatepass") + b"\0\0"
        memory = w.GlobalAlloc(w.GMEM_MOVEABLE, len(data))
        C.memmove(w.GlobalLock(memory), data, len(data))
        w.GlobalUnlock(memory)
        for _ in range(10):                 # somebody else may have it open for a moment: the clipboard history, a remote desktop
            if w.OpenClipboard(self.id):
                try:
                    w.EmptyClipboard()
                    if w.SetClipboardData(w.CF_UNICODETEXT, memory):
                        return              # from now on the memory belongs to the clipboard
                finally:
                    w.CloseClipboard()
                break
            time.sleep(0.01)
        w.GlobalFree(memory)
        log("the clipboard did not take the text")

    def programs(self, tell: Callable[[list[dict[str, str]]], None]) -> None:
        """What the driver knows. It calls a window by the English name of its program, so that is the id. Reading them takes up to a second."""
        def read() -> None:
            found: dict[str, dict[str, str]] = {}
            try:
                from ...driver.system import here
                found = {p.name.lower(): {"name": p.name, "id": p.english} for p in here.programs().values() if not p.hidden and len(p.english) <= 100}
            except Exception:
                log(f"no list of programs: {traceback.format_exc()}")
            self.soon(lambda: tell([found[name] for name in sorted(found)]))
        threading.Thread(target=read, name="programs", daemon=True).start()

    def leave_overview(self) -> None:
        pass                                # the bar lies above the overview of Windows

    def icon(self, words: dict[str, str], act: Callable[[str], None]) -> None:
        self._tray.words, self._tray.act = words, act
        self._tray.show()

    def hotkey(self, text: str, pressed: Callable[[], None]) -> str:
        return ""                           # the driver hears it

    def curtain(self, bar: int, drawings: int) -> None:
        """Some Windows cannot leave our windows out of the driver's pictures. There the driver asks us to do it, through a window of its own in here."""
        try:
            from ...driver.win.curtain import BAR, Curtain
        except ImportError as e:
            return log(f"our windows stay in the pictures of the driver: {e}")
        Curtain(lambda kind: [bar] if kind == BAR else [drawings]).start()

    def picture(self, metric: int) -> int:
        """Our icon in the size of this place, 0 when there is none."""
        size = w.GetSystemMetricsForDpi(metric, round(96 * self.scale()))
        found = w.LoadImageW(None, str(ICON), w.IMAGE_ICON, size, size, w.LR_LOADFROMFILE) or 0
        if not found:
            log(f"no icon at {ICON}")
        return found
