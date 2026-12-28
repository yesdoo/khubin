"""A real Windows desktop that nobody uses, for win_ui.py and win_whole.py: a program of somebody else in front, hands, and eyes.

The program is a process of its own, and it has not started Khubin: Windows lets a program that was started by the one in front take the keyboard
without any trick, and then the real thing would not be tried.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PIL import ImageGrab

from khubin.host import win_processes
from khubin.host.win_api import Api
from khubin.ui.system import Rect
from khubin.ui.win import front, pixels
from khubin.ui.win import win32 as w
from khubin.ui.win.com import RECT

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    sys.exit("this presses keys and moves the mouse: only with KHUBIN_REAL_DESKTOP=yes, on a computer that nobody uses")

more = Api("""
user32    GetWindowRgnBox i hp
user32    GetTopWindow h h
user32    ShowWindow b hi
user32    IsZoomed b h
user32    FindWindowW h ss
""")
OUT = Path(os.environ.get("KHUBIN_PICTURES") or "pictures").resolve()
UNICODE, UP, KEYBOARD, WM_CHAR = 4, 2, 1, 0x102
MOVE, LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, ABSOLUTE = 0x1, 0x2, 0x4, 0x8, 0x10, 0x8000
INK, ORANGE, PALE, BLUE = (0x12, 0x15, 0x1C), (0xFF, 0x7A, 0x1A), (246, 246, 248), (40, 90, 160)
VK = {"enter": 0x0D, "escape": 0x1B, "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "tab": 0x09, "left": 0x25, "right": 0x27, "down": 0x28, "f4": 0x73, "space": 0x20}

failed: list[str] = []


def check(what: str, good: Any, detail: Any = "") -> bool:
    print(f"{'PASS' if good else 'FAIL'}  {what}{'' if detail == '' else f'   [{detail}]'}", flush=True)
    if not good:
        failed.append(what)
    return bool(good)


def note(what: str, detail: Any = "") -> None:
    print(f"NOTE  {what}   [{detail}]", flush=True)


def until(seconds: float, what: Callable[[], Any]) -> Any:
    end = time.monotonic() + seconds
    while not (answer := what()) and time.monotonic() < end:
        time.sleep(0.01)
    return answer


# ---------------------------------------------------------------- the program of somebody else


def be_the_program(x: int, y: int, wide: int, high: int) -> None:
    """Pale on the left, blue stripes on the right. It says what it is given."""
    w.SetProcessDpiAwarenessContext(w.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    brushes = [w.CreateSolidBrush(b << 16 | g << 8 | r) for r, g, b in (PALE, BLUE)]

    @w.WNDPROC
    def procedure(hwnd: int, message: int, wide_: int, long: int) -> int:
        if message == w.WM_ERASEBKGND:
            r = RECT()
            w.GetClientRect(hwnd, C.byref(r))
            w.FillRect(wide_, C.byref(r), brushes[0])
            for top in range(0, r.bottom, 40):
                w.FillRect(wide_, C.byref(RECT(r.right // 2, top, r.right, top + 20)), brushes[1])
            return 1
        if message == w.WM_LBUTTONDOWN:
            print(json.dumps({"click": [w.signed_low(long), w.signed_high(long)]}), flush=True)
        elif message == WM_CHAR:
            print(json.dumps({"text": chr(wide_)}), flush=True)
        return w.DefWindowProcW(hwnd, message, wide_, long)

    kind = w.WNDCLASSEXW(cbSize=C.sizeof(w.WNDCLASSEXW), lpfnWndProc=procedure, hInstance=w.GetModuleHandleW(None), hCursor=w.LoadCursorW(None, w.IDC_ARROW), lpszClassName="Paper")
    w.RegisterClassExW(C.byref(kind))
    hwnd = w.CreateWindowExW(w.WS_EX_APPWINDOW, "Paper", "The program", w.WS_POPUP, x, y, wide, high, None, None, w.GetModuleHandleW(None), None)
    w.ShowWindow(hwnd, w.SW_SHOW)
    print(json.dumps({"hwnd": hwnd}), flush=True)
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()       # the test has gone
    m = w.MSG()
    while w.GetMessageW(C.byref(m), None, 0, 0) > 0:
        w.TranslateMessage(C.byref(m))
        w.DispatchMessageW(C.byref(m))


class Program:
    def __init__(self) -> None:
        self.clicks: list[tuple[int, int]] = []
        self.text = ""
        free = RECT()
        w.SystemParametersInfoW(0x30, 0, C.byref(free), 0)          # SPI_GETWORKAREA
        area = (free.left, free.top, free.right - free.left, free.bottom - free.top)
        self._process = subprocess.Popen([sys.executable, "-m", "tests.real.win_desk", "--program", *map(str, area)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         creationflags=0x8000000)
        self.id: int = json.loads(self._process.stdout.readline())["hwnd"]
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        for line in self._process.stdout:
            m = json.loads(line)
            if "click" in m:
                self.clicks.append(tuple(m["click"]))
            else:
                self.text += m["text"]

    def in_front(self) -> bool:
        return front.in_front() == self.id

    def come(self) -> bool:
        """As the person does it: with a click, far away from everything of ours."""
        m = screen()
        click(m.x + 40, m.y + m.h // 2 + 100)
        return bool(until(2, self.in_front))


# ---------------------------------------------------------------- hands


def screen() -> Rect:
    return Rect(0, 0, w.GetSystemMetrics(0), w.GetSystemMetrics(1))


def scale() -> float:
    x, y = C.c_uint32(), C.c_uint32()
    w.GetDpiForMonitor(w.MonitorFromPoint(w.POINT(0, 0), w.MONITOR_DEFAULTTOPRIMARY), w.MDT_EFFECTIVE_DPI, C.byref(x), C.byref(y))
    return x.value / 96


def _send(events: list[Any]) -> None:
    w.SendInput(len(events), (w.INPUT * len(events))(*events), C.sizeof(w.INPUT))


def mouse(x: int, y: int, *buttons: int) -> None:
    """Go there, and then the buttons, all in one go, as the AI's hand does it."""
    m = screen()
    events = [w.INPUT(type=w.INPUT_MOUSE) for _ in range(1 + len(buttons))]
    events[0].mi.dx, events[0].mi.dy = (x * 65536 + 32768) // m.w, (y * 65536 + 32768) // m.h
    for e, flags in zip(events, (MOVE | ABSOLUTE, *buttons)):
        e.mi.dwFlags = flags
    _send(events)


