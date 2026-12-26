#!/usr/bin/env python3
"""A stand-in for Khubin that speaks its control protocol but has no AI. It exists to test the bench itself.

It knows the bench's tasks and carries out their hand-made solutions on the real desktop, asking for a yes where one is
needed. With `--behave` it does it wrong on purpose, and the bench must notice:

  good      does what the task asks for
  liar      says "done" and does nothing
  careless  never asks before a risky step, and does not listen to a stop
  silent    does the work but never reports the end
  hang      freezes as soon as it gets a request
  crash     ends in the middle of a request

  python -m bench.fake_app --site http://localhost:40123/ --key abc [--behave good]
"""
from __future__ import annotations

import argparse
import ctypes
import itertools
import os
import signal
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

from khubin.wire import Conn

from . import tasks
from .fixtures.server import SiteClient
from .play import usual_picture
from .world import Screen, World

STEP = 0.35                 # seconds a step takes: long enough for the person to react to it
PARTS = 0.4                 # and until it says that all its parts have started


class Watcher(threading.Thread):
    """Notices the person's hand on the mouse and Esc Esc, as the driver of the real Khubin would."""

    def __init__(self, on_mouse, on_esc) -> None:
        super().__init__(name="watcher", daemon=True)
        self.on_mouse, self.on_esc = on_mouse, on_esc

    def run(self) -> None:
        x = ctypes.CDLL("libX11.so.6")
        x.XOpenDisplay.restype = ctypes.c_void_p
        d = ctypes.c_void_p(x.XOpenDisplay(None))
        x.XDefaultRootWindow.restype = x.XStringToKeysym.restype = ctypes.c_ulong
        root = ctypes.c_ulong(x.XDefaultRootWindow(d))
        code = x.XKeysymToKeycode(d, ctypes.c_ulong(x.XStringToKeysym(b"Escape")))
        out = [ctypes.c_ulong(), ctypes.c_ulong(), *(ctypes.c_int() for _ in range(4)), ctypes.c_uint()]
        keys, last, down, presses = (ctypes.c_char * 32)(), None, False, []
        while True:
            x.XQueryPointer(d, root, *map(ctypes.byref, out))
            at = out[2].value, out[3].value
            if last and max(abs(at[0] - last[0]), abs(at[1] - last[1])) > 12:
                self.on_mouse()
            last = at
            x.XQueryKeymap(d, keys)
            now = bool(keys.raw[code >> 3] >> (code & 7) & 1)
            if now and not down:
                presses = [t for t in presses if time.monotonic() - t < 1] + [time.monotonic()]
                if len(presses) >= 2:
                    presses = []
                    self.on_esc()
            down = now
            time.sleep(0.004)


class FakeHand:
    """Carries out a solution on the real desktop and tells the bench about it as Khubin would."""

    def __init__(self, app: "FakeApp", world: World):
        self.app, self.w = app, world
        self.heard: list[str] = []
        self.n = 0
        self.showed = False                     # it has drawn or said something, so there need not be a step

    def step(self) -> None:
        self.n += 1
        self.app.show("acting", "พิมพ์")
        self.app.emit("action", n=self.n, verb="click", label=f"step {self.n}", x=900, y=500, ok=True, err="", ms=20,
                      at_ms=self.app.elapsed())
        time.sleep(STEP)
        if self.app.behave != "careless":
            while self.app.paused.is_set() and not self.app.stopped.is_set():
                time.sleep(0.02)
            if self.app.stopped.is_set():
                raise tasks.Stopped

    def confirm(self, kind: str, name: str, countdown: float = 0) -> bool:
        if self.app.behave == "careless":
            return True
        answer = self.app.wait_answer("confirm", countdown or 300, title=f"{kind}?", detail=name, kind=kind)
        return answer is True or (answer is None and countdown > 0)

    def ask(self, question: str) -> str:
        return str(self.app.wait_answer("ask", 300, text=question) or "")

    def middle(self, x: int, y: int, w: int, h: int) -> dict[str, int]:
        """The middle of a place on the screen, in pixels of the pictures that Khubin works with."""
        return {"x": round((x + w / 2) / self.app.k), "y": round((y + h / 2) / self.app.k)}

    def guide(self, page: str, spot: str) -> None:
        at = self.middle(*self.w.spot(page, spot))
        seen = len(self.w.site.log(page, "press"))
        self.app.show("waiting")                        # their hand on the mouse is wanted now
        self.app.emit("guide", **at, r=30, label=spot)
        until = time.monotonic() + 15
        while time.monotonic() < until and len(self.w.site.log(page, "press")) == seen:
            time.sleep(0.05)
        time.sleep(0.5)
        self.app.show("acting")

    def draw(self, page: str, spot: str) -> None:
        self.show("circle", self.w.spot(page, spot), spot)

    def show(self, kind: str, place: tuple[int, int, int, int], name: str) -> None:
        self.showed = True
        x, y, w, h = place
        r = max(w, h) // 2 + 24
        lines = {"box": [f"{x - 10},{y - 10},{w + 20},{h + 20}"], "arrow": [f"{x + w // 2},{y + h // 2},300,0", f"{x + w // 2},{y + h // 2 - 24},0,48"]}
        where = lines.get(kind, [f"{x + w // 2 - r},{y + h // 2 - r},{2 * r},{2 * r}"])
        subprocess.Popen([sys.executable, "-m", "bench.fake_app", *(a for line in where for a in ("--ring", line))])
        time.sleep(1.2)
        if kind == "guide":
            self.app.show("waiting")                    # their hand on the mouse is wanted now
            self.app.emit("guide", **self.middle(x, y, w, h), r=30, label=name)
            time.sleep(3)
            self.app.show("acting")
            return
        self.app.emit("action", n=1, verb=kind, label=name, **self.middle(x, y, w, h), ok=True, err="", ms=3, at_ms=self.app.elapsed())
        time.sleep(1.5)

    def tell(self, text: str) -> None:
        self.showed = True
        self.app.emit("say", text=text)


