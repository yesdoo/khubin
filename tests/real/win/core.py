"""The core's end of a real driver process: python -m khubin.driver, spoken to over its pipe."""
from __future__ import annotations

import io
import itertools
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
from PIL import Image

from khubin.wire import Conn, WireError

from .desk import ENV, NO_WINDOW, ROOT, Helper


class Picture:
    def __init__(self, r: dict, data: bytes) -> None:
        self.r, self.data = r, data
        self.pixels = np.asarray(Image.open(io.BytesIO(data)).convert("RGB")).astype(int)

    def share(self, colour: tuple[int, int, int]) -> float:
        """How much of it has this colour."""
        return float((np.abs(self.pixels - colour).max(axis=2) < 60).mean())

    def both(self) -> dict[str, float]:
        """How much of our bar and of our drawings is in it, by their colours in ui.py."""
        return {"bar": self.share((0, 255, 0)), "ring": self.share((255, 0, 255))}

    def at(self, x: float, y: float) -> tuple[int, int]:
        """A place of the desktop in this picture."""
        w, k = self.r["where"], self.r["k"]
        return round((x - w["x"]) / k), round((y - w["y"]) / k)


class Driver:
    def __init__(self, log: Path, command: list[str] | None = None) -> None:
        self.log = open(log, "wb")
        self.process = subprocess.Popen(command or [sys.executable, "-X", "faulthandler", "-m", "khubin.driver"], env=ENV, cwd=ROOT, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=self.log, creationflags=NO_WINDOW)
        self._begin(self.process.stdout, self.process.stdin)

    def _begin(self, from_it: Any, to_it: Any) -> None:
        self.conn = Conn(from_it, to_it)
        self.events: list[tuple[float, str, dict]] = []
        self.frames: list[bytes] = []
        self.aside: Callable[[bool], None] | None = None
        self.gen, self._ids = 0, itertools.count(1)
        self._news, self._answers = threading.Condition(), {}
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for m, data in self.conn.messages():
            if m.get("e") == "aside":
                if self.aside:
                    self.aside(m["p"]["on"])
                self.cast("aside_done", n=m["p"]["n"])
                continue
            with self._news:
                if "e" in m:
                    self.events.append((time.monotonic(), m["e"], m["p"]))
                    if m["e"] == "frame":
                        self.frames = [data]
                else:
                    self._answers[m["id"]] = (m, data)
                self._news.notify_all()

    def cast(self, event: str, **p: Any) -> None:
        self.conn.send({"e": event, "p": p})

    def begin(self, name: str, **p: Any) -> int:
        n = next(self._ids)
        self.conn.send({"id": n, "m": name, "p": p})
        return n

    def answer(self, n: int, seconds: float = 30) -> tuple[dict, bytes | None]:
        with self._news:
            if not self._news.wait_for(lambda: n in self._answers, seconds):
                raise TimeoutError(f"no answer to {n}; the driver is {'there' if self.process.poll() is None else 'gone'}")
            m, data = self._answers.pop(n)
        if not m["ok"]:
            raise WireError(m["err"], m["msg"], m.get("details"))
        return m["r"], data

    def call(self, name: str, **p: Any) -> dict:
        return self.answer(self.begin(name, **p))[0]

    def heard(self, event: str, seconds: float = 3, since: float = 0.0) -> dict | None:
        with self._news:
            right = lambda: next((p for at, e, p in self.events if e == event and at >= since), None)
            self._news.wait_for(right, seconds)
            return right()

    # ---- what the core does

    def new(self) -> int:
        """A new request of the person: the AI begins to work."""
        self.gen += 1
        self.cast("gen", n=self.gen)
        self.cast("awake", on=True)
        self.cast("arm", on=True, moves=True)
        return self.gen

    def rest(self) -> None:
        self.cast("arm", on=False)
        self.cast("awake", on=False)

    def look(self, **p: Any) -> Picture:
        n = self.begin("look", **{"elements": False, "max": [4000, 4000], **p})
        return Picture(*self.answer(n))

    def act(self, verb: str, frame: int | None = None, speed: str = "normal", aimed: bool = False, **a: Any) -> dict:
        whole = {"verb": verb, "x": None, "y": None, "x2": None, "y2": None, "n": 1, "text": "", "direction": "", "mods": [], **a}
        return self.call("act", gen=self.gen, frame=frame, speed=speed, aimed=aimed, a=whole)

    def settle(self, after: str = "click", final: bool = False) -> dict:
        return self.call("settle", gen=self.gen, after=after, final=final)

    def shows(self, ui: Helper) -> None:
        """Our own ui is there: the driver is told its windows, and it steps aside when it is asked."""
        h = ui.said[0]
        self.cast("own", windows=[h["bar"], h["sheet"]], bar=[h["bar"]], overlay=h["sheet"], scale=1.0)

        def aside(on: bool) -> None:
            ui.ask(aside=on)
            ui.wait(lambda m: m.get("done") == {"aside": on} and m is ui.said[-1], 2)
        self.aside = aside

    def end(self) -> int | None:
        """As when the core leaves: the pipe closes."""
        self.process.stdin.close()
        try:
            return self.process.wait(8)
        except subprocess.TimeoutExpired:
            self.process.kill()
            return None
        finally:
            self.log.close()