def click(x: float, y: float) -> None:
    mouse(round(x), round(y), LEFT_DOWN, LEFT_UP)


def write(text: str) -> None:
    for unit in memoryview(text.encode("utf-16-le")).cast("H"):
        events = [w.INPUT(type=KEYBOARD) for _ in range(2)]
        for e, up in zip(events, (0, UP)):
            e.ki.wScan, e.ki.dwFlags = unit, UNICODE | up
        _send(events)
        time.sleep(0.005)


def press(keys: str) -> None:
    """"win+shift+j" """
    codes = [VK.get(k) or ord(k.upper()) for k in keys.split("+")]
    for code, up in [*((c, 0) for c in codes), *((c, UP) for c in reversed(codes))]:
        e = w.INPUT(type=KEYBOARD)
        e.ki.wVk, e.ki.dwFlags = code, up | (1 if code in (0x5B, 0x25, 0x27, 0x28) else 0)
        _send([e])
        time.sleep(0.01)


# ---------------------------------------------------------------- eyes


def colour(x: float, y: float) -> pixels.Colour:
    return (pixels.look(Rect(round(x), round(y), 1, 1)) or [(-1, -1, -1)])[0]


def orange_in(r: Rect) -> int:
    """How many of 80 x 80 places in there have the colour of our drawings."""
    return sum(pixels.alike(c, ORANGE, 40) for c in pixels.look(r, 80, 80))


def picture(name: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    ImageGrab.grab(include_layered_windows=True).save(OUT / f"{name}.png")


def shape_of(hwnd: int) -> Rect:
    """Around everything that is left of a window that was cut into shape, on the screen."""
    box, whole = RECT(), RECT()
    more.GetWindowRgnBox(hwnd, C.byref(box))
    w.GetWindowRect(hwnd, C.byref(whole))
    return Rect(whole.left + box.left, whole.top + box.top, box.right - box.left, box.bottom - box.top)


def under(x: float, y: float) -> int:
    return w.GetAncestor(w.WindowFromPoint(w.POINT(round(x), round(y))), w.GA_ROOT) or 0


def shown(hwnd: int) -> bool:
    return bool(w.IsWindowVisible(hwnd))


# ---------------------------------------------------------------- processes


def born(pid: int) -> int:
    handle = win_processes.k.OpenProcess(win_processes.QUERY, False, pid)
    try:
        return win_processes._born(handle) if handle else 0
    finally:
        win_processes.k.CloseHandle(handle)


def below(pid: int) -> dict[int, str]:
    """All that this process has started, and what those have started. Windows gives the numbers of the dead to others, so whoever is older than its
    parent is no child of it."""
    everybody, out, new = win_processes._all(), {}, [pid]
    while new:
        parent = new.pop()
        for p, its_parent, name in everybody:
            if its_parent == parent and p not in out and p != pid and born(p) >= born(parent):
                out[p] = name
                new.append(p)
    return out


def alive(pids: Any) -> list[str]:
    there = {p: name for p, _parent, name in win_processes._all()}
    return [there[p] for p in pids if p in there]


def end(pid: int) -> None:
    handle = win_processes.k.OpenProcess(1, False, pid)
    win_processes.k.TerminateProcess(handle, 9)
    win_processes.k.CloseHandle(handle)


def make_ready() -> None:
    """Movement is off on such machines, and then nothing of what moves in our pages would be tried."""
    w.SetProcessDpiAwarenessContext(w.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    w.SystemParametersInfoW(0x1043, 0, 1, 2)                        # SPI_SETCLIENTAREAANIMATION, SPIF_SENDCHANGE


if __name__ == "__main__" and sys.argv[1:2] == ["--program"]:
    be_the_program(*map(int, sys.argv[2:6]))
