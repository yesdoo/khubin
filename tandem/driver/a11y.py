"""Buttons, fields and links on the screen, by name and place, read through the Linux accessibility system.

    a = A11y()
    a.start()
    a.snapshot(active, budget_ms=140, limit=60)
        -> [{"role": "button", "name": "Send", "x": 812, "y": 1040, "w": 160, "h": 80, "state": "focused"}, ...]
    a.at(900, 1080)   -> {"role": "button", "name": "Send", "app": "Google-chrome", "window": "Inbox - ...",
                          "password": False, "editable": False}
    a.focused()       -> the same for what has the keyboard

All places are pixels of the screen. No call raises, and none takes longer than its budget plus 20 ms: the reading
happens in another process (a11y_worker.py), because a program that hangs can hold up its reader for seconds. When that
process itself stops answering it is killed, and a new one starts in the background. An empty answer means "not known",
never "nothing there": accessibility may be switched off, or the program may not support it.

Any thread may call; a snapshot under way does not hold up `at` and `focused`.
"""
from __future__ import annotations

import io
import itertools
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Iterable

from ..wire import encode

FINISH = 0.010          # the worker gets this much less time than the caller, to put its answer together
GRACE = 0.008           # and the answer this much more to arrive
STUCK = 0.8             # this long without an answer that is due, and the worker is replaced
QUICK_DEATHS = 3        # a worker that keeps dying right after its start is not started again and again
PAUSE = 10.0
START = 2.0             # a reader that has just been started gets this long to say whether there is accessibility at all
PROJECT = Path(__file__).resolve().parents[2]
COMMAND = [sys.executable, "-m", "tandem.driver.a11y_worker"]


class _Slot:
    __slots__ = ("done", "value")

    def __init__(self) -> None:
        self.done = threading.Event()
        self.value: Any = None


