"""Answers the core: the Driver API of docs/DESIGN.md, spread over threads so that a stop never waits for anything.

    reader   the pipe from the core; `gen` and `arm` take effect right here
    act      mouse, keyboard, starting programs, waiting for the screen: one after the other
    look     pictures
    ask      questions to the accessibility system and about programs, several at a time
    watch    the person (watch.py)
    monitor  the live picture (monitor.py)

Each thread that talks to the X server has a connection of its own.
"""
from __future__ import annotations

import math
import queue
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Iterator, NamedTuple

import numpy as np

from .. import __version__
from ..wire import Conn
from . import a11y, apps, keys, same, terminals, windows, x11
from .capture import Album, Camera, Shot, jpeg, shrunk, window_at
from .keyboard import Keyboard
from .ledger import Ledger
from .lock import Awake, Lock, overview_is_open
from .monitor import Monitor
from .mouse import Mouse
from .settle import BETWEEN, CELL, MARKER, Settler
from .stop import Refused, Stop
from .watch import Watcher
from .windows import Own
from .x11 import Display

CLICKS = {"click": ("left", 1), "double": ("left", 2), "triple": ("left", 3), "right": ("right", 1), "middle": ("middle", 1)}
# After these a window goes, or another comes to the front, in the program's own time; after the others perhaps.
WINDOW_KEYS = {(("Alt_L",), "F4"), (("Alt_L",), "Tab"), (("Control_L",), "q")}
PERHAPS_WINDOW_KEYS = {*((("Control_L",), k) for k in "wnosp"), *((("Control_L", "Shift_L"), k) for k in "nsp")}
FILES = re.compile(r"\b(?:nautilus|nemo|thunar|pcmanfm|dolphin|caja|ding|gjs|desktop icons)\b", re.I)          # ding draws the icons on Ubuntu's desktop
STALE_MATTERS = {"click", "double", "triple", "right", "middle", "drag", "aim"}
AIM_COUNTS = 0.6                # seconds after the mouse has gone to a place; later something else may have opened there
OWN_LINE = 16                   # css px; so close to the height of a click of ours it is no surprise when something changes
OWN_WORK = 36                   # css px; the same right around the place, or along the way of a drag
ONE_THING = 120                 # css px from a box to the middle of its words


class Bad(ValueError):
    """The request itself makes no sense."""


class Looked(NamedTuple):
    """A place that the person is being asked about, as it looks while the mouse is on it."""
    place: tuple[int, int, int]     # the number of the picture, x, y
    look: same.Patch
    row: same.Row
    ours_had_keys: bool             # one of our own windows had the keyboard


