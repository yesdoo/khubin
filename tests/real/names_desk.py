"""Hands and eyes for test_win_names.py: just enough of a driver to start programs, bring them forward and press something. For Windows, on a machine
that nobody uses."""
from __future__ import annotations

import ctypes as C
import subprocess
import time
from ctypes import wintypes as w
from types import SimpleNamespace

from khubin.driver import system
from khubin.driver.win import names_com, names_windows as windows, programs

user32 = C.WinDLL("user32")
for name, result, takes in (("SetForegroundWindow", w.BOOL, [w.HWND]), ("SendInput", w.UINT, [w.UINT, C.c_void_p, C.c_int]), ("SetCursorPos", w.BOOL, [C.c_int, C.c_int]),
                            ("ShowWindowAsync", w.BOOL, [w.HWND, C.c_int]), ("PostMessageW", w.BOOL, [w.HWND, w.UINT, w.WPARAM, w.LPARAM]),
                            ("GetForegroundWindow", w.HWND, []), ("IsIconic", w.BOOL, [w.HWND])):
    f = getattr(user32, name)
    f.restype, f.argtypes = result, takes


class Input(C.Structure):
    """That of the mouse; a key lies over it: its code over dx, its flags over dy."""
    _fields_ = [("type", w.DWORD), ("_", w.DWORD), ("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", C.c_size_t)]


def send(kind: int, **what: int) -> None:
    one = Input(type=kind, **what)
    user32.SendInput(1, C.byref(one), C.sizeof(one))


def press(*keys: int) -> None:
    for k in keys:
        send(1, dx=k)
    for k in reversed(keys):
        send(1, dx=k, dy=2)


def click(x: float, y: float, right: bool = False) -> None:
    user32.SetCursorPos(round(x), round(y))
    for flag in ((0x8, 0x10) if right else (0x2, 0x4)):
        send(0, flags=flag)


def activate(h: int, seconds: float = 2.0) -> bool:
    if user32.IsIconic(h):
        user32.ShowWindowAsync(h, 9)
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        send(0)                                     # nothing: the last input has to come from whoever brings a window forward
        user32.SetForegroundWindow(h)
        time.sleep(0.05)
        if user32.GetForegroundWindow() == h:
            return True
    return False


def shown() -> list[int]:
    return [h for h in windows.clients() if windows.is_shown(h)]


def comes(before: set[int], seconds: float = 30, title: str = "") -> int:
    """The first new window of a program, 0 when none comes."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if new := [h for h in shown() if h not in before and title in windows.title_of(h)]:
            return new[0]
        time.sleep(0.02)
    return 0


def opened(argv: list[str], title: str = "", seconds: float = 40) -> int:
    before = set(windows.clients())
    nothing = {} if argv[0].startswith(("conhost", "wt")) else dict.fromkeys(("stdin", "stdout", "stderr"), subprocess.DEVNULL)       # a shell without input ends
    subprocess.Popen(argv, **nothing)
    h = comes(before, seconds, title)
    assert h, f"no window came for {argv[0]}"
    time.sleep(1.5)
    if h not in windows.clients():                  # it was only the first of two: a splash, or a program that has started itself anew
        h = comes(before, 10, title)
        assert h, f"the window of {argv[0]} has gone again"
    activate(h)
    return h


def close(h: int, seconds: float = 5) -> None:
    """The way a person does it. Never by ending its process: that of a terminal is also the one of the machine's agent."""
    user32.PostMessageW(h, 0x10, 0, 0)              # WM_CLOSE
    until = time.monotonic() + seconds
    while h in windows.clients() and time.monotonic() < until:
        time.sleep(0.05)


def describe(h: int) -> system.Window | None:
    if h not in windows.stack() or (rect := windows.visible_rect(h)) is None:
        return None
    app, names = programs.called(h)
    return system.Window(h, windows.title_of(h), app, windows.program_of(h), rect, names)


class Screen:
    def windows(self) -> list[system.Window]:
        return [d for h in windows.clients() if (d := describe(h))]

    def activate(self, h: int, wait: float = 1.0) -> bool:
        return activate(h, wait)

    def close(self) -> None:
        pass


def here() -> SimpleNamespace:
    """What driver/apps.py asks of a system, with the real programs.py."""
    windows.real_pixels()
    names_com.begin()
    return SimpleNamespace(Screen=Screen, leave_overview=lambda: None, hides=lambda path: False, **{n: getattr(programs, n) for n in (
        "programs", "default_for", "owners", "start", "runs_code", "is_terminal", "in_front_of_terminal", "cpu_seconds")})
