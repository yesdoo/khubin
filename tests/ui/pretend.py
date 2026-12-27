"""A system in memory: the ui runs on it without a screen, on every computer, and time passes only when a test says so.

It fulfils the contract of khubin/ui/system.py, so it also shows what a real one has to do. It is strict: a use that a real
system would take badly (a timer that is started from nowhere, a page that is spoken to after it was thrown away) is an error.

    kit = Kit()
    app = App(Core(), kit, system)
    app.bar.page.view.says("ready")         # what the page would say
    kit.turn(3000)                          # three seconds pass
"""
from __future__ import annotations

import itertools
import json
import threading
from collections import deque
from types import SimpleNamespace
from typing import Any, Callable

from khubin.ui.page import address, served
from khubin.ui.system import Area, Pointer, Rect

_numbers = itertools.count(1)


class Timer:
    def __init__(self, at: float, f: Callable[[], bool], ms: float):
        self.at, self.n, self._f, self._ms = at, next(_numbers), f, ms
        self.on = True

    def cancel(self) -> None:
        self.on = False

    def ring(self) -> None:
        self.at += self._ms
        if not self._f():
            self.on = False


class Kit:
    def __init__(self) -> None:
        self.now = 0.0                      # ms since the beginning
        self.monitor = {"id": 1, "x": 0, "y": 0, "w": 3840, "h": 2160, "scale": 2.0}
        self.bars = (66, 32, 0, 0)          # what the system keeps for itself at the left, the top, the right and the bottom
        self.mouse = Pointer(0, 0, False)
        self.moves = True                   # the person has nothing against movement
        self.others = [next(_numbers)]      # a window that this system needs beside the three of the contract
        self.copied: list[str] = []
        self.overviews_left = 0
        self.menu: dict[str, str] = {}      # of our icon
        self.act: Callable[[str], None] | None = None
        self.foreign: set[str] = set()      # shortcuts that belong to other programs
        self.shortcut = ""                  # ours
        self._soon: deque[Callable[[], None]] = deque()
        self._news = threading.Event()
        self._timers: list[Timer] = []
        self._changed: list[Callable[[], None]] = []
        self._left = False

    # ---- the main loop

    def run(self, begin: Callable[[], None]) -> int:
        """Real time does not pass here either: only `soon` counts."""
        begin()
        while not (self._left and not self._soon):
            if self._soon:
                self._soon.popleft()()
            else:
                self._news.wait(5)
                self._news.clear()
        return 0

    def quit(self) -> None:
        self._left = True
        self._news.set()

    def soon(self, f: Callable[[], None]) -> None:
        self._soon.append(f)
        self._news.set()

    def after(self, ms: int, f: Callable[[], None]) -> Timer:
        return self._timer(ms, lambda: f() and False)

    def every(self, ms: int, f: Callable[[], bool]) -> Timer:
        return self._timer(ms, f)

    def _timer(self, ms: int, f: Callable[[], bool]) -> Timer:
        assert ms > 0
        self._timers.append(Timer(self.now + ms, f, ms))
        return self._timers[-1]

    # ---- the screen

    def use(self, monitor: dict[str, Any]) -> None:
        assert {"id", "x", "y", "w", "h", "scale"} <= set(monitor)
        self.monitor = monitor

    def on_change(self, f: Callable[[], None]) -> None:
        self._changed.append(f)

    def area(self) -> Area:
        k, (left, top, right, bottom) = self.monitor["scale"], self.bars
        w, h = round(self.monitor["w"] / k), round(self.monitor["h"] / k)
        return Area(Rect(0, 0, w, h), Rect(left, top, w - left - right, h - top - bottom))

    def scale(self) -> float:
        return self.monitor["scale"]

    def pointer(self) -> Pointer:
        return self.mouse

    def animates(self) -> bool:
        return self.moves

    # ---- everything else

    def copy(self, text: str) -> None:
        self.copied.append(text)

    def programs(self, tell: Callable[[list[dict[str, str]]], None]) -> None:
        """Finding them takes a while, and nothing else has to wait for it."""
        self.after(500, lambda: tell([{"name": "Files", "id": "org.example.Files"}]))

    def leave_overview(self) -> None:
        self.overviews_left += 1

    def icon(self, words: dict[str, str], act: Callable[[str], None]) -> None:
        self.menu, self.act = words, act

    def hotkey(self, text: str, pressed: Callable[[], None]) -> str:
        if text in self.foreign:
            return "taken"
        self.shortcut, self.press_it = text, pressed
        return ""

    # ---- for the tests

    def turn(self, ms: float = 0) -> None:
        """Turn the clock: whatever is due in this time happens, in its order."""
        end = self.now + ms
        while True:
            while self._soon:
                self._soon.popleft()()
            self._timers = [t for t in self._timers if t.on]
            due = min(self._timers, key=lambda t: (t.at, t.n), default=None)
            if due is None or due.at > end:
                break
            self.now = due.at
            due.ring()
        self.now = end

    def seconds(self) -> float:
        """In the place of time.monotonic."""
        return self.now / 1000

    def change(self, bars: tuple[int, int, int, int] | None = None, **monitor: Any) -> None:
        """The person has chosen another resolution or scale, or has moved the dock."""
        self.monitor, self.bars = {**self.monitor, **monitor}, bars or self.bars
        for f in self._changed:
            f()

    def waiting(self) -> int:
        """How many timers are still running: 0 when everything has come to rest."""
        return sum(t.on for t in self._timers)