class Hand(threading.Thread):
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
    def __init__(self, conn: Conn):
        self.conn = conn
        self.stop, self.ledger, self.own, self.album = Stop(), Ledger(), Own(), Album()
        first = Display()
        self.size, self.scale = first.size(), scale_of(first)
        self.wm = window_manager(first)
        first.close()
        self.a11y = a11y.A11y()
        self.lock, self.awake = Lock(), Awake()
        self.monitor = Monitor(self.scale, self._screen_changed, self._send_frame)
        self.watcher = Watcher(self.ledger, self.stop, self.own, self.scale, self._person_event, self._layout_changed)
        self.act = Hand("act", self._prepare_act, self._tidy)
        self.look = Hand("look", self._prepare_look)
        self.ask = ThreadPoolExecutor(4, thread_name_prefix="ask")
        self.keyboard: Keyboard | None = None
        self.settler: Settler | None = None

    # ---------------------------------------------------------------- threads

    def _prepare_act(self) -> None:
        d = self.d = Display()
        self.keyboard = Keyboard(d, self.ledger, self.stop, lambda: self.watcher.modifier_at)
        self.mouse = Mouse(d, self.ledger, self.stop, self.keyboard, self.own)
        self.act_camera = Camera(d)
        self.settler = Settler(self.act_camera, self.stop, self.own, self.scale)
        self.settler.scale = self.scale                 # the bar may have told it in this very moment, see _event
        self._started_in: int | None = None             # the picture that the AI had seen when it started a program
        # (picture, x, y) we have just gone to for a click that follows, until when that counts, and how it looked there before the mouse came
        self._aimed: tuple[tuple[int, int, int], float, same.Patch | None] | None = None
        self._seen: same.Patch | None = None            # how the place looked that was found to be the same as in the picture
        self._looked: Looked | None = None
        self._refused: tuple[int, int] | None = None     # the row where a click with a yes came to nothing
        self._touched: tuple[int, list[windows.Rect]] = (0, [])     # a picture, and where we have clicked and dragged since then: x, y, x2, y2

    def _prepare_look(self) -> None:
        self.camera = Camera()

    def _tidy(self) -> float | None:
        return self.keyboard.tidy() if self.keyboard else None

    def _layout_changed(self) -> None:
        if self.keyboard:
            self.keyboard.layout_changed()

    # ---------------------------------------------------------------- the pipe

    def run(self) -> None:
        self.a11y.start()
        for t in (self.act, self.look, self.watcher, self.monitor):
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
        self.watcher.end()
        self.monitor.end()
        self.a11y.stop()

    def _event(self, name: str, p: dict) -> None:
        if name == "gen":
            self.stop.newer(int(p["n"]))
        elif name == "arm":
            self.watcher.arm(bool(p["on"]), bool(p.get("moves", True)))
        elif name == "own":
            self.own.set([int(w) for w in p.get("windows") or [] if w], [int(b) for b in p.get("bar") or [] if b], int(p.get("overlay") or 0))
            self.a11y.ignore(self.own.windows)
            if scale := float(p.get("scale") or 0):
                self.scale = self.monitor.scale = self.watcher.scale = scale
                if self.settler:                        # it is not there yet when the bar was quicker to start than we are
                    self.settler.scale = scale
        elif name == "awake":
            self.ask.submit(self.awake.set, bool(p["on"]))
        elif name == "watch":
            self.watcher.clicks = bool(p.get("clicks"))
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
        for hand in (self.act, self.look):
            hand.ready.wait(10)
            if hand.failure:
                raise hand.failure
        return {"screen": list(self.size), "scale": self.scale, "wm": self.wm, "a11y": self.a11y.available,
                "layouts": layouts(), "version": __version__}

    def do_hotkey(self, open: str) -> dict:
        if wrong := self.watcher.set_hotkey(open):
            raise Refused(wrong, open)
        return {}

    def do_apps(self, query: str = "", limit: int = 5) -> dict:
        return {"apps": apps.find(query, limit)}

    def do_give_back(self) -> dict:
        self.own.give_back(self.d)
        w = windows.describe(self.d, self.own.front(self.d))
        return {"title": w.title, "app": w.app} if w else {}

    # ---------------------------------------------------------------- pictures

    def do_look(self, max: list[int] = (1456, 819), q: int = 80, elements: bool = True, elements_ms: int = 140, elements_max: int = 60) -> tuple[dict, bytes]:
        self._not_locked()
        t0, d = time.perf_counter(), self.camera.d
        front = windows.describe(d, self.own.front(d))
        active = {"xid": front.xid, "title": front.title, "app": front.app, "pid": front.pid, "rect": list(front.rect)} if front else None
        reading = self.ask.submit(self.a11y.snapshot, active, elements_ms, elements_max) if elements else None
        screen = self.camera.grab()
        t1 = time.perf_counter()
        ours = self.camera.without(self.own, screen, self.scale)
        t2 = time.perf_counter()
        picture, half = shrunk(screen, tuple(max))
        t3 = time.perf_counter()
        data = jpeg(picture, q)
        t4 = time.perf_counter()
        k = screen.shape[1] / picture.width
        p, shown = d.pointer(), self._shown(d)
        shot = self.album.add(k=k, size=picture.size, half=half.copy(), windows=tuple((w.xid, w.rect) for w in shown),
                              hidden=tuple(self._hidden([*ours, _square(p.x, p.y, round(MARKER * self.scale))])))
        place = lambda r: [round(r[0] / k), round(r[1] / k), round(r[2] / k), round(r[3] / k)]
        found = reading.result() if reading else []
        return {"frame": shot.n, "size": list(picture.size), "k": k, "pointer": list(shot.picture(p.x, p.y)),
                "active": {"title": front.title, "app": front.app, "rect": place(front.rect)} if front else None,
                "windows": [{"title": w.title, "app": w.app, "rect": place(w.rect), "active": bool(front and w.xid == front.xid)} for w in shown],
                "elements": [{**e, "x": round(e["x"] / k), "y": round(e["y"] / k), "w": round(e["w"] / k), "h": round(e["h"] / k)} for e in found],
                "ms": {"grab": _ms(t0, t1), "under": _ms(t1, t2), "shrink": _ms(t2, t3), "encode": _ms(t3, t4),
                       "elements": _ms(t0, time.perf_counter())}}, data

    def _shown(self, d: Display) -> list[windows.Window]:
        """The windows of programs that can be seen, topmost first."""
        return [w for w in windows.windows(d) if w.xid not in self.own.windows and windows.is_shown(d, w.xid)]

    def _hidden(self, places: list[windows.Rect]) -> Iterator[tuple[tuple[int, int], np.ndarray]]:
        """What our bar and our drawings cover in these places of a picture; it cannot be compared later."""
        w, h = self.camera.d.size()
        for x, y, rw, rh in places:
            x0, y0, x1, y1 = max(0, x) & ~1, max(0, y) & ~1, min(w, x + rw), min(h, y + rh)
            if x1 > x0 and y1 > y0:
                yield (x0 // 2, y0 // 2), self.camera.hidden(self.own, (x0, y0, x1 - x0, y1 - y0))

    def do_zoom(self, frame: int, rect: list[int], max: list[int] = (1280, 800)) -> tuple[dict, bytes]:
        """Part of the screen as it is now, without our own windows and drawings."""
        shot = self._shot(frame)
        x, y = round(shot.origin[0] + rect[0] * shot.k), round(shot.origin[1] + rect[1] * shot.k)
        w, h = round(rect[2] * shot.k), round(rect[3] * shot.k)
        screen = self.camera.grab()
        sh, sw = screen.shape
        x0, y0 = _within(x, 0, sw - 16), _within(y, 0, sh - 16)
        x1, y1 = _within(x + w, x0 + 16, sw), _within(y + h, y0 + 16, sh)
        if any(bx < x1 and x0 < bx + bw and by < y1 and y0 < by + bh for bx, by, bw, bh in self.own.shapes(self.camera.d)):
            self.camera.without(self.own, screen, self.scale)
        part = screen[y0:y1, x0:x1].copy()
        self.camera.without_drawings(self.own, screen, part, (x0, y0, x1 - x0, y1 - y0))
        picture, _ = shrunk(part, tuple(max))
        new = self.album.add(k=part.shape[1] / picture.width, size=picture.size, origin=(x0, y0))
        return {"frame": new.n, "size": list(picture.size), "k": new.k, "origin": list(shot.picture(x0, y0))}, jpeg(picture, 90)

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

    # ---------------------------------------------------------------- what is where

    def do_point(self, frame: int, x: float, y: float) -> dict:
        px, py = self._shot(frame).screen(x, y)
        return self.a11y.at(px, py, 80)

    def do_focused(self) -> dict:
        over = overview_is_open()                       # see _keys_go_to: the program behind it would be the wrong answer
        found = {} if over else self.a11y.focused(80)
        d = Display()
        try:
            w = None if over else windows.describe(d, self.own.front(d))
        finally:
            d.close()
        if w and w.pid and (found.get("role") == "terminal" or terminals.LOOKS.search(f"{w.cls} {w.instance}")):
            found = {**found, "runs": terminals.in_front(w.pid)}
        return {**found, "app": w.app if w else "", "window": w.title if w else "", "xid": w.xid if w else 0,
                "typed": self.watcher.typed.get(w.xid, 0) if w else 0}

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
        p = self.d.pointer()
        starts = person and windows.on_dock(self.d, p.x, p.y)       # they have just clicked on a program there: its window may take a while
        return self.settler.wait(after, final, gen, person, limit_ms / 1000 or None, starts)

    def _not_locked(self) -> None:
        if self.lock.is_on():
            raise Refused("locked", "the screen is locked")

    def do_remember(self, frame: int, x: float, y: float) -> dict:
        shot = self._shot(frame)
        px, py = self._on_screen(shot, x, y)
        # The person must not be asked about what the AI has not seen: a list may have moved on since the picture.
        if not self.settler.moves_at(px, py) and not self._own_work(shot, px, py) and (then := self._then(shot, px, py)):
            now = self._now(shot, px, py)
            if same.covered(then, now, self.scale) or self._moved_on(shot, then, now, px, py):
                raise Refused("stale", "something else has come there since the picture was taken")
        self._looked = Looked((shot.n, px, py), self._now(shot, px, py),
                              same.row_now(self.act_camera, self.own, px, py, self.scale), windows.active(self.d) in self.own.windows)
        return {}

    def do_act(self, gen: int, a: dict, frame: int | None = None, speed: str = "normal", check: bool = True, aimed: bool = False) -> dict:
        t0 = time.monotonic()
        self.stop.check(gen)
        self._not_locked()
        if speed not in ("slow", "normal", "fast"):
            raise Bad(f"speed {speed}?")
        verb = a.get("verb")
        at = None
        if verb in ("type", "key", "hold") and frame is not None and frame == self._started_in and self._not_there_yet():
            raise Refused("no_window", "the window of the program that was started has not come")       # these keys are meant for it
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
                got = apps.open_url(a["text"], self._at) if verb == "url" else apps.launch(a["text"], self._at)
                self.settler.due, self._started_in = "window" if got["window_comes"] else "", frame
            else:
                raise Bad(f"unknown action {verb}")
        finally:
            self.mouse.release()
            self.keyboard.release()
            self.settler.done()
        return {"ms": round((time.monotonic() - t0) * 1000), "at": list(at) if at else None}

    def _at(self, d: Display) -> tuple[int, int]:
        """What the person is at: the program in front, 0 when there is only the desktop, and how many keys they have pressed so far."""
        front = self.own.front(d)
        if front and d.atom("_NET_WM_WINDOW_TYPE_DESKTOP") in d.numbers(front, "_NET_WM_WINDOW_TYPE"):
            front = 0                                   # the icons on it are a window too, but nobody is at work there
        return front, sum(self.watcher.typed.values())

    def _not_there_yet(self) -> bool:
        """Is the window of a program that we have started still to come?"""
        return self.settler.due == "window" and windows.active(self.d) == self.settler.windows[0]

    def _point_and_do(self, verb: str, a: dict, shot: Shot, speed: str, gen: int, check: bool, aimed: bool) -> tuple[int, int]:
        x, y = self._on_screen(shot, a["x"], a["y"])
        x2, y2 = self._on_screen(shot, a["x2"], a["y2"]) if verb == "drag" else (x, y)
        if self.own.is_at(self.d, x, y) or self.own.is_at(self.d, x2, y2):
            raise Refused("own_window", "that is a window of Tandem itself")
        if verb not in ("move", "aim"):
            self.keyboard.free(gen)                     # this may take a while, so it comes before the look at the place
        # A button lights up below the mouse. One we have just aimed at was compared before that.
        before, self._aimed = self._aimed, None
        fresh = aimed and before and before[0] == (shot.n, x, y) and time.monotonic() < before[1]
        self._seen, came_from = before[2] if fresh else None, self.d.pointer()
        if check and verb in STALE_MATTERS and not fresh:
            x, y = self._compare(shot, x, y, gen)
        if verb in CLICKS:
            closes, seen = windows.closed_by(self.d, x, y, self.scale) if verb == "click" else 0, self._seen
            self.mouse.click(x, y, *CLICKS[verb], [_modifier(m) for m in a.get("mods") or []], speed, gen, seen and (lambda: self._still(shot, seen, x, y, gen)))
            self._remember_touch(shot, x, y, x, y)
            self.settler.went(came_from.x, came_from.y, x, y)
            if closes:
                self.settler.closing(closes)
            if verb == "click" and windows.on_dock(self.d, x, y) or verb == "double" and self._on_files(x, y):
                self.settler.due = "perhaps"
        elif verb in ("move", "aim"):
            self.mouse.go(x, y, speed, gen)
            self.settler.went(came_from.x, came_from.y, x, y)
            self._aimed = ((shot.n, x, y), time.monotonic() + AIM_COUNTS, self._seen) if verb == "aim" else None
        elif verb == "scroll":
            self.mouse.move(x, y, speed, gen)
            self.mouse.scroll(_direction(a), int(a.get("n") or 5), speed, gen)
        else:
            with self.own.aside(self.d, x2, y2):
                self.mouse.drag(x, y, x2, y2, speed, gen, lambda: self.settler.still(gen, x, y))
            self._remember_touch(shot, x, y, x2, y2)
        return x, y

    def _compare(self, shot: Shot, x: int, y: int, gen: int) -> tuple[int, int]:
        """Refuse when something else is there now than in the picture. It may also look as it did when the person was asked
        about it, with the mouse on the button. A program that is just drawing itself anew gets a moment to finish. What moves
        all the time, as in a game, is followed. Returns the place to click."""
        looked, self._looked = self._looked, None
        if looked and looked.place != (shot.n, x, y):
            looked = None
        camera, scale, moves = self.act_camera, self.scale, not looked and self.settler.moves_at(x, y)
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
            return same.column(self.act_camera, shot, x, y, self.scale, self._window(shot, x, y))
        return shot.half is not None and same.moved_on(before, now, whole, self.scale, worked=bool(self._touches(shot)))

    def _now(self, shot: Shot, x: int, y: int) -> same.Patch:
        return self._only_its_line(shot, same.now(self.act_camera, self.own, x, y, self.scale), x, y)

    def _then(self, shot: Shot, x: int, y: int) -> same.Patch | None:
        then = same.then(self.act_camera, shot, x, y, self.scale)
        return then and self._only_its_line(shot, then, x, y)

    def _only_its_line(self, shot: Shot, patch: same.Patch, x: int, y: int) -> same.Patch:
        """What belongs to another window, and what never rests, says nothing about the line of a button."""
        same.leave_out(self.act_camera, patch, x, y, self.scale, self._window(shot, x, y), self.settler.moving, CELL)
        return patch

    def _window(self, shot: Shot, x: int, y: int) -> windows.Rect | None:
        """Where the window was that this place belongs to."""
        at = shot.window_at(x, y)
        return next((r for w, r in shot.windows if w == at), None)

    def _touches(self, shot: Shot) -> list[windows.Rect]:
        return self._touched[1] if self._touched[0] == shot.n else []

    def _own_work(self, shot: Shot, x: int, y: int) -> bool:
        """Where we have been since the picture we have changed something ourselves: 3 pieces, 2 pieces, a line that we have drawn."""
        return any(_way_to(x, y, *t) < OWN_WORK * self.scale for t in self._touches(shot))

    def _follow(self, shot: Shot, x: int, y: int) -> tuple[int, int] | None:
        """Where is the thing now that was moving here when the picture was taken?"""
        there = same.where_now(self.act_camera, self.own, shot, x, y, self.scale)
        if there and not self.own.is_at(self.d, *there) and windows.top_at(self.d, *there) == windows.top_at(self.d, x, y):
            return there
        return None

    def _another_row(self, shot: Shot, x: int, y: int, looked: Looked, gen: int) -> bool:
        """The question was open for a while. Is this still the row that it was about? It may look as it did then, with the
        mouse on the button, or as in the AI's picture. Only a second try forgives a running clock."""
        until = time.monotonic() + 2.0                  # the hand that has said yes goes back to its place; a pushed mouse misses
        while time.monotonic() - self.watcher.moved_at < 0.15 and time.monotonic() < until:
            self.stop.wait(0.02, gen)
        if not looked.ours_had_keys:
            self.own.give_back(self.d)                  # without the keyboard a program looks different
        again, self._refused = self._refused, None
        most = same.CLOCK if again and abs(again[0] - x) + abs(again[1] - y) < 24 * self.scale else same.ANOTHER
        until = time.monotonic() + 0.5
        while True:
            now = same.row_now(self.act_camera, self.own, x, y, self.scale)
            if same.new_in_row(now, [looked.row, same.row_then(shot, now.rect)], self.scale) <= most:
                return False
            if time.monotonic() > until:
                self._refused = (x, y)
                return True
            self.stop.wait(0.04, gen)

    def _remember_touch(self, shot: Shot, x: int, y: int, x2: int, y2: int) -> None:
        n, places = self._touched
        self._touched = shot.n, [*(places if n == shot.n else []), (x, y, x2, y2)]

    def _reacts_late(self, shot: Shot, x: int, y: int) -> bool:
        """Has the place of the last click changed only after this picture, and is the next click meant for the same thing?
        The AI saw a box that was still empty, and would now take the tick out again."""
        last = self._touched[1][-1][2:] if self._touched[1] else None
        if last is None or abs(y - last[1]) > OWN_LINE * self.scale or abs(x - last[0]) > ONE_THING * self.scale:
            return False
        then = same.then(self.act_camera, shot, *last, self.scale)
        return then is not None and same.differs(then, same.now(self.act_camera, self.own, *last, self.scale), self.scale, self.settler.moves_at(*last), line=False)

    def _known(self, shot: Shot, x: int, y: int, now: same.Patch) -> bool:
        """Is another window in front now, which the AI has brought forward, and does this place look as in the last picture
        in which that window could be seen here?"""
        window = window_at([(w.xid, w.rect) for w in self._shown(self.d)], x, y)
        if not window or window == shot.window_at(x, y):
            return False
        old = next((s for s in self.album.before(shot) if s.window_at(x, y) == window), None)
        then = same.then(self.act_camera, old, x, y, self.scale) if old else None
        return then is not None and same.has_something(then, self.scale) and not same.differs(then, now, self.scale)

    def _on_files(self, x: int, y: int) -> bool:
        w = windows.describe(self.d, windows.client_in(self.d, windows.top_at(self.d, x, y), x, y))
        return bool(w and FILES.search(f"{w.instance} {w.cls} {w.title}"))

    def _on_screen(self, shot: Shot, x: float, y: float) -> tuple[int, int]:
        if not (-1 <= x <= shot.size[0] + 1 and -1 <= y <= shot.size[1] + 1):
            raise Refused("off_screen", f"{x} {y} is outside the picture ({shot.size[0]}x{shot.size[1]})")
        w, h = self.d.size()
        px, py = shot.screen(x, y)
        return _within(px, 0, w - 1), _within(py, 0, h - 1)

    def _scroll_front(self, a: dict, speed: str, gen: int) -> None:
        """No place given: scroll the program in front, where the pointer is if it is over it, else in its middle."""
        w = windows.describe(self.d, self.own.front(self.d))
        p = self.d.pointer()
        if w:
            x, y, ww, wh = w.rect
            if not windows.inside(w.rect, p.x, p.y) or windows.top_at(self.d, p.x, p.y) in self.own.windows:
                self.mouse.move(x + ww // 2, y + wh // 2, speed, gen)
        self.mouse.scroll(_direction(a), int(a.get("n") or 5), speed, gen)

    def _keys_go_to(self) -> int:
        """The window that gets what is typed now, 0 for the desktop itself. The overview takes every key, although the window
        that had the keyboard before is still called the active one until the first letter is there."""
        return 0 if overview_is_open() else windows.active(self.d)

    def _use_keys(self, verb: str, a: dict, speed: str, gen: int) -> None:
        self.own.give_back(self.d)
        front = self._keys_go_to()
        if front in self.own.windows and not (verb == "key" and all(map(_for_the_desktop, keys.parse(a["text"])))):
            raise Refused("own_window", "only a window of Tandem itself has the keyboard")      # there is no other to give it back to

        def same_place() -> None:
            if windows.active(self.d) != front and self._keys_go_to() != front:
                raise Refused("stale", "another window has the keyboard now")

        if verb == "type":
            self.keyboard.type(a["text"], speed, gen, front, same_place, self._not_in_our_bar(front))
            return
        combos = keys.parse(a["text"])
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
        self.settler.go = "window" if pressed & WINDOW_KEYS else "perhaps" if pressed & PERHAPS_WINDOW_KEYS else ""

    def _not_in_our_bar(self, front: int) -> Callable[[], None] | None:
        """What to ask before every stroke for a program: the person may call our bar in the middle of a word."""
        def check() -> None:
            if self.own.have_keyboard(self.d):
                raise Refused("stale", "the person has called our bar")

        return check if front and front not in self.own.windows else None       # else it is for the desktop, whoever has the keyboard


# ------------------------------------------------------------------ small things


def _reason(e: Exception) -> tuple:
    """(code, text, details) for the core."""
    if isinstance(e, Refused):
        return e.code, str(e), e.details
    if isinstance(e, (Bad, keys.BadKey)):
        return "bad", str(e)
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


def _square(x: int, y: int, reach: int) -> windows.Rect:
    return x - reach, y - reach, 2 * reach, 2 * reach


def _within(v: int, low: int, high: int) -> int:
    return min(high, max(low, v))


def _modifier(name: str) -> str:
    return {"ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "super": "Super_L"}.get(name) or name


def _for_the_desktop(c: keys.Combo) -> bool:
    """A key that GNOME keeps for itself, so that no window ever gets it: Super+D, Ctrl+Alt+T, Alt+F2, louder, softer."""
    held = {*c.mods, c.key}
    return "Super_L" in held or held >= {"Control_L", "Alt_L"} or held == {"Alt_L", "F2"} or c.key.startswith(("XF86", "Print"))


def _direction(a: dict) -> str:
    if a.get("direction") not in ("up", "down", "left", "right"):
        raise Bad(f"scroll {a.get('direction')}?")
    return a["direction"]


def scale_of(d: Display) -> float:
    """Screen px per css px, as far as one can tell from the size of the letters; somebody may have enlarged them. Our own
    windows know it exactly, see `own`."""
    for line in d.text(d.root, "RESOURCE_MANAGER").splitlines():
        if line.startswith("Xft.dpi:"):
            try:
                return max(1.0, round(float(line.split(":", 1)[1]) / 96 * 4) / 4)
            except ValueError:
                break
    return 2.0 if d.size()[0] >= 3200 else 1.0


def window_manager(d: Display) -> str:
    check = d.numbers(d.root, "_NET_SUPPORTING_WM_CHECK")
    return d.text(check[0], "_NET_WM_NAME") if check else ""


def layouts() -> list[str]:
    d = Display()
    try:
        parts = d.text(d.root, "_XKB_RULES_NAMES").split("\0")
        return [p for p in dict.fromkeys(parts[2].split(",")) if p] if len(parts) > 2 else []
    finally:
        d.close()
