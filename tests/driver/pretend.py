"""A desktop that exists only in memory: windows that react, monitors, and a person at the mouse.

    desk = Desk()                                       # one monitor of 800x500 css px at 200 %, no window
    w = desk.open("Inbox", app="Mail")                  # a window in front, with the keyboard
    w.add("Send", 40, 60, does=lambda: w.add("Sent", 40, 120))
    desk.person.moves(200, 0)                           # somebody at the mouse
    here = desk.system                                  # what the driver gets: here.Screen(), here.Hand(screen), ... see pretend_system.py

Everything shared in the driver is tested on it, on every system. Windows and what is in them are placed in css px from the corner of
their monitor. What the driver sees are px and desktop places.
"""
from __future__ import annotations

import contextlib
import functools
import itertools
import json
import math
import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Container, Iterator, Sequence

import numpy as np

from khubin.driver.keys import NAMES, Combo
from khubin.driver.system import Monitor, inside

from ..pace import SLOW  # noqa: F401  (the tests of the driver take it from here)

if TYPE_CHECKING:
    from .pretend_system import Program, Seen, System, Watch

INK, PAPER, GREY, BLUE, ORANGE = 0xFF202124, 0xFFFFFFFF, 0xFFE8EAED, 0xFF3399CC, 0xFFFF7A1A
WALLPAPER = 0xFF2C2438
MODIFIERS = ("Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "ISO_Level3_Shift", "Super_L")
OTHERS = tuple(sorted(NAMES - set(MODIFIERS)))
DOT = 2                         # css px of one dot of a letter

# How one monitor can be: the same numbers as on a PC, a Retina Mac, and X11.
ALONE = Monitor(0, 0, 0, 800 * 2, 500 * 2, 2.0)
RETINA = Monitor(11, 0, 0, 800, 500, 2.0, density=2.0)
BESIDE = Monitor(12, -640, 30, 640, 400, 1.0)           # left of the main one, so its places are negative

def until(what: Callable[[], Any], seconds: float = 10) -> Any:
    """Wait until this is so, and return it. For what happens on another thread."""
    end = time.monotonic() + seconds
    while not (got := what()):
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.005)
    return got


def code_of(name: str) -> int:
    """The number of a key on this keyboard. That of "a" is 0, as on a Mac."""
    return ord(name) - ord("a") if len(name) == 1 else 1000 + (*MODIFIERS, *OTHERS).index(name)


# ------------------------------------------------------------------ what can be seen


class Part:
    """Something in a window: a button, a line of text, a field. Its place is in css px from the corner of the window."""

    def __init__(self, name: str, x: float, y: float, w: float, h: float, does: Callable[[], None] | None, paper: int, ink: int, lights_up: int,
                 moves: Callable[[float], tuple[float, float]] | None, blinks: float):
        self.name, self.x, self.y, self.w, self.h, self.does, self.paper, self.ink = name, x, y, w, h, does, paper, ink
        self.lights_up = lights_up      # the colour it has below the mouse, 0 for the same
        self.moves = moves              # its place as a function of time
        self.blinks = blinks            # seconds that it is there, and then not

    def rect(self) -> tuple[float, float, float, float]:
        if self.moves:
            self.x, self.y = self.moves(time.monotonic())
        return self.x, self.y, self.w, self.h