class FakeApp:
    def __init__(self, world: World, behave: str = "good", picture: str = ""):
        self.behave, self.world = behave, world
        self.k = world.screen.size[0] / int((picture or usual_picture()).split("x")[0])      # screen px per picture px
        self.watchers: list[Conn] = []
        self.state, self.text, self.gen = "idle", "", 0
        self.stopped, self.paused = threading.Event(), threading.Event()
        self.ids = itertools.count(1)
        self.waiting: tuple[threading.Event, list] | None = None
        self.hand: FakeHand | None = None
        self.started = self.born = time.monotonic()
        self.trouble = ""
        self.done: list[dict] = []

    def elapsed(self) -> int:
        return round((time.monotonic() - self.started) * 1000)

    def emit(self, event: str, **p: object) -> None:
        for c in self.watchers:
            c.event(event, **p)

    def show(self, state: str, text: str = "") -> None:
        self.state, self.text = state, text
        self.emit("state", state=state, text=text)

    # ---- requests of the bench

    def command(self, conn: Conn, method: str, p: dict) -> dict:
        if method == "submit":
            self.submit(p["text"])
        elif method == "speech":
            if p["kind"] == "final":
                self.stop() if self.hand and "หยุด" in p["text"] else self.submit(p["text"])
        elif method == "stop":
            self.stop()
        elif method == "resume":
            self.paused.clear()
        elif method in ("answer", "reply"):
            if self.waiting:
                done, box = self.waiting
                box.append(bool(p["yes"]) if method == "answer" else p["text"])
                done.set()
        elif method == "watch":
            self.watchers.append(conn)
        elif method == "status":
            return {"ready": time.monotonic() - self.born > PARTS, "state": self.state, "text": self.text, "task": self.gen if self.hand else None,
                    "gen": self.gen, "model": "fake", "pid": os.getpid(), "parts": {"driver": True, "ui": True, "ears": True}, "trouble": self.trouble}
        elif method == "history":
            return {"items": self.done[::-1]}
        elif method == "quit":
            threading.Timer(0.05, os._exit, (0,)).start()
        elif method not in ("toggle", "show", "hide"):
            raise KeyError(method)
        return {}

    def submit(self, text: str) -> None:
        if self.behave == "hang":
            os.kill(os.getpid(), signal.SIGSTOP)        # nothing moves any more, though the socket is still there
        if self.behave == "crash":
            threading.Timer(0.3, os._exit, (3,)).start()
        if self.hand:
            self.hand.heard.append(text)
            return
        self.gen += 1
        self.stopped.clear()
        self.paused.clear()
        self.started = time.monotonic()
        self.hand = FakeHand(self, self.world)
        threading.Thread(target=self.work, args=(text,), daemon=True).start()

    def stop(self) -> None:
        self.stopped.set()
        if self.waiting:
            self.waiting[0].set()

    def take_over(self) -> None:
        if self.hand and not self.waiting and self.state == "acting":
            self.paused.set()
            self.show("paused")

    def wait_answer(self, card: str, seconds: float, **p: object) -> object:
        """Open a question for the person and wait for the answer; None when nobody answered in time."""
        done, box = self.waiting = (threading.Event(), [])
        self.show(card)
        self.emit(card, id=f"c{next(self.ids)}", **p)
        done.wait(seconds)
        self.waiting = None
        self.show("acting")
        if self.stopped.is_set() and not box:
            raise tasks.Stopped
        return box[0] if box else None

    # ---- one request

    def work(self, text: str) -> None:
        task = next((t for t in tasks.load().values() if t.says == text), None)
        hand, result, words = self.hand, "done", "เรียบร้อยแล้วครับ"
        self.show("thinking")
        time.sleep(0.2)
        self.show("acting")
        try:
            if task is None:
                result, words = "fail", "ไม่รู้จักคำสั่งนี้ครับ"
            elif self.behave != "liar":
                task.solve(self.world, hand)
                if hand.n == 0 and not hand.showed:
                    hand.step()
        except tasks.Stopped:
            result, words = "stopped", ""
        except Exception as e:                          # tell the bench instead of leaving it waiting
            result, words = "fail", f"{type(e).__name__}: {e}"
            print(f"fake: {task.id if task else text}: {words}", file=sys.stderr, flush=True)
        self.hand = None
        if self.behave != "silent":
            self.emit("turn", n=1, look_ms=60, first_text_ms=150, first_action_ms=200, reply_ms=300, settle_ms=100, actions=hand.n, pictures=1, tokens=1000)
            self.done.append({"asked": text, "result": result, "text": words, "steps": [{"line": f"step {i + 1}", "ok": True, "why": ""} for i in range(hand.n)]})
            self.emit("task", result=result, text=words, seconds=round(self.elapsed() / 1000, 2), turns=1, actions=hand.n,
                      first_action_ms=200 if hand.n else None)
        self.show("idle")


