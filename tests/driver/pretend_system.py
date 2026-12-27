"""The desk of pretend.py as the driver gets it: the contract of khubin/driver/system.py as something that runs.

A real system has to behave like this one: where a test on it says what a Screen, a Hand, a Keyboard or a Watch does, that is what is
expected of yours."""
from __future__ import annotations

import contextlib
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable, Container, Iterator, NamedTuple, Sequence

import numpy as np

from khubin.driver import own as shared
from khubin.driver.keys import NAMES, PACES, Combo, typeable
from khubin.driver.person import wait_for_modifiers
from khubin.driver.stop import Refused, Stop
from khubin.driver.system import Monitor, NotAllowed, Pointer, Rect, Window, inside

from .pretend import MODIFIERS, ORANGE, Desk, Win, code_of


class Seen:
    """What every Screen of the desk can do. See Screen in khubin/driver/system.py."""
    desk: Desk
    first_click_is_lost = False

    def __init__(self, with_us: bool = False):
        self._with_us, self._own_picture = with_us, None
        self._sent: list[tuple[float, np.ndarray]] = []             # what is still on its way to us, when pictures are late
        self.desk.screens.append(self)

    def close(self) -> None:
        self.desk.screens.remove(self)                  # an error for one that is closed twice

    # ---- the screen in use

    def monitors(self) -> list[Monitor]:
        return list(self.desk.monitors)

    def use(self, monitor: Monitor) -> None:
        with self.desk.lock:
            assert monitor in self.desk.monitors
            self.desk.used = monitor

    def where(self) -> Monitor:
        return self.desk.used

    def size(self) -> tuple[int, int]:
        m = self._here()
        return round(m.w * m.density), round(m.h * m.density)

    def pointer(self) -> Pointer:
        with self.desk.now():
            return Pointer(*self._here().px(*self.desk.pointer))

    def _here(self) -> Monitor:
        """The one in use as it is right now: it may have got another size since it was chosen."""
        return next((m for m in self.desk.monitors if m.id == self.desk.used.id), self.desk.monitors[0])

    def _picture(self, with_us: bool) -> np.ndarray:
        return self.desk.picture(self.desk.monitors.index(self._here()), with_us)

    # ---- pictures

    def grab(self) -> np.ndarray:
        with self.desk.now():
            self._ready()
            now = self._picture(self.sees_us or self._with_us)
            if self.desk.lag:
                now = self._late(now)
            if self._own_picture is None or self._own_picture.shape != now.shape:
                self._own_picture = now.copy()
            else:
                np.copyto(self._own_picture, now)       # as with a real one, whoever has kept the last picture sees the new one in it
            return self._own_picture

    def _late(self, picture: np.ndarray) -> np.ndarray:
        at = time.monotonic()
        if not self._sent or self._sent[-1][1] is not picture:
            self._sent.append((at, picture))
        while len(self._sent) > 1 and self._sent[1][0] <= at - self.desk.lag:
            self._sent.pop(0)
        return self._sent[0][1]

    def catch_up(self) -> bool:
        if self.desk.lag:
            with self.desk.now():
                self._late(self._picture(self.sees_us or self._with_us))
            time.sleep(self.desk.lag)
        return self.desk.lag > 0

    def with_drawings(self, own: shared.Own) -> np.ndarray | None:
        return None

    def part(self, rect: Rect) -> np.ndarray:
        x, y, w, h = rect
        with self.desk.now():
            self._ready()
            now = self._picture(self.sees_us or self._with_us)
            assert w > 0 and h > 0 and 0 <= x and 0 <= y and x + w <= now.shape[1] and y + h <= now.shape[0], f"{rect} is not on the screen"
            return now[y:y + h, x:x + w].copy()

    def _ready(self) -> None:
        if not self.desk.allowed["screen"]:
            raise NotAllowed("screen")
        if self.desk.asleep:
            raise OSError("the monitor sleeps")

    def shows(self, id: int, picture: np.ndarray, scale: float) -> bool:
        with self.desk.now():
            w = self.desk.win(id)
            return w is None or w.drawn

    # ---- the windows of programs

    def _window(self, w: Win) -> Window:
        m = self.desk.monitors[w.monitor]
        k, here = m.scale / m.density, self._here()
        x0, y0 = here.px(m.x + w.x * k, m.y + w.y * k)
        x1, y1 = here.px(m.x + (w.x + w.w) * k, m.y + (w.y + w.h) * k)
        return Window(w.id, w.title, w.app, w.pid, (x0, y0, x1 - x0, y1 - y0), (w.kind,))

    def clients(self) -> list[int]:
        with self.desk.now():
            return [w.id for w in self.desk.wins if w.kind != "menu" and w.title != "glass"]

    def windows(self) -> list[Window]:
        with self.desk.now():
            return [self._window(w) for w in self.desk.wins if w.kind != "menu" and w.title != "glass"]

    def describe(self, id: int) -> Window | None:
        with self.desk.now():
            w = self.desk.win(id) or self.desk.win(id - 1000)
            return w and self._window(w)

    def title_of(self, id: int) -> str:
        w = self.describe(id)
        return w.title if w else ""

    def is_shown(self, id: int) -> bool:
        w = self.desk.win(id)
        return bool(w) and w.visible()

    def active(self) -> int:
        with self.desk.now():
            if self.desk.asks_ui:                       # see ours_has_keyboard in system.py
                return self.desk.system.ours or self.desk.front_program()
            return self.desk.keys_at if self.desk.says_active is None else self.desk.says_active

    def activate(self, id: int, wait: float = 1.0) -> bool:
        if self.desk.asks_ui and self.desk.system.ours:
            self.desk.system.aside(True)
            self.desk.system.aside(False)
        with self.desk.now():
            if w := self.desk.win(id):
                self.desk.bring_forward(w)
            return w is not None

    def top_at(self, x: int, y: int, skip: Container[int] = ()) -> int:
        with self.desk.now():
            w = self.desk.at(*self._here().desktop(x, y), skip)
            return 0 if w is None else w.id + 1000 if w.framed else w.id

    def client_at(self, x: int, y: int) -> int:
        with self.desk.now():
            w = self.desk.at(*self._here().desktop(x, y))
            return w.id if w and w.kind != "menu" else 0

    def frame(self, id: int) -> int:
        w = self.desk.win(id)
        return id + 1000 if w and w.framed else id

    def is_desktop(self, id: int) -> bool:
        w = self.desk.win(id)
        return bool(w) and w.kind == "desktop"

    def is_splash(self, id: int) -> bool:
        w = self.desk.win(id)
        return bool(w) and w.kind == "splash"

    def on_dock(self, x: int, y: int) -> bool:
        i, cx, cy = self.desk.on(*self._here().desktop(x, y))
        return bool(self.desk.dock) and i == 0 and inside(self.desk.dock, cx, cy)

    def closed_by(self, x: int, y: int, scale: float) -> int:
        with self.desk.now():
            i, cx, cy = self.desk.on(*self._here().desktop(x, y))
            w = self.desk.at(*self._here().desktop(x, y))
            return w.id if w and w.kind == "normal" and cy - w.y < 40 and w.x + w.w - cx < 40 else 0

    def reachable(self, id: int) -> bool:
        w = self.desk.win(id)
        return w is None or not w.elevated

    # ---- our own windows

    def gets_keys(self, ids: Container[int]) -> bool:
        return (self.desk.system.ours if self.desk.asks_ui else self.desk.keys_at) in ids           # the truth, whatever `active` says

    @contextlib.contextmanager
    def let_through(self, ids: Sequence[int]) -> Iterator[None]:
        wins = [w for id in ids if (w := self.desk.win(id))]
        if self.desk.asks_ui:
            self.desk.system.aside(True)
        else:
            for w in wins:
                w.passes = True
        try:
            yield
        finally:
            if self.desk.asks_ui:
                self.desk.system.aside(False)
            else:
                for w in wins:
                    w.passes = False