class Win:
    """A window. x, y, w, h: css px from the corner of its monitor."""

    def __init__(self, desk: Desk, id: int, title: str, app: str, monitor: int, rect: tuple[float, float, float, float], kind: str):
        self.desk, self.id, self.title, self.app, self.monitor, self.kind = desk, id, title, app, monitor, kind
        self.x, self.y, self.w, self.h = rect
        self.pid = 4000 + id
        self.parts: list[Part] = []
        self.paper = PAPER
        self.typed = ""                 # what has been written into it
        self.strokes: list[str] = []    # and the combinations it got: "Control_L+c"
        self.clicks: list[tuple[str, str, int]] = []        # (part or "", button, how often in a row)
        self.wheel: list[str] = []
        self.minimised = self.elsewhere = False             # elsewhere: on another desktop
        self.drawn = True               # false: it is in the list already, but there is nothing in it
        self.takes: list[tuple[float, float, float, float]] | None = None       # where it takes the mouse, from its corner; None: everywhere
        self.passes = False             # our own ui lets the mouse through for a moment
        self.framed = self.elevated = False
        self.asked_for_menu: Callable[[Part | None], None] = lambda part: None          # a click with the right button
        self.closes: float | None = 0.0                     # seconds until it goes after its close button; None: it never does

    # ---- what a test does with it

    def add(self, name: str, x: float, y: float, w: float = 0, h: float = 24, does: Callable[[], None] | None = None, paper: int = GREY, ink: int = INK,
            lights_up: int = 0, moves: Callable[[float], tuple[float, float]] | None = None, blinks: float = 0) -> Part:
        """Something with these words on it, as wide as they need."""
        with self.desk.changing():
            part = Part(name, x, y, w or 6 * DOT * len(name) + 16, h, does, paper, ink, lights_up, moves, blinks)
            self.parts.append(part)
            return part

    def remove(self, *names: str) -> None:
        with self.desk.changing():
            self.parts = [p for p in self.parts if names and p.name not in names]

    def part(self, name: str) -> Part:
        return next(p for p in self.parts if p.name == name)

    def alter(self, name: str, /, **what: Any) -> None:
        """This part is different from now on: alter("Send", name="Sent")."""
        with self.desk.changing():
            part = self.part(name)
            for key, value in what.items():
                setattr(part, key, value)

    def change(self, **what: Any) -> None:
        with self.desk.changing():
            for key, value in what.items():
                setattr(self, key, value)

    def close(self) -> None:
        with self.desk.changing():
            if self in self.desk.wins:
                self.desk.wins.remove(self)
                if self.desk.keys_at == self.id:
                    self.desk.keys_at = next((w.id for w in self.desk.wins if w.kind == "normal" and not w.minimised), 0)

    def middle(self, name: str) -> tuple[int, int]:
        """The middle of a part in px of its monitor, as the driver counts."""
        x, y, w, h = self.part(name).rect()
        k = self.desk.monitors[self.monitor].scale
        return round((self.x + x + w / 2) * k), round((self.y + y + h / 2) * k)

    # ---- for the desk

    def visible(self) -> bool:
        return not self.minimised and not self.elsewhere

    def has(self, cx: float, cy: float) -> bool:
        """Does it take the mouse at this place of its monitor?"""
        if self.passes or not self.visible() or not inside((self.x, self.y, self.w, self.h), cx, cy):
            return False
        return self.takes is None or any(inside(r, cx - self.x, cy - self.y) for r in self.takes)

    def part_at(self, cx: float, cy: float) -> Part | None:
        return next((p for p in reversed(self.parts) if inside(p.rect(), cx - self.x, cy - self.y)), None)


_letters: dict[tuple[str, int], np.ndarray] = {}


def letter(c: str, dot: int) -> np.ndarray:
    """Five by seven dots, others for every letter. No font is needed, and it looks the same everywhere."""
    if (c, dot) not in _letters:
        dots = np.random.default_rng(ord(c)).random((7, 5)) < 0.5 if c != " " else np.zeros((7, 5), bool)
        _letters[c, dot] = dots.repeat(dot, 0).repeat(dot, 1)
    return _letters[c, dot]


def fill(canvas: np.ndarray, x: float, y: float, w: float, h: float, colour: int) -> None:
    canvas[max(0, round(y)):max(0, round(y + h)), max(0, round(x)):max(0, round(x + w))] = colour


def write(canvas: np.ndarray, x: float, y: float, words: str, scale: float, ink: int) -> None:
    dot = max(1, round(DOT * scale))
    for i, c in enumerate(words):
        dots = letter(c, dot)
        x0, y0 = round(x) + 6 * dot * i, round(y)
        if x0 < 0 or y0 < 0:
            continue
        place = canvas[y0:y0 + dots.shape[0], x0:x0 + dots.shape[1]]
        place[dots[:place.shape[0], :place.shape[1]]] = ink


# ------------------------------------------------------------------ the desk


