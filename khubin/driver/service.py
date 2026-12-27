"""Answers the core: the Driver API of docs/DESIGN.md, spread over threads so that a stop never waits for anything.

    reader   the pipe from the core; `gen` and `arm` take effect right here
    act      mouse, keyboard, starting programs, waiting for the screen: one after the other
    look     pictures
    ask      questions to the accessibility system and about programs, several at a time
    watch    the person (person.py, and the Watch of the system)
    monitor  the live picture (monitor.py)

Each thread that looks at the screen has a Screen of its own.
"""
from __future__ import annotations

import math
import queue
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import TYPE_CHECKING, Any, Callable, Iterator, NamedTuple, Sequence

import numpy as np

from .. import __version__
from ..wire import Conn
from . import a11y, apps, keys, same
from .apps import Apps
from .lookout import Lookout
from .monitor import Monitor
from .mouse import Mouse
from .own import Aside, Own
from .person import Person
from .pictures import Album, Shot, jpeg, shrunk, window_at
from .settle import BETWEEN, CELL, MARKER, Settler
from .stop import Refused, Stop
from .system import NotAllowed, inside

if TYPE_CHECKING:
    from . import system
    from .system import Keyboard, Rect, Screen, System, Window

CLICKS = {"click": ("left", 1), "double": ("left", 2), "triple": ("left", 3), "right": ("right", 1), "middle": ("middle", 1)}
STALE_MATTERS = {"click", "double", "triple", "right", "middle", "drag", "aim"}
AIM_COUNTS = 0.6                # seconds after the mouse has gone to a place; later something else may have opened there
OWN_LINE = 16                   # css px; so close to the height of a click of ours it is no surprise when something changes
OWN_WORK = 36                   # css px; the same right around the place, or along the way of a drag
ONE_THING = 120                 # css px from a box to the middle of its words
OPENS_ITS_EYES = 1.0            # seconds that the watch over the person may take for that after a rest
IN_USE = 120.0                  # seconds without us after which it rests, on a system where that makes a difference
FADES_OUT = 0.6                 # seconds after a yes in which a menu that looks open may be on its way out. A Mac's took 0.4: a click went through it, to the row below
SHOWS_IT = 0.3                  # and that a program gets after it, to draw what has changed meanwhile: while a menu is open it may not (Tk on a Mac)
OPENS_A_MENU = 1.5              # seconds that a program may take to open the menu again that has closed under a question, and to draw it
CLOSES_A_MENU = 0.6             # and to look again as it did before that menu
WAY = 5                         # steps from a window into its menus that are remembered: a menu, and those that open beside it
STILL_ACTING = 0.3              # seconds that a change to another monitor waits for the end of a step that has been stopped


class Bad(ValueError):
    """The request itself makes no sense."""


class OnTheWay(NamedTuple):
    """A step with the mouse that may have opened a menu."""
    verb: str
    mods: list[str]
    x: int
    y: int
    top: int                        # what it went to: a window, a menu
    before: same.Row | None         # how that window looked before a click with the left button: such a one may do more than open a menu


class Menu(NamedTuple):
    """The menu in which the place lies that the person is being asked about."""
    way: tuple[OnTheWay, ...]
    scene: list[same.Row]           # the menus, the window they belong to and the one in front, all of them


class Looked(NamedTuple):
    """A place that the person is being asked about, as it looks while the mouse is on it."""
    place: tuple[int, int, int]     # the number of the picture, x, y
    look: same.Patch
    row: same.Row
    ours_had_keys: bool             # one of our own windows had the keyboard
    menu: Menu | None = None


class Line(threading.Thread):
    """Runs what it is given, one after the other."""

    def __init__(self, name: str, prepare: Callable[[], Any], idle: Callable[[], float | None] | None = None):
        super().__init__(name=name, daemon=True)
        self._todo: queue.SimpleQueue = queue.SimpleQueue()
        self._prepare, self._idle = prepare, idle
        self.ready = threading.Event()
        self.failure: Exception | None = None

    def do(self, work: Callable[[], None] | None) -> None:
        self._todo.put(work)

    def run(self) -> None:
        try:
            self._prepare()
        except Exception as e:
            self.failure = e
        self.ready.set()
        while not self.failure:
            due = self._idle() if self._idle else None
            try:
                work = self._todo.get(timeout=due)
            except queue.Empty:
                continue
            if work is None:
                return
            try:
                work()
            except Exception as e:                      # this thread must outlive any mistake: without it nothing moves
                traceback.print_exception(e)