class _Worker:
    """One worker process, and what it still owes us."""

    def __init__(self) -> None:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(PROJECT), *filter(None, [os.environ.get("PYTHONPATH")])])}
        self.proc = subprocess.Popen(COMMAND, env=env, bufsize=0, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        os.set_blocking(self.proc.stdin.fileno(), False)
        self.ready = threading.Event()
        self.connected = False
        self.slots: dict[int, _Slot] = {}
        self.due = 0.0              # since when an answer is overdue, 0 for none
        self.lock = threading.Lock()

    def ask(self, id_: int, message: dict) -> _Slot | None:
        slot = _Slot()
        with self.lock:
            self.slots[id_] = slot
            line = encode(message)
            try:
                written = self.proc.stdin.write(line)
            except (OSError, ValueError):
                written = None          # it has died, and the listening thread is about to notice
            if written == len(line):
                return slot
            del self.slots[id_]
            if written:
                self.end()              # half a question: it has not read for so long that the pipe is full
        return None

    def heard(self, line: bytes) -> None:
        message = json.loads(line)
        if message.get("e") == "ready":
            self.connected = bool(message["p"].get("bus"))
            self.ready.set()
            return
        self.due = 0.0
        answer = message.get("r") or {}
        self.connected = bool(answer.get("bus"))
        with self.lock:
            slot = self.slots.pop(message["id"], None)
        if slot:
            slot.value = answer.get("value")
            slot.done.set()

    def listen(self) -> int:
        """Take its answers until it ends. Returns its exit code."""
        with io.BufferedReader(self.proc.stdout, 1 << 16) as out:
            for line in out:
                try:
                    self.heard(line)
                except (ValueError, KeyError, TypeError, AttributeError) as e:
                    print(f"a11y: strange answer {line[:200]!r}: {e}", file=sys.stderr, flush=True)
        with self.lock:                     # nobody needs to wait for it any more
            slots, self.slots = list(self.slots.values()), {}
        for slot in slots:
            slot.done.set()
        return self.proc.wait()

    def end(self) -> None:
        self.proc.kill()

    def leave(self) -> None:
        """Ask it to go, then make it go."""
        try:
            self.proc.stdin.close()
            self.proc.wait(0.5)
        except (OSError, subprocess.TimeoutExpired):
            self.end()


class A11y:
    def __init__(self) -> None:
        self._worker: _Worker | None = None
        self._over = threading.Event()              # set while nothing runs
        self._over.set()
        self._late = threading.Event()              # an answer has not come in time
        self._ids = itertools.count(1)
        self._started = -START
        self._ignored: list[int] = []

    # ---- life

    def start(self) -> None:
        """Start the reader in the background; calls answer empty until it is ready (about 0.3 s)."""
        if self._over.is_set():
            self._over, self._late, self._started = threading.Event(), threading.Event(), time.monotonic()
            threading.Thread(target=self._keep_one, args=(self._over,), name="a11y", daemon=True).start()
            threading.Thread(target=self._watch, args=(self._over, self._late), name="a11y watch", daemon=True).start()

    def stop(self) -> None:
        self._over.set()
        self._late.set()
        self._started = -START
        worker, self._worker = self._worker, None
        if worker:
            worker.leave()

    @property
    def available(self) -> bool:
        """True while the accessibility bus can be reached. Right after `start` this waits until it is known."""
        return self.wait_ready(self._started + START - time.monotonic())

    def wait_ready(self, seconds: float) -> bool:
        """Give a freshly started reader a moment. Only a start-up routine should need this."""
        until = time.monotonic() + seconds
        while (worker := self._worker) is None and time.monotonic() < until:
            time.sleep(0.005)
        return worker is not None and worker.ready.wait(max(0.0, until - time.monotonic())) and worker.connected

    def _keep_one(self, over: threading.Event) -> None:
        """Start a reader, listen to it, and start another when it ends."""
        quick_deaths = 0
        while not over.is_set():
            born = time.monotonic()
            try:
                worker = _Worker()
            except OSError as e:
                print(f"a11y: cannot start the reader: {e}", file=sys.stderr, flush=True)
                over.wait(PAUSE)
                continue
            self._worker = worker
            if over.is_set():                       # stopped while it was being started
                worker.leave()
            code = worker.listen()
            if over.is_set():
                return
            self._worker = None
            quick_deaths = quick_deaths + 1 if time.monotonic() - born < 5 else 0
            print(f"a11y: the reader ended with code {code}; starting another", file=sys.stderr, flush=True)
            if quick_deaths >= QUICK_DEATHS:
                quick_deaths = 0
                over.wait(PAUSE)

    def _watch(self, over: threading.Event, late: threading.Event) -> None:
        """End a reader that does not answer any more; the other thread sees that and starts another. This has a thread
        of its own, always ready: starting one in a call that is late already would make it later still."""
        while late.wait() and not over.is_set():
            late.clear()
            worker = self._worker
            since = worker.due if worker else 0.0
            if since and not over.wait(STUCK) and worker.due == since:
                worker.end()                    # not one answer in the meantime, neither to that question nor to a later one

    # ---- questions

    def ignore(self, windows: Iterable[int]) -> None:
        """Our own windows (X ids): the answers are as if they were not there."""
        self._ignored = [int(w) for w in windows]

    def snapshot(self, active: dict | None, budget_ms: int = 140, limit: int = 60) -> list[dict]:
        """What can be pressed, chosen or filled in in the active window, at most `limit`, menus and dialogs first.
        With None: in the desktop's own menus and panels."""
        a = active or {}
        found = self._call("snapshot", budget_ms, xid=int(a.get("xid") or 0), limit=int(limit), skip=self._ignored)
        return found if isinstance(found, list) else []

    def at(self, x: int, y: int, budget_ms: int = 80) -> dict:
        """What a click at this point would reach."""
        found = self._call("at", budget_ms, x=round(x), y=round(y), skip=self._ignored)
        return found if isinstance(found, dict) else {}

    def focused(self, budget_ms: int = 80) -> dict:
        """What the keyboard would write into."""
        found = self._call("focused", budget_ms, skip=self._ignored)
        return found if isinstance(found, dict) else {}

    def _call(self, method: str, budget_ms: float, **params: Any) -> Any:
        end = time.monotonic() + max(1.0, budget_ms) / 1000
        worker, id_ = self._worker, next(self._ids)
        if worker is None or not worker.ready.wait(max(0.0, end - time.monotonic())):
            return None
        slot = worker.ask(id_, {"id": id_, "m": method, "p": params, "until": end - FINISH})
        if slot is None:
            return None
        if slot.done.wait(max(0.0, end + GRACE - time.monotonic())):
            return slot.value
        if not worker.due:
            worker.due = time.monotonic()
            self._late.set()
        return None