class Desk:
    """sees_us: our own windows are in the pictures, as on X11. asks_ui: only our own ui can let the mouse through its windows, as on a Mac.
    On such a system nobody can see from outside that our bar has the keyboard, and only it can give that back.
    tells_shortcut: the Watch finds out about our shortcut by itself, as on a Mac and Windows. lag: seconds until what was drawn is in a
    picture. watched_apart: in a process of its own, see pretend_watcher.py."""

    def __init__(self, *monitors: Monitor, sees_us: bool = True, asks_ui: bool = False, tells_shortcut: bool = False, lag: float = 0.0,
                 watched_apart: bool = False):
        self.lag, self.watched_apart = lag, watched_apart
        self.watch_file: Path | None = None
        self.lock = threading.RLock()
        self.monitors = list(monitors or (ALONE,))
        self.used = self.monitors[0]
        self.wins: list[Win] = []                       # topmost first
        self.ids = itertools.count(1)
        self.sees_us, self.asks_ui, self.tells_shortcut = sees_us, asks_ui, tells_shortcut
        self.pointer = (400.0, 300.0)                   # a desktop place
        self.down: set[str] = set()                     # buttons
        self.held: list[str] = []                       # keys that are down
        self.theirs: set[str] = set()                   # and those among them that the person holds
        self.keys_at = 0                                # the window with the keyboard
        self.says_active: int | None = None             # what the system says about that, when it is late
        self.locked, self.overview, self.asleep = "", False, False
        self.awake: list[bool] = []
        self.allowed = {"screen": True, "control": True}
        self.asked_for: list[str] = []
        self.dock: tuple[float, float, float, float] | None = None       # css px on the first monitor
        self.taken: set[Combo] = set()                  # shortcuts that the system has for itself
        self.watches: list[Watch] = []
        self.screens: list[Seen] = []                   # those that have not been closed
        self.programs: dict[str, Program] = {}
        self.chosen: dict[str, str] = {}                # what for -> id of the program
        self.started: list[tuple[str, tuple[str, ...], bool]] = []
        self.starts: Callable[[Program, tuple[str, ...]], None] = lambda p, addresses: None       # what happens then
        self.busy: dict[int, float] = {}                # pid -> how much of a processor it needs
        self.hand_did: list[tuple] = []                 # everything the driver has done with the mouse
        self.deaf = False                               # nobody would notice the person
        self.rests: list[bool] = []                     # what the Watch was told about resting
        self.passing: list[bool] = []                   # what our ui was asked for
        self.person = Hands(self)
        self.reader_file: Path | None = None
        self._due: list[tuple[float, Callable[[], None]]] = []
        self._version = 0
        self._pictures: dict[tuple[int, bool], tuple[int, np.ndarray]] = {}

    @functools.cached_property
    def system(self) -> System:
        """This desk as the driver sees it."""
        from .pretend_system import System              # down here, because each of the two files needs the other
        return System(self)

    def plug(self, *monitors: Monitor) -> None:
        """These are there from now on: one more, one less, or the same with another resolution."""
        with self.changing():
            self.monitors[:] = monitors
            self._pictures.clear()

    # ---- windows

    def open(self, title: str, app: str = "", rect: tuple[float, float, float, float] = (100, 60, 600, 380), monitor: int = 0, kind: str = "normal",
             front: bool = True, keys: bool = True) -> Win:
        """kind: normal, desktop (the icons), splash, menu, ours."""
        with self.changing():
            w = Win(self, next(self.ids), title, app or title, monitor, rect, kind)
            floating = [o for o in self.wins if o.kind in ("ours", "menu")]
            if kind in ("ours", "menu"):
                self.wins.insert(0, w)
            else:
                self.wins.insert(len(floating) if front else len(self.wins), w)
            if kind == "normal" and keys:
                self.keys_at = w.id
            return w

    def our_bar(self, rect: tuple[float, float, float, float] = (200, 10, 400, 200), shown: tuple[float, float, float, float] = (0, 0, 400, 44), monitor: int = 0) -> Win:
        """Khubin's bar: its window is larger than what it shows."""
        w = self.open("bar", "Khubin", rect, monitor, "ours")
        w.change(takes=[shown], paper=INK)
        return w

    def our_glass(self, monitor: int = 0) -> Win:
        """The sheet for the drawings: the mouse goes through. An orange square lies beside the mouse, as our arrowhead does."""
        m = self.monitors[monitor]
        w = self.open("glass", "Khubin", (0, 0, self.css(m, m.w), self.css(m, m.h)), monitor, "ours")
        w.change(takes=[])
        return w

    def win(self, id: int) -> Win | None:
        return next((w for w in self.wins if w.id == id), None)

    def front_program(self) -> int:
        return next((w.id for w in self.wins if w.kind == "normal" and w.visible()), 0)

    def bring_forward(self, w: Win, keys: bool = True) -> None:
        with self.changing():
            w.minimised = w.elsewhere = False
            if w.kind not in ("ours", "menu", "desktop"):
                self.wins.remove(w)
                self.wins.insert(sum(o.kind in ("ours", "menu") for o in self.wins), w)
            if keys:
                self.keys_at = w.id

    def install(self, id: str, name: str, *names: str, categories: str = "", **more: Any) -> Program:
        """A program. names: what else it is called."""
        from .pretend_system import Program
        p = Program(id, name, (name, *names), categories=frozenset(categories.split()), **more)
        self.programs = {**self.programs, id: p}        # another object: something has been installed
        return p

    # ---- time

    @contextlib.contextmanager
    def changing(self) -> Iterator[None]:
        with self.lock:
            self._version += 1
            yield

    def later(self, seconds: float, f: Callable[[], None]) -> None:
        """Something happens by itself after a while. Nobody notices it before somebody looks."""
        with self.lock:
            self._due.append((time.monotonic() + seconds, f))

    @contextlib.contextmanager
    def now(self) -> Iterator[None]:
        """The desk at this moment, which stays like that for the length of the block."""
        with self.lock:
            while due := [d for d in self._due if d[0] <= time.monotonic()]:
                self._due.remove(first := min(due, key=lambda d: d[0]))
                first[1]()
            yield

    # ---- places

    def css(self, m: Monitor, v: float) -> float:
        """A length on this monitor in css px."""
        return v * m.density / m.scale

    def on(self, x: float, y: float) -> tuple[int, float, float]:
        """A desktop place as (monitor, css px from its corner). Outside of all: that of the first."""
        i = next((i for i, m in enumerate(self.monitors) if inside((m.x, m.y, m.w, m.h), x, y)), 0)
        m = self.monitors[i]
        return i, self.css(m, x - m.x), self.css(m, y - m.y)

    def at(self, x: float, y: float, skip: Container[int] = ()) -> Win | None:
        """The window that a click at this desktop place reaches."""
        i, cx, cy = self.on(x, y)
        return next((w for w in self.wins if w.monitor == i and w.id not in skip and w.has(cx, cy)), None)

    # ---- pictures

    def picture(self, i: int, with_us: bool) -> np.ndarray:
        """Monitor number i. Not to be changed."""
        m = self.monitors[i]
        version, old = self._pictures.get((m.id, with_us), (-1, None))
        if version == self._version and not any(p.moves or p.blinks or p.lights_up for w in self.wins for p in w.parts):
            return old
        canvas = np.full((round(m.h * m.density), round(m.w * m.density)), WALLPAPER, np.uint32)
        for w in reversed(self.wins):
            if w.monitor == i and w.visible() and (with_us or w.kind != "ours"):
                self._draw(canvas, w, m.scale)
        self._pictures[m.id, with_us] = self._version, canvas
        return canvas

    def _draw(self, canvas: np.ndarray, w: Win, k: float) -> None:
        if w.title == "glass":
            i, cx, cy = self.on(*self.pointer)
            if i == w.monitor:
                fill(canvas, (cx + 6) * k, (cy + 6) * k, 14 * k, 14 * k, ORANGE)
            return
        for x, y, ww, h in w.takes if w.kind == "ours" and w.takes is not None else [(0, 0, w.w, w.h)]:
            fill(canvas, (w.x + x) * k, (w.y + y) * k, ww * k, h * k, w.paper if w.drawn else GREY)
        if not w.drawn:
            return
        under = self.at(*self.pointer) is w
        _, cx, cy = self.on(*self.pointer)
        if w.typed:
            write(canvas, (w.x + 16) * k, (w.y + w.h - 40) * k, w.typed[-40:].replace("\n", " "), k, INK)
        for p in w.parts:
            if p.blinks and time.monotonic() % (2 * p.blinks) >= p.blinks:
                continue
            x, y, ww, h = p.rect()
            lit = p.lights_up and under and inside((x, y, ww, h), cx - w.x, cy - w.y)
            fill(canvas, (w.x + x) * k, (w.y + y) * k, ww * k, h * k, p.lights_up if lit else p.paper)
            write(canvas, (w.x + x + 8) * k, (w.y + y + (h - 7 * DOT) / 2) * k, p.name, k, p.ink)

    # ---- mouse and keyboard, whoever moves them

    def go(self, x: float, y: float) -> None:
        with self.changing():
            self.pointer = x, y

    def button(self, name: str, pressed: bool, count: int = 1) -> None:
        with self.changing():
            (self.down.add if pressed else self.down.discard)(name)
            w = self.at(*self.pointer)
            if w is None:
                return
            _, cx, cy = self.on(*self.pointer)
            part = w.part_at(cx, cy)
            if pressed:
                if w.kind in ("normal", "ours") and name != "middle":
                    self.bring_forward(w)
                w.clicks.append((part.name if part else "", name, count))
                k = self.monitors[w.monitor].scale
                if w.closes is not None and name == "left" and w.kind == "normal" and cy - w.y < 40 and w.x + w.w - cx < 40:
                    self.later(w.closes, w.close)
                elif part and part.does and name == "left":
                    part.does()
                elif name == "right":
                    w.asked_for_menu(part)

    def turn(self, direction: str, notches: int) -> None:
        with self.changing():
            if w := self.at(*self.pointer):
                w.wheel += [direction] * notches

    def write(self, c: str) -> None:
        with self.changing():
            if w := self.win(self.keys_at):
                w.typed += c

    def strike(self, mods: Sequence[str], key: str) -> None:
        with self.changing():
            if w := self.win(self.keys_at):
                w.strokes.append("+".join((*mods, key)))
                if (tuple(mods), key) == (("Alt_L",), "F4") and w.closes is not None:
                    self.later(w.closes, w.close)

    def tell(self, ours: bool, *event: Any) -> None:
        if self.watch_file:
            s = self.system.Screen()
            p, front = s.pointer(), self.front_program() if self.asks_ui else self.keys_at
            now = {"active": front, "top": s.top_at(*p), "client": s.client_at(*p), "pointer": p}
            s.close()
            with self.watch_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"by": os.getpid() if ours else 0, "event": event, "now": now}) + "\n")
        for w in self.watches:
            w.heard.put((ours, event))

    # ---- for the reader of buttons, which is a process of its own: see pretend_reader.py

    def write_down(self) -> None:
        """What is in the windows, in desktop places."""
        out = []
        with self.lock:
            for w in self.wins:
                m = self.monitors[w.monitor]
                k = m.scale / m.density
                for p in w.parts:
                    x, y, ww, h = p.rect()
                    out.append({"xid": w.id, "app": w.app, "window": w.title, "front": self.keys_at == w.id, "name": p.name, "x": m.x + (w.x + x) * k,
                                "y": m.y + (w.y + y) * k, "w": ww * k, "h": h * k})
        self.reader_file.write_text(json.dumps(out), "utf-8")


