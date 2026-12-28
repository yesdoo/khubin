"""The watch over the person in a process of its own, for a system that has a WATCHER, and the driver's end of it.

Python hands its lock from thread to thread, and on macOS and Windows that takes long: beside threads that compute, a Watch inside of
the driver has heard the person only after 30 to 800 ms. They have to win within 100. In a process where nothing computes it takes one.

The hands must stop at that moment, even though the driver's own threads may still wait for their turn. So the other process writes it
on a page of memory that both have (Board), and whoever is about to press something looks at that first (QuickStop). What the core has
to hear of comes through the pipe, a little later.

The Person that decides is the same as ever, only that it lives over there. Lookout is what the driver has in its place: Person and
Watch in one, with the same questions and orders. The module that WATCHER names does nothing but this:

    from ..lookout import main
    from . import system
    if __name__ == "__main__":
        raise SystemExit(main(system))
"""
from __future__ import annotations

import json
import mmap
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import Future
from contextlib import suppress
from typing import TYPE_CHECKING, Any, Callable, Sequence

from ..wire import Conn, encode
from .a11y import PROJECT
from .keys import Combo
from .own import Own
from .person import Person
from .stop import Refused, Stop
from .system import Monitor

if TYPE_CHECKING:
    from .system import System

BEAT = 0.25                     # seconds: so often it says that it is there, and whether it sees
BLIND = 2.0                     # one that has not said so for so long would not notice the person
HUNG = 15.0                     # and after so long there comes another one. The first start on a slow computer takes some seconds
AGAIN, AT_MOST = 0.5, 30.0      # until a new one is started for one that has ended; longer each time when they end at once
OPENS = 2.0                     # seconds after its start or a rest in which it says so at once when it sees
PIECE = 0.02                    # whoever sleeps looks at the page so often: a button may be down meanwhile
TOOK, SEEN, ALIVE, MOVED, MODIFIER, GAPS = range(6)                 # what stands on the page


class Board:
    """A page of memory with a few numbers, in a file that only this person can read."""

    def __init__(self, path: str = ""):
        self.path = path
        if not path:
            file, self.path = tempfile.mkstemp(prefix="khubin-")
            os.write(file, bytes(64))
            os.close(file)
        with open(self.path, "r+b") as f:
            self._page = mmap.mmap(f.fileno(), 64)
        self._numbers = memoryview(self._page).cast("d")

    def __getitem__(self, what: int) -> float:
        try:
            return self._numbers[what]
        except ValueError:                      # it is closed: a thread is only a little later than the others
            return 0.0

    def __setitem__(self, what: int, value: float) -> None:
        with suppress(ValueError):
            self._numbers[what] = value

    def close(self) -> None:
        """And away with the file. Windows keeps one that is still in use, so both sides try: the last one succeeds."""
        self._numbers.release()
        self._page.close()
        with suppress(OSError):
            os.unlink(self.path)


class QuickStop(Stop):
    """A stop that the other process can pull by itself."""

    def __init__(self, board: Board) -> None:
        super().__init__()
        self._board = board

    def look(self) -> None:
        """Has it been pulled? That is meant for the generation that is running at that moment."""
        with self._changed:
            if not self._closed and self._board[TOOK]:
                self._board[TOOK] = 0
                super().person()

    def newer(self, generation: int) -> None:
        self.look()                     # it was meant for the one before
        super().newer(generation)

    @property
    def ended_by_person(self) -> bool:
        self.look()
        return super().ended_by_person

    def _reason(self, generation: int) -> Refused | None:
        self.look()
        return super()._reason(generation)

    def wait(self, seconds: float, generation: int) -> None:
        until = time.monotonic() + seconds
        while (left := until - time.monotonic()) > PIECE:
            super().wait(PIECE, generation)
        super().wait(left, generation)