class Service:
    def __init__(self, conn: Conn, here: System):
        self.conn, self.here = conn, here
        self.own, self.album, self.aside = Own(), Album(), Aside(conn.event)
        self.lookout = Lookout(here.WATCHER, self.own, self._person_event, self._layout_changed) if here.WATCHER else None
        self.stop = self.lookout.stop if self.lookout else Stop()
        here.prepare(self.aside)
        first = here.Screen()
        first.use(first.monitors()[0])                  # places can only be told from one of them
        self._use(first, self._where_they_are(first))
        self.size, self.scale = first.size(), first.where().scale
        first.close()
        self.a11y = a11y.A11y([sys.executable, "-m", here.READER])
        self.apps = Apps(here)
        self.monitor = Monitor(lambda: here.Screen(with_us=True), self.scale, self._screen_changed, self._send_frame)
        if self.lookout:
            self.person = self.watch = self.lookout
            self.person.scale = self.scale
        else:
            self.person = Person(here.Screen(), self.stop, self.own, self.scale, self._person_event)
            self.watch = here.Watch(self.person, self.own, self._layout_changed)
        self._uses: set[str] = set()                    # why somebody has to listen for the person just now
        self._use_lock = threading.Lock()
        self._rests: threading.Timer | None = None
        self.act = Line("act", self._prepare_act, self._tidy)
        self.look = Line("look", self._prepare_look)
        self.ask = ThreadPoolExecutor(4, thread_name_prefix="ask")
        self.keyboard: Keyboard | None = None
        self.settler: Settler | None = None
        self._acting = threading.Lock()

    # ---------------------------------------------------------------- threads

    def _prepare_act(self) -> None:
        here, screen = self.here, self.here.Screen()
        self.screen = screen
        self.keyboard = here.Keyboard(screen, self.stop, lambda: self.person.modifier_at)
        self.mouse = Mouse(screen, here.Hand(screen), self.stop, self.keyboard, self.own)
        self.settler = Settler(screen, self.stop, self.own, self.scale, here.cpu_seconds)
        self.settler.scale = self.scale                 # the bar may have told it in this very moment, see _event
        self._turned = 0                                # how often the AI has opened a program or gone to one
        self._started_in: int | None = None             # the picture that the AI had seen when it started a program
        # (picture, x, y) we have just gone to for a click that follows, until when that counts, and how it looked there before the mouse came
        self._aimed: tuple[tuple[int, int, int], float, same.Patch | None] | None = None
        self._seen: same.Patch | None = None            # how the place looked that was found to be the same as in the picture
        self._looked: Looked | None = None
        self._way: list[OnTheWay] = []                  # the last steps with the mouse, and the generation they belong to
        self._way_of = 0
        self._refused: tuple[int, int] | None = None     # the row where a click with a yes came to nothing
        self._touched: tuple[int, list[Rect]] = (0, [])  # a picture, and where we have clicked and dragged since then: x, y, x2, y2

    def _prepare_look(self) -> None:
        self.eye = self.here.Screen()

    def _tidy(self) -> float | None:
        return self.keyboard.tidy() if self.keyboard else None

    def _layout_changed(self) -> None:
        if self.keyboard:
            self.keyboard.layout_changed()

    def _scaled(self, scale: float) -> None:
        self.scale = self.monitor.scale = self.person.scale = scale
        if self.settler:                                # it is not there yet when the bar was quicker to start than we are
            self.settler.scale = scale

    def _in_use(self, why: str, on: bool) -> None:
        """The watch rests some time after the last reason for it has gone."""
        with self._use_lock:
            if self._rests:
                self._rests.cancel()
                self._rests = None
            if on:
                if not self._uses:
                    self.a11y.in_use(True)
                self._uses.add(why)
                self.watch.rest(False)
                return
            self._uses.discard(why)
            if not self._uses:
                self._rests = threading.Timer(IN_USE, self._rest)
                self._rests.daemon = True
                self._rests.start()

    def _rest(self) -> None:
        with self._use_lock:
            if not self._uses:                          # somebody may have begun in this very moment
                self.watch.rest(True)
                self.a11y.in_use(False)

    # ---------------------------------------------------------------- the pipe

    def run(self) -> None:
        self.a11y.start()
        for t in (self.act, self.look, self.watch, self.monitor):
            t.start()
        try:
            for m, _ in self.conn.messages():
                if "e" in m:
                    self._event(m["e"], m.get("p") or {})
                else:
                    self._request(m["id"], m["m"], m.get("p") or {})
        finally:
            self._leave()

    def _leave(self) -> None:
        """The core is gone. Whatever was going on ends, and nothing stays pressed."""
        self.stop.close()
        self.act.do(self.keyboard.close if self.keyboard else None)
        self.act.do(None)
        self.act.join(3)
        with self._use_lock:
            if self._rests:
                self._rests.cancel()
        self.watch.end()
        self.monitor.end()
        self.a11y.stop()

    def _event(self, name: str, p: dict) -> None:
        if name == "gen":
            self.stop.newer(int(p["n"]))
        elif name == "arm":
            self.person.arm(bool(p["on"]), bool(p.get("moves", True)))
            self._in_use("armed", bool(p["on"]))
        elif name == "own":
            self.own.set([int(w) for w in p.get("windows") or [] if w], [int(b) for b in p.get("bar") or [] if b], int(p.get("overlay") or 0))
            self.a11y.ignore(self.own.windows)
            if self.lookout:
                self.lookout.own_changed()
            if scale := float(p.get("scale") or 0):
                self._scaled(scale)
        elif name == "keyboard":                        # from our own ui: where that cannot be seen from outside
            window = self.own.bars[0] if p["on"] and self.own.bars else 0
            # The watch was told when the program behind came to the front, and that may have been before it had a window.
            self.own.last_front = self.here.ours_has_keyboard(window) or self.own.last_front
            if self.lookout:
                self.lookout.ours_has_keyboard(window)
        elif name == "aside_done":
            self.aside.done(int(p["n"]))
        elif name == "awake":
            self.ask.submit(self.here.stay_awake, bool(p["on"]))
            self._in_use("work", bool(p["on"]))
        elif name == "watch":
            self.person.clicks = bool(p.get("clicks"))
            self._in_use("clicks", self.person.clicks)
            self.monitor.changes(bool(p.get("changes")))
        else:
            print(f"driver: unknown event {name}", file=sys.stderr)

    def _request(self, id_: int, name: str, p: dict) -> None:
        where = {"act": self.act, "remember": self.act, "settle": self.act, "give_back": self.act, "look": self.look, "zoom": self.look}.get(name)
        method = getattr(self, "do_" + name, None)
        if method is None:
            self.conn.fail(id_, "bad", f"unknown request {name}")
            return

        def work() -> None:
            try:
                got = method(**p)
                r, data = got if isinstance(got, tuple) else (got, None)
                self.conn.answer(id_, r, data)
            except Exception as e:                      # whatever it is, whoever asked gets an answer
                self.conn.fail(id_, *_reason(e))

        if where:
            where.do(work)
        else:
            self.ask.submit(work)

    # ---------------------------------------------------------------- hello, shortcut, programs

    def do_hello(self) -> dict:
        for line in (self.act, self.look):
            line.ready.wait(10)
            if line.failure:
                raise line.failure
        return {**self.here.about(), "screen": list(self.size), "scale": self.scale, "a11y": self.a11y.available, "version": __version__}

    def do_hotkey(self, open: str) -> dict:
        try:
            combo, = keys.parse(open, self.here.COMMAND)
        except ValueError:
            raise Refused("bad", open) from None
        if wrong := self.watch.set_hotkey(combo):
            raise Refused(wrong, open)
        return {}

    def do_apps(self, query: str = "", limit: int = 5) -> dict:
        return {"apps": self.apps.find(query, limit)}

    def do_give_back(self) -> dict:
        self.own.give_back(self.screen)
        w = self.screen.describe(self.own.front(self.screen))
        return {"title": w.title, "app": w.app} if w else {}

    # ---------------------------------------------------------------- what the system lets us do

    def do_allowed(self) -> dict:
        return self.here.allowed()

    def do_allow(self, what: str) -> dict:
        if what not in ("screen", "control"):
            raise Bad(f"allow {what}?")
        self.here.allow(what)
        return {}

    def _may(self, what: str) -> None:
        if not self.here.allowed()[what]:
            raise NotAllowed(what)

    def _somebody_watches(self, gen: int) -> None:
        """Nothing is pressed while nobody would notice the hand of the person."""
        if self.watch.sees():
            return
        self._in_use("step", True)                      # nobody has said that there is work, but here it is
        self._in_use("step", False)
        until = time.monotonic() + OPENS_ITS_EYES
        while not self.watch.sees():
            if time.monotonic() > until:
                raise Refused("blind", "the person would not be noticed")
            self.stop.wait(0.005, gen)

    def _not_locked(self) -> None:
        if by := self.here.locked():
            raise Refused("locked", "the screen is locked", by=by)

    # ---------------------------------------------------------------- which monitor

    def do_where(self) -> dict:
        """Asked when our bar is opened: it belongs where the person is. While the AI is at work the monitor stays the same."""
        with closing(self.here.Screen()) as screen:
            if not self.person.armed:
                self._go_where_they_are(screen)
            return self._told(screen.where())

    def _told(self, m: system.Monitor) -> dict:
        return {"id": m.id, "x": m.x, "y": m.y, "w": m.w, "h": m.h, "scale": self.scale}

    def _where_they_are(self, screen: Screen) -> system.Monitor:
        """The monitor on which the program in front lies for the most part, or else the one with the mouse."""
        there = screen.monitors()
        if len(there) < 2:
            return there[0]
        now, front = screen.where(), screen.active()
        window = self.own.last_front if front in self.own.windows else front
        w = screen.describe(window) if window and screen.is_shown(window) and not screen.is_desktop(window) else None
        if w:
            left, top, wide, high = w.rect
            (x0, y0), (x1, y1) = now.desktop(left, top), now.desktop(left + wide, top + high)

            def on(m: system.Monitor) -> float:
                return max(0.0, min(x1, m.x + m.w) - max(x0, m.x)) * max(0.0, min(y1, m.y + m.h) - max(y0, m.y))
            if on(best := max(there, key=on)):
                return best
        x, y = now.desktop(*screen.pointer())
        return next((m for m in there if inside((m.x, m.y, m.w, m.h), x, y)), there[0])

    def _use(self, screen: Screen, m: system.Monitor) -> None:
        screen.use(m)
        if self.lookout:                                # another process
            self.lookout.use(m)

    def _go_where_they_are(self, screen: Screen) -> bool:
        """Only before a picture, so that everything between two pictures speaks of the same monitor. True when it is another one now."""
        before, now = screen.where(), self._where_they_are(screen)
        if now == before or not self._acting.acquire(timeout=STILL_ACTING):
            return False
        try:
            self._use(screen, now)
        finally:
            self._acting.release()
        if now.scale != before.scale:                   # the ui says it as well, but only when it has moved there
            self._scaled(now.scale)
        return now.id != before.id

    # ---------------------------------------------------------------- pictures

    def do_look(self, max: list[int] = (1456, 819), q: int = 80, elements: bool = True, elements_ms: int = 0, elements_max: int = 60) -> tuple[dict, bytes]:
        self._not_locked()
        self._may("screen")
        screen = self.eye
        self._go_where_they_are(screen)
        where, t0 = screen.where(), time.perf_counter()
        front = screen.describe(self.own.front(screen))
        active = {"xid": front.id, "title": front.title, "app": front.app, "pid": front.pid, "rect": list(front.rect)} if front else None
        reading = self.ask.submit(self.a11y.snapshot, active, elements_ms or self.here.NAMES_MS, elements_max) if elements else None
        picture = screen.grab()
        t1 = time.perf_counter()
        ours = screen.without(self.own, picture, self.scale)
        t2 = time.perf_counter()
        small, half = shrunk(picture, tuple(max))
        if not screen.sees_us and (drawn := screen.with_drawings(self.own)) is not None and drawn.shape == picture.shape:
            small, _ = shrunk(drawn, tuple(max))        # `half` is for comparing, and stays without them
        t3 = time.perf_counter()
        data = jpeg(small, q)
        t4 = time.perf_counter()
        k = picture.shape[1] / small.width
        p, shown = screen.pointer(), self._shown(screen)
        shot = self.album.add(k=k, size=small.size, half=half.copy(), windows=tuple((w.id, w.rect) for w in shown), where=where,
                              hidden=tuple(self._hidden([*ours, _square(p.x, p.y, round(MARKER * self.scale))])))
        place = lambda r: [round(r[0] / k), round(r[1] / k), round(r[2] / k), round(r[3] / k)]
        found = [{**e, **dict(zip("xywh", place(_on_monitor(e, where))))} for e in (reading.result() if reading else [])]
        return {"frame": shot.n, "size": list(small.size), "k": k, "where": self._told(where), "pointer": list(shot.picture(p.x, p.y)),
                "active": {"title": front.title, "app": front.app, "rect": place(front.rect)} if front else None,
                "windows": [{"title": w.title, "app": w.app, "rect": place(w.rect), "active": bool(front and w.id == front.id)} for w in shown],
                "elements": [e for e in found if not where.id or inside((0, 0, *small.size), e["x"] + e["w"] / 2, e["y"] + e["h"] / 2)],
                "ms": {"grab": _ms(t0, t1), "under": _ms(t1, t2), "shrink": _ms(t2, t3), "encode": _ms(t3, t4),
                       "elements": _ms(t0, time.perf_counter())}}, data

    def _shown(self, screen: Screen) -> list[Window]:
        """The windows of programs that can be seen, topmost first. With several monitors: those of which something lies on this one."""
        size = screen.size() if screen.where().id else None
        return [w for w in screen.windows() if w.id not in self.own.windows and screen.is_shown(w.id) and (not size or _meet(w.rect, (0, 0, *size)))]

    def _hidden(self, places: list[Rect]) -> Iterator[tuple[tuple[int, int], np.ndarray]]:
        """What our bar and our drawings cover in these places of a picture; it cannot be compared later."""
        w, h = self.eye.size()
        for x, y, rw, rh in places:
            x0, y0, x1, y1 = max(0, x) & ~1, max(0, y) & ~1, min(w, x + rw), min(h, y + rh)
            if x1 > x0 and y1 > y0:
                yield (x0 // 2, y0 // 2), self.eye.hidden(self.own, (x0, y0, x1 - x0, y1 - y0))

    def do_zoom(self, frame: int, rect: list[int], max: list[int] = (1280, 800)) -> tuple[dict, bytes]:
        """Part of the screen as it is now, without our own windows and drawings."""
        shot = self._shot(frame)
        self._same_monitor(shot, self.eye)
        x, y = round(shot.origin[0] + rect[0] * shot.k), round(shot.origin[1] + rect[1] * shot.k)
        w, h = round(rect[2] * shot.k), round(rect[3] * shot.k)
        picture = self.eye.grab()
        sh, sw = picture.shape
        x0, y0 = _within(x, 0, sw - 16), _within(y, 0, sh - 16)
        x1, y1 = _within(x + w, x0 + 16, sw), _within(y + h, y0 + 16, sh)
        if any(_meet(r, (x0, y0, x1 - x0, y1 - y0)) for r in self.own.shapes(self.eye)):
            self.eye.without(self.own, picture, self.scale)
        part = picture[y0:y1, x0:x1].copy()
        self.eye.without_drawings(self.own, picture, part, (x0, y0, x1 - x0, y1 - y0))
        small, _ = shrunk(part, tuple(max))
        new = self.album.add(k=part.shape[1] / small.width, size=small.size, origin=(x0, y0), where=shot.where)
        return {"frame": new.n, "size": list(small.size), "k": new.k, "origin": list(shot.picture(x0, y0))}, jpeg(small, 90)

    def do_stream(self, on: bool, fps: int = 10, max: list[int] = (1920, 1080), q: int = 80) -> dict:
        self.monitor.stream(on, fps, tuple(max), q)
        return {}

    def _send_frame(self, data: bytes, n: int, size: tuple[int, int]) -> None:
        self.conn.event("frame", data, n=n, size=list(size))

    def _screen_changed(self, event: str, **p: Any) -> None:
        self.conn.event(event, **p)

    def _shot(self, frame: int | None) -> Shot:
        shot = self.album.get(frame) if frame is not None else self.album.last
        if shot is None:
            raise Bad(f"unknown picture {frame}")
        return shot

    def _same_monitor(self, shot: Shot, screen: Screen) -> None:
        if shot.where.id != screen.where().id:
            raise Refused("stale", "another monitor is in use now than when the picture was taken")

    # ---------------------------------------------------------------- what is where

    def do_point(self, frame: int, x: float, y: float) -> dict:
        shot = self._shot(frame)
        px, py = shot.screen(x, y)
        found = self.a11y.at(*shot.where.desktop(px, py), 80)
        if found and "app" not in found:                # its reader does not know what we call a program
            with closing(self.here.Screen()) as screen:
                w = screen.describe(screen.client_at(px, py))
            found = {**found, "app": w.app if w else "", "window": w.title if w else ""}
        return found

    def do_focused(self) -> dict:
        over = self.here.overview_is_open()             # see _keys_go_to: the program behind it would be the wrong answer
        found = {} if over else self.a11y.focused(80)
        with closing(self.here.Screen()) as screen:
            w = None if over else screen.describe(self.own.front(screen))
        if w and w.pid and (found.get("role") == "terminal" or self.here.is_terminal(w)):
            found = {**found, "runs": self.here.in_front_of_terminal(w)}
        return {**found, "app": w.app if w else "", "window": w.title if w else "", "xid": w.id if w else 0,
                "typed": self.person.keys_in(w.id) if w else 0}

    def _person_event(self, event: str, **p: Any) -> None:
        if event == "person_click":
            shot = self.album.last
            if shot is None:
                return
            p["x"], p["y"] = shot.picture(p["x"], p["y"])
        self.conn.event(event, **p)

    # ---------------------------------------------------------------- acting

    def do_settle(self, gen: int, after: str = "click", final: bool = False, person: bool = False, limit_ms: int = 0) -> dict:
        self.stop.check(gen)
        if after not in BETWEEN:
            raise Bad(f"settle after {after}?")
        p = self.screen.pointer()
        starts = person and self.screen.on_dock(p.x, p.y)           # they have just clicked on a program there: its window may take a while
        waited = self.settler.wait(after, final, gen, person, limit_ms / 1000 or None, starts)
        if final and self._go_where_they_are(self.screen):          # the next picture is one of another monitor, which has to be at rest as well
            more = self.settler.wait("wait", True, gen)
            waited = {"settled": more["settled"], "changed": True, "ms": waited["ms"] + more["ms"]}
        return waited

    def do_remember(self, frame: int, x: float, y: float) -> dict:
        shot = self._shot(frame)
        px, py = self._on_screen(shot, x, y)
        # The person must not be asked about what the AI has not seen: a list may have moved on since the picture.
        if not self.settler.moves_at(px, py) and not self._own_work(shot, px, py) and (then := self._then(shot, px, py)):
            now = self._now(shot, px, py)
            if same.covered(then, now, self.scale) or self._moved_on(shot, then, now, px, py):
                raise Refused("stale", "something else has come there since the picture was taken")
        self._looked = Looked((shot.n, px, py), self._now(shot, px, py),
                              same.row_now(self.screen, self.own, px, py, self.scale), self.screen.active() in self.own.windows, self._menu(px, py))
        return {}

    def do_act(self, gen: int, a: dict, frame: int | None = None, speed: str = "normal", check: bool = True, aimed: bool = False) -> dict:
        with self._acting:
            return self._act(gen, a, frame, speed, check, aimed)

    def _act(self, gen: int, a: dict, frame: int | None, speed: str, check: bool, aimed: bool) -> dict:
        t0 = time.monotonic()
        self.stop.check(gen)
        self._not_locked()
        self._may("control")
        self._somebody_watches(gen)
        if speed not in ("slow", "normal", "fast"):
            raise Bad(f"speed {speed}?")
        verb = a.get("verb")
        at = None
        if verb in ("type", "key", "hold") and frame is not None and frame == self._started_in and self._not_there_yet():
            raise Refused("no_window", "the window of the program that was started has not come")       # these keys are meant for it
        if gen != self._way_of or verb not in CLICKS and verb not in ("aim", "move"):
            self._way, self._way_of = [], gen           # whatever is open now, nobody knows how to open it again
        try:
            self.settler.about_to()
            if verb in CLICKS or verb in ("aim", "move", "drag") or (verb == "scroll" and a.get("x") is not None):
                shot = self._shot(frame)
                at = shot.picture(*self._point_and_do(verb, a, shot, speed, gen, check, aimed))
            elif verb == "scroll":
                self._scroll_front(a, speed, gen)
            elif verb in ("type", "key", "hold"):
                self._use_keys(verb, a, speed, gen)
            elif verb in ("open", "focus", "url"):
                self._turned += 1
                got = self.apps.open_url(a["text"], self._at) if verb == "url" else self.apps.launch(a["text"], self._at)
                self.settler.due, self._started_in = "window" if got["window_comes"] else "", frame
            else:
                raise Bad(f"unknown action {verb}")
        finally:
            self.mouse.release()
            self.keyboard.release()
            self.settler.done()
        return {"ms": round((time.monotonic() - t0) * 1000), "at": list(at) if at else None}

    def _at(self, screen: Screen) -> tuple[int, int, int]:
        """What the person is at: the program in front, 0 when there is only the desktop, and how many keys they have pressed so far. And how often the AI has
        turned to a program: when it has gone back to this one, a program that comes late has no claim to it any more."""
        front = self.own.front(screen)
        if front and screen.is_desktop(front):
            front = 0                                   # the icons on it are a window too, but nobody is at work there
        return front, self.person.keys(), self._turned

    def _not_there_yet(self) -> bool:
        """Is the window of a program that we have started still to come?"""
        return self.settler.due == "window" and self.screen.active() == self.settler.windows[0]

    def _point_and_do(self, verb: str, a: dict, shot: Shot, speed: str, gen: int, check: bool, aimed: bool) -> tuple[int, int]:
        x, y = self._on_screen(shot, a["x"], a["y"])
        x2, y2 = self._on_screen(shot, a["x2"], a["y2"]) if verb == "drag" else (x, y)
        if self.own.is_at(self.screen, x, y) or self.own.is_at(self.screen, x2, y2):
            raise Refused("own_window", "that is a window of Khubin itself")
        for place in {(x, y), (x2, y2)}:
            self._within_reach(self.screen.top_at(*place, self.own.windows))
        if verb not in ("move", "aim"):
            self.keyboard.free(gen)                     # this may take a while, so it comes before the look at the place
        if verb in CLICKS and (looked := self._looked) and looked.place == (shot.n, x, y) and looked.menu \
                and self._until(FADES_OUT, gen, lambda: not self._menu_at(x, y)):
            self._open_again(looked, speed, gen)        # their click on our card has closed it, on every system
        if verb in CLICKS or verb == "move":
            top = self.screen.top_at(x, y, self.own.windows)
            self._way = [*self._way, OnTheWay(verb, a.get("mods") or [], x, y, top, None if verb in ("right", "move") or self._is_menu(top) else self._window_in(self.settler.first(), top))][-WAY:]
        # A button lights up below the mouse. One we have just aimed at was compared before that.
        before, self._aimed = self._aimed, None
        fresh = aimed and before and before[0] == (shot.n, x, y) and time.monotonic() < before[1]
        self._seen, came_from = before[2] if fresh else None, self.screen.pointer()
        if check and verb in STALE_MATTERS and not fresh:
            x, y = self._compare(shot, x, y, gen)
        if verb in CLICKS:
            closes, seen = self.screen.closed_by(x, y, self.scale) if verb == "click" else 0, self._seen
            self.mouse.click(x, y, *CLICKS[verb], [_modifier(m) for m in a.get("mods") or []], speed, gen, seen and (lambda: self._still(shot, seen, x, y, gen)))
            self._remember_touch(shot, x, y, x, y)
            self.settler.went(came_from.x, came_from.y, x, y)
            if closes:
                self.settler.closing(closes)
            if verb == "click" and self.screen.on_dock(x, y) or verb == "double" and self._on_files(x, y):
                self.settler.due = "perhaps"
        elif verb in ("move", "aim"):
            self.mouse.go(x, y, speed, gen)
            self.settler.went(came_from.x, came_from.y, x, y)
            self._aimed = ((shot.n, x, y), time.monotonic() + AIM_COUNTS, self._seen) if verb == "aim" else None
        elif verb == "scroll":
            self.mouse.move(x, y, speed, gen)
            self.mouse.scroll(_direction(a), int(a.get("n") or 5), speed, gen)
        else:
            with self.own.aside(self.screen, x2, y2):
                self.mouse.drag(x, y, x2, y2, speed, gen, lambda: self.settler.still(gen, x, y))
            self._remember_touch(shot, x, y, x2, y2)
        return x, y

    def _is_menu(self, top: int) -> bool:
        """Is this neither the desktop nor a window of a program?"""
        return bool(top) and not self.screen.is_desktop(top) and all(top not in (w, self.screen.frame(w)) for w in self.screen.clients())

    def _window_in(self, picture: np.ndarray, top: int) -> same.Row:
        """This window in a picture of the screen, but for what is ours. Asked before every click, so it has to be quick."""
        w, (high, wide) = self.screen.describe(top) if top else None, picture.shape
        return same.window_then(picture, w.rect if w else (0, 0, wide, high), self.settler.not_ours_to_judge(wide, high))

    def _menu_at(self, x: int, y: int) -> int:
        top = self.screen.top_at(x, y, self.own.windows)
        return top if self._is_menu(top) else 0

    def _menu(self, x: int, y: int) -> Menu | None:
        if not (top := self._menu_at(x, y)):
            return None
        way = self._way[max((i for i, step in enumerate(self._way) if not self._is_menu(step.top)), default=0):]
        return Menu(tuple(way), same.windows_now(self.screen, self.own, [*(step.top for step in way), self.own.front(self.screen), top]))

    def _open_again(self, looked: Looked, speed: str, gen: int) -> None:
        """The person has said yes to an entry of a menu, and with that click the menu has closed: a program keeps it open only as long as
        nobody clicks elsewhere. So we go once more the way on which it was opened. Their yes was for what they saw. It counts only when all of
        that is there again: the entry, the rest of the menu, the marked row below it, how many there are. After a change of any
        of it nothing is pressed."""
        self._looked = None
        self._quiet(looked, gen)
        self.stop.wait(SHOWS_IT, gen)
        way, scene = looked.menu
        # What a menu lay on is there again; a step within a menu went to something that has gone.
        first = next((i for i in reversed(range(len(way))) if way[i].verb != "move" and self.screen.top_at(way[i].x, way[i].y, self.own.windows) == way[i].top), len(way))
        places = [*((s.x, s.y) for s in way[first + 1:]), looked.place[1:]]
        blind = any(b.pixels.std() < 1 for b in scene)          # a window that hides from pictures: nobody could tell another row
        if first < len(way) and not blind and all(self._go_on(step, *place, speed, gen) for step, place in zip(way[first:], places)):
            def lies_there() -> bool:                   # the entry below the mouse is lit, so the menu knows of the mouse
                self.mouse.go(*looked.place[1:], speed, gen)
                return self._is_as(scene, way)
            t_ = time.monotonic()
            ok_ = self._until(OPENS_A_MENU, gen, lies_there)
            print('TOOK', round(time.monotonic() - t_, 2), file=sys.stderr)
            import os
            from PIL import Image
            self._dn = getattr(self, "_dn", 0) + 1
            print("SCENE", self._dn, ok_, [b.rect for b in scene], "way", [(w.verb, w.x, w.y, w.top) for w in way], "moving", int(self.settler.moving.sum()), self.settler.moving.shape, file=sys.stderr, flush=True)
            for i, b in enumerate(scene):
                n = same.place_now(self.screen, self.own, b.rect)
                print("  part", i, b.pixels.shape, int(b.hidden.sum()), int(n.hidden.sum()), (lambda yx: (len(yx[0]), [int(v) * 2 for v in (yx[1].min(), yx[1].max(), yx[0].min(), yx[0].max())] if len(yx[0]) else None))(np.nonzero(np.abs(b.pixels.astype(int) - n.pixels).max(axis=2) > 20)), file=sys.stderr, flush=True)
                for k, q in (("b", b.pixels), ("n", n.pixels)):
                    Image.fromarray(np.ascontiguousarray(q)).save(os.environ["KHUBIN_HOME"] + f"/scene{self._dn}-{i}{k}.png")
            if ok_:
                self._looked = looked
                return
        for place in reversed(places):                  # nobody has asked for this one
            if self._menu_at(*place):
                self.keyboard.press(keys.parse("escape")[0], gen)
                self._until(CLOSES_A_MENU, gen, lambda: not self._menu_at(*place))
        raise Refused("menu_gone", "the menu has closed under the question, and it could not be opened again as it was")

    def _go_on(self, step: OnTheWay, x: int, y: int, speed: str, gen: int) -> bool:
        """Do this step once more. True when a menu is then at x, y."""
        if self.own.is_at(self.screen, step.x, step.y):
            return False
        self.mouse.go(step.x, step.y, speed, gen)
        if step.before and not self._until(CLOSES_A_MENU, gen, lambda: self._looks_as_before(step)):
            return False                                # it did not only open a menu, and must not be done twice
        if step.verb != "move":
            self.mouse.click(step.x, step.y, *CLICKS[step.verb], [_modifier(m) for m in step.mods], speed, gen)
        return self._until(OPENS_A_MENU, gen, lambda: self._menu_at(x, y))

    def _looks_as_before(self, step: OnTheWay) -> bool:
        now = self._window_in(self.screen.grab(), step.top)
        return now.rect == step.before.rect and same.unchanged(step.before, now, self.scale, [(step.x, step.y)], self.settler.moving, CELL)

    def _is_as(self, before: list[same.Row], way: Sequence[OnTheWay]) -> bool:
        pressed = [(step.x, step.y) for step in way]
        return all(same.unchanged(b, same.place_now(self.screen, self.own, b.rect), self.scale, pressed, self.settler.moving, CELL) for b in before)

    def _until(self, seconds: float, gen: int, what: Callable[[], Any]) -> bool:
        until = time.monotonic() + seconds
        while not what():
            if time.monotonic() > until:
                return False
            self.stop.wait(0.03, gen)
        return True

    def _compare(self, shot: Shot, x: int, y: int, gen: int) -> tuple[int, int]:
        """Refuse when something else is there now than in the picture. It may also look as it did when the person was asked
        about it, with the mouse on the button. A program that is just drawing itself anew gets a moment to finish. What moves
        all the time, as in a game, is followed. Returns the place to click."""
        looked, self._looked = self._looked, None
        if looked and looked.place != (shot.n, x, y):
            looked = None
        scale, moves = self.scale, not looked and self.settler.moves_at(x, y)
        since, self._seen = self._touches(shot), None
        if not since and not looked and self._reacts_late(shot, x, y):
            raise Refused("stale", "what was clicked last has only reacted since the picture was taken")
        ours = self._own_work(shot, x, y)
        how = {"restless": ours, "line": not moves and all(abs(y - other) > OWN_LINE * scale for t in since for other in (t[1], t[3]))}
        then = self._then(shot, x, y)
        if then is None:
            if shot.half is None:
                return x, y                             # nothing is known any more of a picture that old
            raise Refused("stale", "the screen has another size now")
        if looked and self._another_row(shot, x, y, looked, gen):
            raise Refused("stale", "another row of the list is there now than when the person was asked")

        def differs(before: same.Patch) -> bool:
            return same.differs(before, now, scale, **how) or how["line"] and not ours and self._moved_on(shot, before, now, x, y)
        for _ in range(12 if looked else 4):            # the card and its ring may still be fading away
            now = self._now(shot, x, y)
            if not differs(then) or looked and not differs(looked.look):
                self._seen = None if moves else now
                return x, y
            if moves and (there := self._follow(shot, x, y)):
                return there
            self.stop.wait(0.04, gen)
        if self._known(shot, x, y, now) or moves and not same.differs(then, now, scale, restless=True):
            self._seen = None if moves else now
            return x, y
        raise Refused("stale", "the screen has changed there since the picture was taken", empty=not same.has_something(then, scale))

    def _still(self, shot: Shot, seen: same.Patch, x: int, y: int, gen: int) -> None:
        """The last look, with the mouse on the place and the button about to go down. A program that draws itself anew may finish."""
        for _ in range(3):
            now = self._now(shot, x, y)
            if not same.covered(seen, now, self.scale) and not self._moved_on(shot, seen, now, x, y):
                return
            self.stop.wait(0.03, gen)
        raise Refused("stale", "something else has come below the mouse")

    def _moved_on(self, shot: Shot, before: same.Patch, now: same.Patch, x: int, y: int) -> bool:
        def whole() -> tuple:
            return same.column(self.screen, shot, x, y, self.scale, self._window(shot, x, y))
        return shot.half is not None and same.moved_on(before, now, whole, self.scale, worked=bool(self._touches(shot)))

    def _now(self, shot: Shot, x: int, y: int) -> same.Patch:
        return self._only_its_line(shot, same.now(self.screen, self.own, x, y, self.scale), x, y)

    def _then(self, shot: Shot, x: int, y: int) -> same.Patch | None:
        then = same.then(self.screen, shot, x, y, self.scale)
        return then and self._only_its_line(shot, then, x, y)

    def _only_its_line(self, shot: Shot, patch: same.Patch, x: int, y: int) -> same.Patch:
        """What belongs to another window, and what never rests, says nothing about the line of a button."""
        same.leave_out(self.screen, patch, x, y, self.scale, self._window(shot, x, y), self.settler.moving, CELL)
        return patch

    def _window(self, shot: Shot, x: int, y: int) -> Rect | None:
        """Where the window was that this place belongs to."""
        at = shot.window_at(x, y)
        return next((r for w, r in shot.windows if w == at), None)

    def _touches(self, shot: Shot) -> list[Rect]:
        return self._touched[1] if self._touched[0] == shot.n else []

    def _own_work(self, shot: Shot, x: int, y: int) -> bool:
        """Where we have been since the picture we have changed something ourselves: 3 pieces, 2 pieces, a line that we have drawn."""
        return any(_way_to(x, y, *t) < OWN_WORK * self.scale for t in self._touches(shot))

    def _follow(self, shot: Shot, x: int, y: int) -> tuple[int, int] | None:
        """Where is the thing now that was moving here when the picture was taken?"""
        there = same.where_now(self.screen, self.own, shot, x, y, self.scale)
        if there and not self.own.is_at(self.screen, *there) and self.screen.top_at(*there) == self.screen.top_at(x, y):
            return there
        return None

    def _another_row(self, shot: Shot, x: int, y: int, looked: Looked, gen: int) -> bool:
        """The question was open for a while. Is this still the row that it was about? It may look as it did then, with the
        mouse on the button, or as in the AI's picture. Only a second try forgives a running clock."""
        self._quiet(looked, gen)
        again, self._refused = self._refused, None
        most = same.CLOCK if again and abs(again[0] - x) + abs(again[1] - y) < 24 * self.scale else same.ANOTHER
        until = time.monotonic() + 0.5
        while True:
            now = same.row_now(self.screen, self.own, x, y, self.scale)
            if same.new_in_row(now, [looked.row, same.row_then(shot, now.rect)], self.scale) <= most:
                return False
            if time.monotonic() > until:
                self._refused = (x, y)
                return True
            self.stop.wait(0.04, gen)

    def _quiet(self, looked: Looked, gen: int) -> None:
        until = time.monotonic() + 2.0                  # the hand that has said yes goes back to its place; a pushed mouse misses
        while time.monotonic() - self.person.moved_at < 0.15 and time.monotonic() < until:
            self.stop.wait(0.02, gen)
        if not looked.ours_had_keys:
            self.own.give_back(self.screen)             # without the keyboard a program looks different

    def _remember_touch(self, shot: Shot, x: int, y: int, x2: int, y2: int) -> None:
        n, places = self._touched
        self._touched = shot.n, [*(places if n == shot.n else []), (x, y, x2, y2)]

    def _reacts_late(self, shot: Shot, x: int, y: int) -> bool:
        """Has the place of the last click changed only after this picture, and is the next click meant for the same thing?
        The AI saw a box that was still empty, and would now take the tick out again."""
        last = self._touched[1][-1][2:] if self._touched[1] else None
        if last is None or abs(y - last[1]) > OWN_LINE * self.scale or abs(x - last[0]) > ONE_THING * self.scale:
            return False
        then = same.then(self.screen, shot, *last, self.scale)
        return then is not None and same.differs(then, same.now(self.screen, self.own, *last, self.scale), self.scale, self.settler.moves_at(*last), line=False)

    def _known(self, shot: Shot, x: int, y: int, now: same.Patch) -> bool:
        """Is another window in front now, which the AI has brought forward, and does this place look as in the last picture
        in which that window could be seen here?"""
        window = window_at([(w.id, w.rect) for w in self._shown(self.screen)], x, y)
        if not window or window == shot.window_at(x, y):
            return False
        old = next((s for s in self.album.before(shot) if s.window_at(x, y) == window), None)
        then = same.then(self.screen, old, x, y, self.scale) if old else None
        return then is not None and same.has_something(then, self.scale) and not same.differs(then, now, self.scale)

    def _on_files(self, x: int, y: int) -> bool:
        w = self.screen.describe(self.screen.client_at(x, y))
        return bool(w and self.here.is_files(w))

    def _on_screen(self, shot: Shot, x: float, y: float) -> tuple[int, int]:
        if not (-1 <= x <= shot.size[0] + 1 and -1 <= y <= shot.size[1] + 1):
            raise Refused("off_screen", f"{x} {y} is outside the picture ({shot.size[0]}x{shot.size[1]})")
        self._same_monitor(shot, self.screen)
        w, h = self.screen.size()
        px, py = shot.screen(x, y)
        return _within(px, 0, w - 1), _within(py, 0, h - 1)

    def _within_reach(self, window: int) -> None:
        if window and not self.screen.reachable(window):
            raise Refused("out_of_reach", "that program runs with more rights than we have")

    def _scroll_front(self, a: dict, speed: str, gen: int) -> None:
        """No place given: scroll the program in front, where the pointer is if it is over it, else in its middle."""
        w = self.screen.describe(self.own.front(self.screen))
        p = self.screen.pointer()
        if w:
            self._within_reach(w.id)
            x, y, ww, wh = w.rect
            if not inside(w.rect, p.x, p.y) or self.screen.top_at(p.x, p.y) in self.own.windows:
                self.mouse.move(x + ww // 2, y + wh // 2, speed, gen)
        self.mouse.scroll(_direction(a), int(a.get("n") or 5), speed, gen)

    def _keys_go_to(self) -> int:
        """The window that gets what is typed now, 0 for the desktop itself. The overview takes every key, although the window
        that had the keyboard before is still called the active one until the first letter is there."""
        return 0 if self.here.overview_is_open() else self.screen.active()

    def _use_keys(self, verb: str, a: dict, speed: str, gen: int) -> None:
        self.own.give_back(self.screen)
        front = self._keys_go_to()
        if front in self.own.windows and not (verb == "key" and all(map(self.here.keeps, keys.parse(a["text"], self.here.COMMAND)))):
            raise Refused("own_window", "only a window of Khubin itself has the keyboard")      # there is no other to give it back to
        self._within_reach(front)

        def same_place() -> None:
            if self.screen.active() != front and self._keys_go_to() != front:
                raise Refused("stale", "another window has the keyboard now")

        if verb == "type":
            self.keyboard.type(a["text"], speed, gen, front, same_place, self._not_in_our_bar(front))
            return
        combos = keys.parse(a["text"], self.here.COMMAND)
        self.keyboard.free(gen)
        same_place()
        if verb == "hold":
            with self.keyboard.hold(combos[0], gen, check=self._not_in_our_bar(front)):
                self.stop.wait(int(a.get("n") or 500) / 1000, gen)
            return
        for i in range(max(1, int(a.get("n") or 1))):
            if i:
                self.stop.wait(0.012 if speed != "slow" else 0.06, gen)
            for combo in combos:
                self.keyboard.press(combo, gen, self._not_in_our_bar(front))
        pressed = {(c.mods, c.key) for c in combos}
        self.settler.go = "window" if pressed & self.here.CLOSES_WINDOW else "perhaps" if pressed & self.here.MAY_CLOSE_WINDOW else ""

    def _not_in_our_bar(self, front: int) -> Callable[[], None] | None:
        """What to ask before every stroke for a program: the person may call our bar in the middle of a word."""
        def check() -> None:
            if self.own.have_keyboard(self.screen):
                raise Refused("stale", "the person has called our bar")

        return check if front and front not in self.own.windows else None       # else it is for the desktop, whoever has the keyboard


# ------------------------------------------------------------------ small things


def _reason(e: Exception) -> tuple:
    """(code, text, details) for the core."""
    if isinstance(e, Refused):
        return e.code, str(e), e.details
    if isinstance(e, (Bad, keys.BadKey)):
        return "bad", str(e)
    if isinstance(e, NotAllowed):
        return "not_allowed", str(e), {"what": e.what}
    if isinstance(e, apps.NoApp):
        return "no_app", str(e), {"suggestions": getattr(e, "suggestions", [])}
    traceback.print_exception(e)
    return ("bad", str(e)) if isinstance(e, TypeError) else ("error", repr(e))        # wrong arguments, but perhaps a mistake of ours: it is in the log


def _ms(a: float, b: float) -> float:
    return round((b - a) * 1000, 1)


def _way_to(x: int, y: int, x0: int, y0: int, x1: int, y1: int) -> float:
    """How far a point is from the line between two others."""
    dx, dy = x1 - x0, y1 - y0
    along = min(1.0, max(0.0, ((x - x0) * dx + (y - y0) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(x - x0 - along * dx, y - y0 - along * dy)


def _square(x: int, y: int, reach: int) -> Rect:
    return x - reach, y - reach, 2 * reach, 2 * reach


def _meet(a: Rect, b: Rect) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _on_monitor(e: dict, m: system.Monitor) -> tuple[float, float, float, float]:
    """The place of something that the reader has found, in px of this monitor."""
    return (e["x"] - m.x) * m.density, (e["y"] - m.y) * m.density, e["w"] * m.density, e["h"] * m.density


def _within(v: int, low: int, high: int) -> int:
    return min(high, max(low, v))


def _modifier(name: str) -> str:
    return {"ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "super": "Super_L"}.get(name) or name


def _direction(a: dict) -> str:
    if a.get("direction") not in ("up", "down", "left", "right"):
        raise Bad(f"scroll {a.get('direction')}?")
    return a["direction"]
