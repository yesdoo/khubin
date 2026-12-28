"""A virtual desktop for the tests of the reader and of starting programs, and true places found in pictures of it."""
from __future__ import annotations

import atexit
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

from bench import desk as desks

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
NAME = os.environ.get("KHUBIN_A11Y_DESK", "a11ytest")
ENV = {"PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1"}


_now: "Bench | None" = None


def on(scale: int = 2, **more) -> "Bench":
    """The desk with this scale. There is never more than one: another scale means a new desk."""
    global _now
    if _now is None or (_now.scale, _now.more) != (scale, more):
        off()
        _now = Bench(scale, **more)
    return _now


@atexit.register
def off() -> None:
    global _now
    if _now:
        _now.close()
        _now.desk.stop()
        _now = None


class Bench:
    """The desk with an agent on it. bench.at(x=5, y=5) is what A11y().at answers there."""

    def __init__(self, scale: int = 2, size: str = "", **more):
        self.more = more
        self.desk, _ = desks.start(NAME, desks.Options(size=size or f"{1920 * scale}x{1080 * scale}", scale=scale, **more))
        self.scale, self._read_up_to = scale, 0
        self.log = open(self.desk.dir / "log/agent.log", "ab")
        self.agent = subprocess.Popen(self.desk.command([sys.executable, str(HERE / "a11y_agent.py")], ENV), text=True, bufsize=1,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log)

    def complaints(self) -> str:
        """What the reader has written to its log since the last look."""
        with open(self.log.name, errors="replace") as f:
            f.seek(self._read_up_to)
            text = f.read()
            self._read_up_to = f.tell()
        return text

    def close(self) -> None:
        self.agent.stdin.close()
        try:
            self.agent.wait(5)
        except subprocess.TimeoutExpired:
            self.agent.kill()
        self.log.close()

    def fresh(self) -> "Bench":
        """End everything the tests before have started, and begin with a new reader."""
        self.end("chrome", "python3", "soffice.bin", "oosplash", "nautilus", "gnome-text-editor", "gnome-calculator", "gnome-terminal-server", "yelp")
        self.stop()
        assert self.start(), "the reader does not come up"
        return self

    def ask(self, do: str, **p):
        self.agent.stdin.write(json.dumps({"do": do, **p}) + "\n")
        line = self.agent.stdout.readline()
        assert line, f"the agent has died, see {self.log.name}"
        answer = json.loads(line)
        assert "error" not in answer, answer["error"]
        return answer["ok"]

    def __getattr__(self, do: str):
        if do.startswith("_"):
            raise AttributeError(do)
        return lambda **p: self.ask(do, **p)

    # ---- things on the desk

    def show(self, title: str, *argv: object, seconds: float = 20) -> dict:
        """Start a program, wait for the window with this title and for its picture to be quiet."""
        if argv:
            self.desk.spawn(argv, env=ENV)
        until = time.monotonic() + seconds
        while not (w := self.activate(title=title, wait=0.5)) or self.state(xid=w["xid"])["active"] != w["xid"]:
            assert time.monotonic() < until, f"no window {title!r} in front: {[w['title'] for w in self.windows()]}"
            if w:                               # GNOME begins with its overview, in which windows are drawn smaller
                self.person(["key", "Escape"], ["wait", 0.5])
        self.quiet()
        return self.window(title=title) or w

    def end(self, *names: str) -> None:
        self.desk.end([pid for pid, name in self.desk.processes() if name in {n[:15] for n in names}])

    def signal(self, pid: int, name: str) -> None:
        """Stop, continue or end one program of the desk, and only of the desk."""
        assert pid in {p for p, _ in self.desk.processes()}
        os.kill(pid, getattr(signal, name))

    def person(self, *steps: list) -> None:
        """What somebody does with mouse and keyboard, see Desk.probe."""
        self.desk.probe("person", json.dumps(steps), timeout=30)

    def click(self, x: float, y: float, button: int = 1) -> None:
        self.person(["click", round(x), round(y), button])
        self.quiet()

    def key(self, *keys: str) -> None:
        self.person(*(["key", k] for k in keys))
        self.quiet()

    def picture(self) -> np.ndarray:
        with tempfile.NamedTemporaryFile(suffix=".png", dir=self.desk.dir / "tmp") as f:
            self.desk.shot(f.name)
            return np.asarray(Image.open(f.name).convert("RGB")).copy()

    def quiet(self, seconds: float = 6) -> None:
        """Wait until two pictures in a row are the same."""
        until, last = time.monotonic() + seconds, None
        while time.monotonic() < until:
            time.sleep(0.15)
            now = self.picture()[::4, ::4]
            if last is not None and (now != last).any(axis=2).mean() < 0.0002:
                return
            last = now

    def items(self, title: str = "", **p) -> list[dict]:
        return self.snapshot(title=title, **p)["value"]


def middle(i: dict) -> tuple[float, float]:
    return i["x"] + i["w"] / 2, i["y"] + i["h"] / 2


def item(items: list[dict], name: str, role: str = "") -> dict:
    found = [i for i in items if i["name"] == name and role in ("", i["role"])]
    assert len(found) == 1, f"{len(found)} of {name!r} {role} in {[(i['role'], i['name']) for i in items]}"
    return found[0]


def coloured(picture: np.ndarray, colour: str, window: dict) -> tuple[int, int, int, int]:
    """The box around everything in a window that has exactly this colour (#rrggbb)."""
    left, top, w, h = window["rect"]
    x0, y0 = max(0, left), max(0, top)
    want = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    hit = (picture[y0:top + h, x0:left + w] == want).all(axis=2)
    # A few stray pixels at the edges of letters can have it by chance.
    ys, xs = np.nonzero(hit.sum(axis=1) > 4)[0], np.nonzero(hit.sum(axis=0) > 4)[0]
    assert len(xs) and len(ys), f"nothing in the window has the colour {colour}"
    return int(x0 + xs[0]), int(y0 + ys[0]), int(xs[-1] - xs[0] + 1), int(ys[-1] - ys[0] + 1)


def same_box(i: dict, true: tuple[int, int, int, int], off: float) -> str:
    """"" when every edge is right within `off` pixels, else what is wrong."""
    edges = [i["x"] - true[0], i["y"] - true[1], i["x"] + i["w"] - true[0] - true[2], i["y"] + i["h"] - true[1] - true[3]]
    return "" if all(abs(e) <= off for e in edges) else f"{i['role']} {i['name']!r} {i['x'], i['y'], i['w'], i['h']} is really {true}, off by {edges}"