class SeesUs(Seen):
    """As on X11: our bar and our drawings are in every picture."""
    sees_us = True

    def without(self, own: shared.Own, picture: np.ndarray, scale: float) -> list[Rect]:
        with self.desk.now():
            below, places = self._picture(False), []
            for x, y, w, h in [r for bar in own.bars for r in self.shape(bar)]:
                x0, y0, x1, y1 = max(0, x), max(0, y), min(picture.shape[1], x + w), min(picture.shape[0], y + h)
                if x1 > x0 and y1 > y0:
                    picture[y0:y1, x0:x1] = below[y0:y1, x0:x1]
                    places.append((x0, y0, x1 - x0, y1 - y0))
            return places

    def without_drawings(self, own: shared.Own, picture: np.ndarray, part: np.ndarray, rect: Rect) -> None:
        if own.overlay:
            x, y, w, h = rect
            with self.desk.now():
                drawn = part == ORANGE
                part[drawn] = self._picture(False)[y:y + h, x:x + w][drawn]

    def hidden(self, own: shared.Own, rect: Rect) -> np.ndarray:
        x, y, w, h = rect
        out = np.zeros(((h + 1) // 2, (w + 1) // 2), bool)
        if own.windows:
            with self.desk.now():
                covered = self._picture(True)[y:y + h, x:x + w] != self._picture(False)[y:y + h, x:x + w]
            rows, cols = np.nonzero(covered)
            out[rows // 2, cols // 2] = True
            for _ in range(3 if out.any() else 0):
                out[1:] |= out[:-1].copy()
                out[:-1] |= out[1:].copy()
                out[:, 1:] |= out[:, :-1].copy()
                out[:, :-1] |= out[:, 1:].copy()
        return out

    def programs(self, own: shared.Own, rect: Rect) -> np.ndarray | None:
        x, y, w, h = rect
        with self.desk.now():
            return self._picture(False)[y:y + h, x:x + w].copy()

    def shape(self, id: int) -> list[Rect]:
        w = self.desk.win(id)
        if w is None or not w.visible():
            return []
        m, here = self.desk.monitors[w.monitor], self._here()
        k, out = m.scale / m.density, []
        for x, y, ww, h in [(0, 0, w.w, w.h)] if w.takes is None else w.takes:
            x0, y0 = here.px(m.x + (w.x + x) * k, m.y + (w.y + y) * k)
            x1, y1 = here.px(m.x + (w.x + x + ww) * k, m.y + (w.y + y + h) * k)
            out.append((x0, y0, x1 - x0, y1 - y0))
        return out


class LeavesUsOut(shared.Unseen, Seen):
    """As on macOS and Windows: the pictures are without our own windows, unless somebody wants to see them on a phone."""

    def with_drawings(self, own: shared.Own) -> np.ndarray | None:
        glass = self.desk.win(own.overlay)
        if glass is None or not glass.parts:
            return None
        with self.desk.now():
            return self.desk.picture(self.desk.monitors.index(self._here()), True)


class Hand:
    """See Hand in khubin/driver/system.py. desk.hand_did has all it has done, in px."""
    desk: Desk

    def __init__(self, screen: Seen):
        self._screen = screen

    def _go(self, x: int, y: int) -> None:
        self.desk.go(*self._screen._here().desktop(x, y))
        self.desk.tell(True, "moved", 1)

    def to(self, x: int, y: int) -> None:
        with self.desk.lock:
            self._go(x, y)
            self.desk.hand_did.append(("to", x, y))

    def button(self, name: str, pressed: bool, at: tuple[int, int] | None = None, count: int = 1) -> None:
        assert name in ("left", "right", "middle")
        with self.desk.lock:
            if at:
                self._go(*at)
            self.desk.hand_did.append(("down" if pressed else "up", name, at, count))
            self.desk.button(name, pressed, count)
            self.desk.tell(True, "button", name, pressed, self.desk.pointer)

    def wheel(self, direction: str, notches: int) -> None:
        assert direction in ("up", "down", "left", "right")
        with self.desk.lock:
            self.desk.hand_did.append(("wheel", direction, notches))
            self.desk.turn(direction, notches)
            self.desk.tell(True, "wheel")

    @contextlib.contextmanager
    def alone(self) -> Iterator[None]:
        """Whatever the person does meanwhile comes after it. Not where our own ui has to do something in between: nobody can keep
        the mouse still on a Mac."""
        with contextlib.nullcontext() if self.desk.asks_ui else self.desk.lock:
            yield


class Keyboard:
    """See Keyboard in khubin/driver/system.py."""
    desk: Desk

    def __init__(self, screen: Seen, stop: Stop, modifier_at: Callable[[], float]):
        self._stop, self._modifier_at = stop, modifier_at
        self._down: list[str] = []
        self.closed, self.layouts_changed = False, 0

    def type(self, text: str, speed: str, generation: int, window: int, same_place: Callable[[], None], check: Callable[[], None] | None = None) -> None:
        text, pace, due = typeable(text), PACES[speed], time.monotonic()
        for i in range(0, len(text), pace.batch):
            self._stop.wait(due - time.monotonic(), generation)
            self.free(generation)
            same_place()
            with self.desk.lock:
                self._stop.check(generation)
                if check:
                    check()
                for c in text[i:i + pace.batch]:
                    self._stroke((), c)
            due = max(due + pace.pause, time.monotonic())

    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None:
        with self.hold(combo, generation, check):
            pass

    @contextlib.contextmanager
    def hold(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> Iterator[None]:
        if len(combo.key) > 1 and combo.key not in NAMES:
            raise Refused("bad", f"unknown key: {combo.key}")
        with self.desk.lock:
            self._stop.check(generation)
            if check:
                check()
            for k in (*combo.mods, combo.key):
                self._hold(k)
            self.desk.strike(combo.mods, combo.key)
        try:
            yield
        finally:
            self.release()

    @contextlib.contextmanager
    def modifiers(self, names: Sequence[str], generation: int) -> Iterator[None]:
        self._stop.check(generation)
        for k in names:
            self._hold(k)
        try:
            yield
        finally:
            self.release()

    def _stroke(self, mods: Sequence[str], c: str) -> None:
        self.desk.tell(True, "key", c, True)
        self.desk.write(c)
        self.desk.tell(True, "key", c, False)

    def _hold(self, key: str) -> None:
        with self.desk.lock:
            self._down.append(key)
            self.desk.held.append(key)
            self.desk.tell(True, "key", key, True)

    def free(self, generation: int) -> None:
        held = lambda: bool(self.desk.theirs & set(MODIFIERS))
        if held() and not wait_for_modifiers(held, self._modifier_at, self._stop, generation):
            with self.desk.lock:                        # a remote desktop has left it hanging
                self.desk.theirs -= set(MODIFIERS)
                self.desk.held = [k for k in self.desk.held if k not in MODIFIERS]

    def release(self) -> None:
        with self.desk.lock:
            for k in reversed(self._down):
                self.desk.held.remove(k)
                self.desk.tell(True, "key", k, False)
            self._down.clear()

    def tidy(self) -> float | None:
        return None

    def layout_changed(self) -> None:
        self.layouts_changed += 1

    def close(self) -> None:
        self.release()
        self.closed = True


class Watch(threading.Thread):
    """See Watch in khubin/driver/system.py."""
    desk: Desk
    NUMBERS = {"left": 1, "middle": 2, "right": 3}

    def __init__(self, person: Any, own: shared.Own, layout_changed: Callable[[], None]):
        super().__init__(name="watch", daemon=True)
        self._person, self._layout_changed = person, layout_changed
        self.heard: queue.SimpleQueue = queue.SimpleQueue()
        self.hotkey: Combo | None = None
        self._front = -1
        self.desk.watches.append(self)

    def set_hotkey(self, combo: Combo) -> str:
        if not combo.mods:
            return "bad"
        if combo in self.desk.taken:
            return "taken"
        self.hotkey = combo
        return ""

    def sees(self) -> bool:
        return self.is_alive() and not self.desk.deaf

    def rest(self, on: bool) -> None:
        self.desk.rests.append(on)

    def end(self) -> None:
        self.heard.put(None)

    def settled(self, seconds: float = 5) -> None:
        """For tests: until all that has happened so far is judged."""
        done = threading.Event()
        self.heard.put((False, ("wait", done)))
        assert done.wait(seconds)

    def run(self) -> None:
        while True:
            if (front := self.desk.keys_at) != self._front:
                self._front = front
                self._person.turned_to(front)
            try:
                got = self.heard.get(timeout=0.05)
            except queue.Empty:
                continue
            if got is None:
                return
            ours, (what, *about) = got
            if not ours:                                # a real one has to find out which are its own
                getattr(self, "_" + what)(*about)

    def _wait(self, done: threading.Event) -> None:
        done.set()

    def _moved(self, way: float) -> None:
        self._person.moved(way)

    def _button(self, name: str, pressed: bool, at: tuple[float, float]) -> None:
        if pressed:
            self._person.button(self.NUMBERS[name], *self._person.screen._here().px(*at))

    def _wheel(self) -> None:
        self._person.wheel()

    def _touched(self) -> None:
        self._person.touched()

    def _shortcut(self) -> None:
        self._person.shortcut()

    def _key(self, name: str, pressed: bool) -> None:
        def is_ours() -> bool:
            held = {k for k in MODIFIERS if code_of(k) in self._person.held}
            return self.hotkey is not None and name == self.hotkey.key and held == set(self.hotkey.mods)
        kind = "escape" if name == "Escape" else "super" if name == "Super_L" else "modifier" if name in MODIFIERS else ""
        self._person.key(code_of(name), pressed, kind, None if self.desk.tells_shortcut else is_ours)

    def _layout(self) -> None:
        self._layout_changed()


class Program(NamedTuple):
    """An installed program. See Program in khubin/driver/system.py."""
    id: str
    name: str
    names: tuple[str, ...] = ()
    kinds: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    categories: frozenset[str] = frozenset()
    technical: tuple[str, ...] = ()
    exec: str = ""
    hidden: bool = False
    terminal: bool = False


class System:
    """See System in khubin/driver/system.py."""
    READER = "tests.driver.pretend_reader"
    COMMAND = "ctrl"
    CLOSES_WINDOW = frozenset({(("Alt_L",), "F4")})
    MAY_CLOSE_WINDOW = frozenset({(("Control_L",), "w"), (("Control_L",), "s")})

    def __init__(self, desk: Desk):
        self.desk = desk
        self.Screen = type("Screen", (SeesUs if desk.sees_us else LeavesUsOut,), {"desk": desk})
        self.Hand, self.Keyboard, self.Watch = (type(c.__name__, (c,), {"desk": desk}) for c in (Hand, Keyboard, Watch))
        self.aside: Callable[[bool], None] = lambda on: None
        self.NAMES_MS = 140
        self.WATCHER = "tests.driver.pretend_watcher" if desk.watched_apart else ""
        self.ours = 0

    def prepare(self, aside: Callable[[bool], None]) -> None:
        self.aside = aside

    def run(self, work: Callable[[], None]) -> None:
        """As on a Mac: the main thread stays here."""
        other = threading.Thread(target=work)
        other.start()
        other.join()

    def ours_has_keyboard(self, window: int) -> int:
        self.ours = window
        return self.desk.front_program() if window and self.desk.asks_ui else 0

    def about(self) -> dict[str, Any]:
        return {"wm": "pretend", "layouts": ["us"]}

    def allowed(self) -> dict[str, bool]:
        return self.desk.allowed

    def allow(self, what: str) -> None:
        self.desk.asked_for.append(what)

    def keeps(self, combo: Combo) -> bool:
        return "Super_L" in (*combo.mods, combo.key)

    def locked(self) -> str:
        return self.desk.locked

    def stay_awake(self, on: bool) -> None:
        self.desk.awake.append(on)

    def overview_is_open(self) -> bool:
        return self.desk.overview

    def leave_overview(self) -> None:
        self.desk.overview = False

    def programs(self) -> dict[str, Program]:
        return self.desk.programs

    def default_for(self, what: str) -> str:
        return self.desk.chosen.get(what, "")

    def owners(self, window: Window, programs: dict[str, Program]) -> set[str]:
        return {p.id for p in programs.values() if window.app in (p.name, *p.technical)}

    def start(self, program: Program, addresses: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None:
        if program.exec == "gone":
            raise OSError("there is no such file")
        self.desk.started.append((program.id, tuple(addresses), new))
        if program.exec == "ends at once":
            threading.Timer(0.1, failed).start()
        else:
            self.desk.starts(program, tuple(addresses))

    def runs_code(self, path: str) -> bool:
        return path.lower().endswith((".exe", ".sh", ".desktop", ".appimage", ".app"))

    def hides(self, path: str) -> bool:
        return "secrets" in Path(path).parts

    def is_files(self, window: Window) -> bool:
        return window.app == "Files" or window.names == ("desktop",)

    def is_terminal(self, window: Window) -> bool:
        return window.app == "Terminal"

    def in_front_of_terminal(self, window: Window) -> str | None:
        w = self.desk.win(window.id)
        return None if w is None else "nano" if any(p.name == "nano" for p in w.parts) else ""

    def cpu_seconds(self, pid: int) -> float:
        return self.desk.busy.get(pid, 0.0) * time.monotonic()