class Lookout:
    """The driver's end: what service.py asks of a Person and of a Watch."""

    def __init__(self, module: str, own: Own, tell: Callable[..., None], layout_changed: Callable[[], None]):
        self._command: Sequence[str] = (sys.executable, "-m", module)
        self._board = Board()
        self.stop = QuickStop(self._board)
        self._own, self._tell, self._layout_changed = own, tell, layout_changed
        self._lock = threading.Lock()
        self._orders: dict[str, dict] = {"rest": {"on": True}}      # the last of each kind: one that comes anew is told all of them again
        self._news: queue.SimpleQueue[dict | None] = queue.SimpleQueue()
        self._process: subprocess.Popen | None = None
        self._asked: dict[int, Future] = {}
        self._n, self._begun, self._leave = 0, 0.0, False
        self._thread = threading.Thread(target=self._run, name="lookout", daemon=True)
        self.armed = False
        self.typed: dict[int, int] = {}

    # ---- as a Person

    clicks = property(lambda self: self._orders.get("clicks", {}).get("on", False), lambda self, on: self._order("clicks", on=bool(on)))
    scale = property(lambda self: self._orders["scale"]["scale"], lambda self, scale: self._order("scale", scale=scale))
    moved_at = property(lambda self: self._board[MOVED])
    modifier_at = property(lambda self: self._board[MODIFIER] or float("-inf"))
    gaps = property(lambda self: int(self._board[GAPS]))
    keys_in, keys = Person.keys_in, Person.keys

    def arm(self, on: bool, moves: bool = True) -> None:
        if on and self.stop.ended_by_person:
            return                      # it has crossed their takeover on the way; the core will hear of that in a moment
        self.armed, self._n = on, self._n + 1
        self._order("arm", on=on, moves=moves, n=self._n)

    # ---- what only another process has to be told

    def own_changed(self) -> None:
        o = self._own
        self._order("own", windows=sorted(o.windows), bars=list(o.bars), overlay=o.overlay)

    def use(self, monitor: Monitor) -> None:
        self._order("use", monitor=list(monitor))

    def ours_has_keyboard(self, window: int) -> None:
        self._order("keyboard", window=window)

    # ---- as a Watch

    def start(self) -> None:
        self._thread.start()

    def end(self) -> None:
        self._leave = True
        with self._lock:
            self._news.put(None)
        if self._thread.is_alive():
            self._thread.join(1)
        if self._process and self._process.poll() is None:
            self._process.kill()
        self._board.close()

    def sees(self) -> bool:
        now = time.monotonic()
        if self._process and now - max(self._board[ALIVE], self._begun) > HUNG:
            self._begun = now
            self._process.kill()        # _run hears its pipe close and starts another
        return now - self._board[SEEN] < BLIND

    def rest(self, on: bool) -> None:
        if on != self._orders["rest"]["on"]:
            self._order("rest", on=on)

    def set_hotkey(self, combo: Combo) -> str:
        with self._lock:
            before = self._orders.get("hotkey")
            self._n += 1
            n, answer = self._n, Future()
            self._asked[n] = answer
        self._order("hotkey", mods=list(combo.mods), key=combo.key, n=n)
        try:
            wrong = answer.result(5)
        except TimeoutError:
            return ""                   # it is still starting, and gets it with everything else
        finally:
            self._asked.pop(n, None)
        if wrong:                       # it has kept the one that it had
            with self._lock:
                self._orders.pop("hotkey", None)
                if before:
                    self._orders["hotkey"] = before
        return wrong

    def _order(self, name: str, **p: Any) -> None:
        """Never waits: the thread that gives an order also hears the core say "stop"."""
        with self._lock:
            self._orders[name] = p
            self._news.put({"e": name, "p": p})

    # ---- the threads that write to it and hear what it says

    def _run(self) -> None:
        pause = AGAIN
        while not self._leave:
            self._begun = time.monotonic()
            try:
                self._serve_one()
            except OSError as e:
                print(f"driver: the lookout does not start: {e}", file=sys.stderr, flush=True)
            if not self._leave:
                pause = AGAIN if time.monotonic() - self._begun > 10 else min(2 * pause, AT_MOST)
                print(f"driver: the lookout has gone, a new one comes in {pause:g} s", file=sys.stderr, flush=True)
                time.sleep(pause)

    def _serve_one(self) -> None:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(PROJECT), *filter(None, [os.environ.get("PYTHONPATH")])])}
        process = subprocess.Popen([*self._command, self._board.path, str(os.getpid())], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        with self._lock:                        # what was meant for the last one is in _orders. To arm it comes last: when it knows everything else
            self._process, self._news = process, queue.SimpleQueue()
            for name, p in sorted(self._orders.items(), key=lambda o: o[0] == "arm"):
                self._news.put({"e": name, "p": p})
            if self._leave:
                self._news.put(None)
            news = self._news
        threading.Thread(target=self._write, args=(news, process.stdin), name="lookout orders", daemon=True).start()
        for line in process.stdout:
            try:
                m = json.loads(line)
                self._hear(m["e"], m["p"])
            except Exception as e:              # without this thread nobody hears of the person: it must go on
                print(f"driver: strange news from the lookout: {e!r}", file=sys.stderr, flush=True)
        try:
            process.wait(2)
        except subprocess.TimeoutExpired:       # it has only closed its output
            process.kill()
            process.wait()
        self._board[SEEN] = 0
        news.put(None)

    @staticmethod
    def _write(news: queue.SimpleQueue, pipe: Any) -> None:
        with suppress(OSError, ValueError):     # it has just died; the next one gets all of them anew
            for order in iter(news.get, None):
                pipe.write(encode(order))
                pipe.flush()
        with suppress(OSError):
            pipe.close()

    def _hear(self, name: str, p: dict) -> None:
        if name == "tell":
            if p["what"] == "takeover":
                with self._lock:                # it is not armed any more, so one that comes anew must not begin so
                    if self._orders.get("arm", {}).get("n") == p["armed"]:
                        self.armed = False
                        del self._orders["arm"]
            self.stop.look()                    # before the core hears of it; not stop.person(): something newer may have begun
            self._tell(p["what"], **p["about"])
        elif name == "front":
            self._own.last_front = p["window"]
        elif name == "typed":
            Person.count(self, p["window"])
        elif name == "layout":
            self._layout_changed()
        elif name == "hotkey" and (asked := self._asked.get(p["n"])):
            asked.set_result(p["wrong"])


# ------------------------------------------------------------------ the other process


class _Flag:
    """Its half of QuickStop."""

    def __init__(self, board: Board):
        self._board = board

    @property
    def ended_by_person(self) -> bool:
        return bool(self._board[TOOK])

    def person(self) -> None:
        self._board[TOOK] = 1


class _Far(Person):
    """The Person over there: it passes on what it learns."""

    def __init__(self, here: System, board: Board, say: Callable[..., None], driver: int):
        self._board, self._say, self.n = board, say, 0
        super().__init__(here.Screen(), _Flag(board), Own(), 1.0, lambda what, **about: say("tell", what=what, about=about, armed=self.n))     # type: ignore[arg-type]
        self.driver = driver

    moved_at = property(lambda self: self._board[MOVED], lambda self, when: self._board.__setitem__(MOVED, when))
    modifier_at = property(lambda self: self._board[MODIFIER], lambda self, when: self._board.__setitem__(MODIFIER, max(0.0, when)))
    gaps = property(lambda self: int(self._board[GAPS]), lambda self, n: self._board.__setitem__(GAPS, max(n, self._board[GAPS])))

    def turned_to(self, window: int) -> None:
        before = self._own.last_front
        super().turned_to(window)
        if self._own.last_front != before:
            self._say("front", window=window)

    def count(self, window: int) -> None:
        self._say("typed", window=window)


def _serve(here: System, board: Board, conn: Conn, driver: int) -> None:
    """Until the driver closes the pipe."""
    said: queue.SimpleQueue[tuple[str, dict]] = queue.SimpleQueue()     # the driver may be slow to read, and the watch must not wait for that
    person = _Far(here, board, lambda name, **p: said.put((name, p)), driver)
    watch = here.Watch(person, person.own, lambda: said.put(("layout", {})))
    look_again, screen = threading.Event(), here.Screen()               # that of `person` belongs to the thread of the watch

    def speak() -> None:
        while True:
            name, p = said.get()
            conn.event(name, **p)

    def beat() -> None:
        until = time.monotonic() + OPENS        # somebody may be waiting to act
        while True:
            now, sees = time.monotonic(), watch.sees()
            board[ALIVE], board[SEEN] = now, now if sees else 0             # if not, it rests, or it is deaf
            if look_again.wait(0.02 if not sees and now < until else BEAT):
                look_again.clear()
                until = time.monotonic() + OPENS

    def obey(name: str, p: dict) -> None:
        if name == "arm":
            person.n = p["n"]
            person.arm(p["on"], p["moves"])
        elif name == "own":
            person.own.set(p["windows"], p["bars"], p["overlay"])
        elif name == "keyboard":
            here.ours_has_keyboard(p["window"])
        elif name == "use":
            screen.use(Monitor(*p["monitor"]))
        elif name == "clicks":
            person.clicks = p["on"]
        elif name == "scale":
            person.scale = p["scale"]
        elif name == "rest":
            watch.rest(p["on"])
            look_again.set()
        elif name == "hotkey":
            wrong = "bad"
            try:
                wrong = watch.set_hotkey(Combo(tuple(p["mods"]), p["key"]))
            finally:
                said.put(("hotkey", {"n": p["n"], "wrong": wrong}))

    if board[ALIVE]:
        person.gaps = person.gaps + 1           # there was another one before, and nobody knows what was typed in between
    watch.start()
    threading.Thread(target=speak, name="speak", daemon=True).start()
    threading.Thread(target=beat, name="beat", daemon=True).start()
    for m, _ in conn.messages():
        try:
            obey(m["e"], m["p"])
        except Exception as e:                  # it would end in the middle of the watch, and its successor be told the same
            traceback.print_exception(e)
    watch.end()
    board.close()                               # when the driver was killed, nobody else removes it


def main(here: System) -> int:
    conn, board = Conn(), Board(sys.argv[1])
    here.prepare(lambda on: None)               # nobody clicks from here
    here.run(lambda: _serve(here, board, conn, int(sys.argv[2])))
    return 0