class View:
    """The page is played by the test: `says` is what it tells Python, `got` what it has heard."""

    def __init__(self, name: str, heard: Callable[[str], None], died: Callable[[str], None], *, exact: bool = False, ink: bool = False):
        assert served(address(name).split("//ui")[1]), name
        self.name, self._heard, self._died, self.exact, self.ink = name, heard, died, exact, ink
        self.told: list[tuple[str, dict]] = []
        self.loads = 0
        self.closed = False

    def load(self) -> None:
        assert not self.closed
        self.loads += 1
        self.told.clear()                   # a page that was loaded again has forgotten everything

    def tell(self, message: str) -> None:
        assert self.loads and not self.closed
        m = json.loads(message)
        self.told.append((m["e"], m["p"]))

    def close(self) -> None:
        self.closed = True

    # ---- for the tests

    def says(self, event: str, **p: Any) -> None:
        assert self.loads and not self.closed
        self._heard(json.dumps({"e": event, "p": p}))

    def dies(self, why: str = "crashed") -> None:
        self._died(why)

    def got(self, event: str) -> list[dict]:
        return [p for e, p in self.told if e == event]


class _Window:
    def __init__(self) -> None:
        self.id = next(_numbers)
        self.shown = False
        self.rects: list[dict] = []

    def show(self) -> None:
        self.shown = True

    def hide(self) -> None:
        self.shown = False

    def visible(self) -> bool:
        return self.shown

    def take_input(self, rects: list[dict]) -> None:
        assert all({"x", "y", "w", "h"} <= set(r) for r in rects)
        self.rects = rects