class Hands:
    """The person at the mouse and the keyboard. Places and ways are css px on the monitor where the mouse is, or on the first."""

    def __init__(self, desk: Desk):
        self._desk = desk

    def moves(self, dx: float, dy: float = 0) -> None:
        d = self._desk
        with d.lock:
            m = d.monitors[d.on(*d.pointer)[0]]
            k = m.scale / m.density
            d.go(d.pointer[0] + dx * k, d.pointer[1] + dy * k)
            d.tell(False, "moved", math.hypot(dx, dy) * m.scale)

    def goes(self, x: float, y: float, monitor: int = 0) -> None:
        d = self._desk
        with d.lock:
            m = d.monitors[monitor]
            k = m.scale / m.density
            way = math.hypot(m.x + x * k - d.pointer[0], m.y + y * k - d.pointer[1]) * m.density
            d.go(m.x + x * k, m.y + y * k)
            d.tell(False, "moved", way)

    def clicks(self, button: str = "left") -> None:
        d = self._desk
        with d.lock:
            for pressed in (True, False):
                d.button(button, pressed)
                d.tell(False, "button", button, pressed, d.pointer)

    def turns_the_wheel(self, direction: str = "down", notches: int = 1) -> None:
        d = self._desk
        with d.lock:
            d.turn(direction, notches)
            d.tell(False, "wheel")

    def touches(self) -> None:
        self._desk.tell(False, "touched")

    def holds(self, key: str) -> None:
        d = self._desk
        with d.lock:
            mods = [k for k in d.held if k in MODIFIERS]
            shortcut = any(w.hotkey and w.hotkey.key == key and set(w.hotkey.mods) == set(mods) for w in d.watches)
            d.held.append(key)
            d.theirs.add(key)
            d.tell(False, *(["shortcut"] if shortcut and d.tells_shortcut else ["key", key, True]))
            if key not in MODIFIERS and not shortcut:       # that one never reaches a program
                d.write(key) if len(key) == 1 and not mods else d.strike(mods, key)

    def lets_go(self, key: str) -> None:
        d = self._desk
        with d.lock:
            if key in d.held:
                d.held.remove(key)
            d.theirs.discard(key)
            d.tell(False, "key", key, False)

    def presses(self, *keys: str) -> None:
        """All of them down, one after the other, and up again."""
        for k in keys:
            self.holds(k)
        for k in reversed(keys):
            self.lets_go(k)