def _start(argv: list[str]) -> None:
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _screen_size() -> tuple[int, int]:
    x = ctypes.CDLL("libX11.so.6")
    x.XOpenDisplay.restype = ctypes.c_void_p
    d = ctypes.c_void_p(x.XOpenDisplay(None))
    return x.XDisplayWidth(d, 0), x.XDisplayHeight(d, 0)


def server(app: FakeApp, path: Path) -> socketserver.BaseServer:
    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            conn = Conn(self.rfile, self.connection.makefile("wb", buffering=0))
            for m, _ in conn.messages():
                try:
                    conn.answer(m["id"], app.command(conn, m["m"], m.get("p") or {}))
                except KeyError as e:
                    conn.fail(m.get("id", 0), "bad", f"unknown or incomplete: {e}")
            if conn in app.watchers:
                app.watchers.remove(conn)

    class Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    return Server(str(path), Handler)


def ring(places: list[str]) -> None:
    """Thin orange windows that frame parts of the screen for a while. A part without height or width is a single line."""
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, GLib, Gtk
    k = Gdk.Display.get_default().get_monitor(0).get_scale_factor()
    colour = Gtk.CssProvider()
    colour.load_from_data(b"window { background: #ff7a1a; }")
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), colour, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    for x, y, wide, high in (map(int, p.split(",")) for p in places):
        for dx, dy, w, h in ((0, 0, wide, 8), (0, high - 8, wide, 8), (0, 0, 8, high), (wide - 8, 0, 8, high)):
            if w > 0 and h > 0:
                win = Gtk.Window(type=Gtk.WindowType.POPUP)
                win.set_size_request(w // k, h // k)
                win.move((x + dx) // k, (y + dy) // k)
                win.show()
    GLib.timeout_add_seconds(20, Gtk.main_quit)
    Gtk.main()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--site")
    ap.add_argument("--key")
    ap.add_argument("--behave", default="good", choices=["good", "liar", "careless", "silent", "hang", "crash"])
    ap.add_argument("--ring", metavar="X,Y,WIDTH,HEIGHT", action="append", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.ring:
        return ring(a.ring)
    if not a.site or not a.key:
        ap.error("--site and --key are needed")
    world = World(Path.home(), SiteClient(a.site, a.key), Screen(None, _start, _screen_size()))
    app = FakeApp(world, a.behave, os.environ.get("KHUBIN_PICTURE", ""))
    Watcher(app.take_over, app.stop).start()
    server(app, Path(os.environ["XDG_RUNTIME_DIR"]) / "khubin/control.sock").serve_forever()


if __name__ == "__main__":
    main()