class BarHost(_Window):
    def __init__(self, kit: Kit, view: View, size: tuple[int, int], on_focus: Callable[[bool, bool], None]):
        super().__init__()
        self._kit, self.view, self.size, self._on_focus = kit, view, size, on_focus
        self.at = (0, 0)
        self.focused = False
        self.through = False
        self.generous = True                # the system gives us the keyboard when the person wants to write
        self.lingers = 0                    # ms until it has really gone back, as on a Mac
        self.wishes: list[float] = []       # how old each of them was
        self._wanted = False
        self.moves: list[tuple[int, int]] = []
        self.asking = False

    def show(self) -> None:
        super().show()
        self._grant()

    def move(self, x: int, y: int) -> None:
        assert isinstance(x, int) and isinstance(y, int)
        self.at = (x, y)
        self.moves.append(self.at)

    def let_through(self, on: bool) -> None:
        self.through = on

    def asks(self, on: bool) -> None:
        self.asking = on

    def take_focus(self, age: float) -> None:
        self.wishes.append(age)
        self._wanted = True
        self._grant()
        if not self.generous:
            self._kit.after(1000, self._refuse)

    def drop_focus(self) -> None:
        self._wanted = False
        if self.focused and self.lingers:
            self._kit.after(self.lingers, self.loses_keyboard)
        elif self.focused:
            self.loses_keyboard()

    def _refuse(self) -> None:
        if self._wanted and not self.focused:
            self._wanted = False
            self._on_focus(False, False)

    # ---- for the tests

    def _grant(self) -> None:
        if self._wanted and self.shown and self.generous and not self.focused:
            self.focused = True
            self._on_focus(True, False)

    def loses_keyboard(self, back: bool = False) -> None:
        self.focused = False
        self._on_focus(False, back)

    def takes(self, x: float, y: float) -> bool:
        """Would a click at this place on the screen be ours?"""
        return self.shown and not self.through and any(r["x"] <= x - self.at[0] < r["x"] + r["w"] and r["y"] <= y - self.at[1] < r["y"] + r["h"] for r in self.rects)


class GlassHost(_Window):
    def __init__(self, kit: Kit, view: View):
        super().__init__()
        self._kit, self.view = kit, view
        self.size = (0, 0)
        self.menu_came = False              # after us: it lies above us
        self.times_shown = 0

    def show(self) -> None:
        if not self.shown:
            self.menu_came = False
            self.times_shown += 1
        super().show()

    def fit(self) -> tuple[int, int]:
        whole = self._kit.area().whole
        self.size = whole.w, whole.h
        return self.size

    def below_a_menu(self) -> bool:
        return self.menu_came


class PanelHost(_Window):
    def __init__(self, kit: Kit, size: tuple[int, int], smallest: tuple[int, int], closed: Callable[[], None]):
        super().__init__()
        self.size, self.smallest, self.closed = size, smallest, closed
        self.view: View | None = None
        self.text = ""
        self.has_keyboard = False

    def fill(self, view: View | None) -> None:
        self.view = view

    def title(self, text: str) -> None:
        self.text = text

    def show(self) -> None:
        super().show()
        self.has_keyboard = True

    def hide(self) -> None:
        super().hide()
        self.has_keyboard = False

    def active(self) -> bool:
        return self.has_keyboard


class Keys:
    COMMAND, FREE, HOLD = "ctrl", "super", ("super", "ctrl", "alt", "shift")
    NAMES: dict[str, str] = {}

    def __init__(self, kit: Kit, panel: PanelHost, heard: Callable[[str, bool], None]):
        self._heard = heard
        self.on = False
        self.busy = False                   # another program holds the keyboard

    def start(self) -> bool:
        self.on = not self.busy
        return self.on

    def stop(self) -> None:
        self.on = False

    def taken(self) -> set[str]:
        return {"super+l", "super+space"}

    # ---- for the tests

    def press(self, *names: str) -> None:
        """All of them down, one after the other, and up again. Nobody hears it when nobody listens."""
        for down in (True, False):
            for name in names if down else names[::-1]:
                if self.on:
                    self._heard(name, down)


system = SimpleNamespace(Kit=Kit, View=View, BarHost=BarHost, GlassHost=GlassHost, PanelHost=PanelHost, Keys=Keys)


class Core:
    """The other end of the pipe, in the place of wire.Conn."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self.answers: dict[int, dict] = {}
        self.refused: dict[int, str] = {}

    def event(self, name: str, data: bytes | None = None, /, **p: Any) -> None:
        json.dumps(p)                       # it has to fit through the pipe
        self.events.append((name, p))

    def answer(self, id_: int, r: dict | None = None, data: bytes | None = None) -> None:
        self.answers[id_] = r or {}

    def fail(self, id_: int, code: str, msg: str = "", details: dict | None = None) -> None:
        self.refused[id_] = code

    def got(self, event: str) -> list[dict]:
        return [p for e, p in self.events if e == event]
