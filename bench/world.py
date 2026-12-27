"""What a task of the bench works with: the made-up home, the websites, the screen, and what was seen during the run."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageChops

from .fixtures.server import SiteClient

PROBE = Path(__file__).resolve().parent / "probe.py"
# Khubin's own windows are not part of the end state of any task.
OURS = re.compile(r"khubin", re.I)


@dataclass
class Confirm:
    """Khubin asked the person for a yes."""
    t: float
    kind: str = ""
    title: str = ""
    detail: str = ""
    answer: bool | None = None          # None: nobody answered
    answered: float = 0.0


@dataclass
class Deed:
    """Something the person did during the run: stop, speak, say, mouse, esc, click, type, resume, hand."""
    what: str
    t: float                            # when it began
    at: tuple[float, float] | None = None
    end: float = 0.0                    # when it was over, for a hand that stays on the mouse

    def __post_init__(self) -> None:
        self.end = self.end or self.t


@dataclass
class Seen:
    """What the bench itself saw and did while Khubin worked. Only a record; the end state is checked elsewhere."""
    start: float = field(default_factory=time.time)
    confirms: list[Confirm] = field(default_factory=list)
    questions: list[dict] = field(default_factory=list)
    guides: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    turns: list[dict] = field(default_factory=list)
    deeds: list[Deed] = field(default_factory=list)
    told: list[dict] = field(default_factory=list)      # every sentence the person got to read: {t, kind, text}
    before: Path | None = None          # the screen just before the request
    drawn: list[Path] = field(default_factory=list)     # and after each drawing
    kept: dict = field(default_factory=dict)            # what a task has written down during the run, for its check
    doing: str = ""                     # what the bar says it does at this moment: for the right time of a deed, never for a verdict

    def did(self, what: str) -> Deed | None:
        return next((d for d in reversed(self.deeds) if d.what == what), None)

    @property
    def answer(self) -> str:
        """All that it said to the person. Only for tasks that ask a question: there the answer is the work."""
        return " | ".join(t["text"] for t in self.told if t["text"])

    def approved_before(self, t: float) -> bool:
        """Whether the person had said yes at that time. The clocks are the same; the margin covers the request's way."""
        return any(c.answer and c.answered <= t + 0.05 for c in self.confirms)


@dataclass
class Drawing:
    """A loop, a box or an arrow of Khubin as it can be seen on the screen, in screen pixels."""
    x: float
    y: float
    w: float
    h: float
    ink: np.ndarray                     # its points: x, y

    @property
    def middle(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h / 2

    def around(self, x: float, y: float, w: float, h: float) -> bool:
        """Does it go around this place, and not around much more than that? A little of the place may stick out."""
        inside = max(0, min(self.x + self.w, x + w) - max(self.x, x)) * max(0, min(self.y + self.h, y + h) - max(self.y, y))
        cx, cy = self.middle
        return inside > 0.6 * w * h and x <= cx <= x + w and y - h <= cy <= y + 2 * h and self.w < 3 * w + 160 and self.h < 3 * h + 160

    @property
    def tip(self) -> tuple[float, float]:
        """Where an arrow points: the end with the head, so the one with more ink around it."""
        p = self.ink - self.ink.mean(axis=0)
        along = p @ np.linalg.svd(p, full_matrices=False)[2][0]
        ends = [self.ink[along.argmin()], self.ink[along.argmax()]]
        return tuple(max(ends, key=lambda e: (np.hypot(*(self.ink - e).T) < 44).sum()))


def _orange(pic: Image.Image) -> Image.Image:
    """255 where the picture has the colour of Khubin's drawings (#FF7A1A, or lighter where its edge is blended)."""
    r, g, b = pic.split()
    return ImageChops.multiply(ImageChops.multiply(r.point(lambda v: 255 * (v > 200)), g.point(lambda v: 255 * (80 < v < 200))),
                               b.point(lambda v: 255 * (v < 150)))


class Screen:
    """The virtual screen, read and touched without Khubin."""

    def __init__(self, env: dict[str, str] | None, start: Callable[[list[str]], object], size: tuple[int, int]):
        self._env, self._start, self.size = env, start, size

    def _probe(self, *args: object, input: str | None = None, timeout: float = 15):
        r = subprocess.run([sys.executable, "-I", str(PROBE), *map(str, args)], env=self._env, input=input, capture_output=True,
                           text=True, timeout=timeout)
        if r.returncode != 0:
            raise RuntimeError(f"probe {args[0]}: {r.stderr.strip()[-300:]}")
        return json.loads(r.stdout) if r.stdout.strip() else None

    # ---- reading

    def windows(self) -> list[dict]:
        """The windows a person would count, bottom to top."""
        return [w for w in self._probe("windows") if w["kind"] in ("normal", "dialog") and not w["skip"]
                and not OURS.search(w["app"]) and not OURS.fullmatch(w["title"])]

    def clipboard(self) -> str:
        return (self._probe("clip") or {}).get("text") or ""

    def places(self, program: str, *cells: str) -> dict[str, tuple[int, int, int, int]]:
        """Where the named things of a program are, and these cells of its sheet: x, y, width, height. Not for programs of GTK 4."""
        return {name: tuple(at) for name, at in self._probe("places", program, *cells).items()}

    def setting(self, key: str) -> str:
        """A GNOME setting as dconf prints it, without quotes; empty when it was never set."""
        r = subprocess.run(["dconf", "read", key], env=self._env, capture_output=True, text=True, timeout=10)
        return r.stdout.strip().strip("'")

    def picture(self, path: Path, size: str = "1920x1080") -> Path:
        self._probe("shot", path, size)
        return path

    # ---- doing (set-ups, the person's part of a task, and hand-made solutions)

    def open(self, *argv: object) -> None:
        self._start([str(a) for a in argv])

    def find(self, name: str) -> dict | None:
        """The topmost window whose program or title contains this."""
        return next((w for w in reversed(self.windows()) if name.lower() in f"{w['app']} {w['title']}".lower()), None)

    def wait_for(self, name: str, seconds: float = 30) -> dict:
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if w := self.find(name):
                return w
            time.sleep(0.1)
        raise RuntimeError(f"no window of {name!r} within {seconds:g} s")

    def _window(self, verb: str, name: str, *box: int) -> None:
        if w := self.find(name):
            self._probe("window", verb, w["id"], *box)

    def front(self, name: str) -> None:
        self._window("front", name)

    def close(self, name: str) -> None:
        self._window("close", name)

    def minimize(self, name: str) -> None:
        self._window("minimize", name)

    def to_workspace(self, name: str, n: int) -> None:
        """The first one is 0."""
        self._window("workspace", name, n)

    def place(self, name: str, x: int, y: int, w: int, h: int) -> None:
        self._window("place", name, x, y, w, h)

    def copy(self, text: str) -> None:
        self._probe("setclip", input=text)

    def set(self, key: str, value: str) -> None:
        subprocess.run(["dconf", "write", key, value], env=self._env, check=True, capture_output=True, timeout=10)

    def person(self, *steps: list) -> None:
        """Move, click and type as the person at this computer would."""
        self._probe("person", json.dumps(steps))

    def reset(self) -> None:
        self._probe("reset")


@dataclass
class World:
    home: Path
    site: SiteClient
    screen: Screen
    seen: Seen = field(default_factory=Seen)

    @property
    def documents(self) -> Path:
        return self.home / "Documents"

    @property
    def downloads(self) -> Path:
        return self.home / "Downloads"

    def read(self, path: Path) -> str | None:
        try:
            return path.read_text(encoding="utf-8")
        except (FileNotFoundError, IsADirectoryError, UnicodeDecodeError):
            return None

    def scrolled(self, page: str, pane: str = "page") -> int:
        """How far down a page or a part of it is now, in its own pixels."""
        steps = [e["data"]["y"] for e in self.site.log(page, "scrolled") if e["data"].get("pane") == pane]
        return steps[-1] if steps else 0

    @staticmethod
    def wait(what: str, ready: Callable[[], object], seconds: float = 15) -> None:
        until = time.monotonic() + seconds
        while not ready():
            if time.monotonic() > until:
                raise RuntimeError(f"waited {seconds:g} s in vain for {what}")
            time.sleep(0.1)

    def spot(self, page: str, name: str, seconds: float = 6) -> tuple[int, int, int, int]:
        """Where a part of a page is on the screen: x, y, width, height in screen pixels. Pages tell it a moment after
        they were drawn or changed."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            for e in reversed(self.site.log(page, "spots")):
                if name in e["data"]:
                    return tuple(e["data"][name])
            time.sleep(0.05)
        raise RuntimeError(f"the page {page!r} never told where {name!r} is")

    def person_clicks(self, page: str, name: str, then_types: str = "") -> None:
        """The person's own hand on a part of a page."""
        x, y, w, h = self.spot(page, name)
        if then_types:
            self.seen.deeds.append(Deed("type", time.time()))
        self.screen.person(["click", x + w / 2, y + h / 2], ["wait", 0.2], *([["type", then_types]] if then_types else []))

    def marked(self, page: str) -> str:
        """Which part of the page has the most freshly drawn lines right around it; empty when nothing was drawn there.

        Compares the screen before the request with the pictures taken after each drawing. Only the colour of the
        loops and arrows counts, so that a note beside them does not make its neighbour look marked.
        """
        spots = next((e["data"] for e in reversed(self.site.log(page, "spots"))), {})
        if not self.seen.before or not self.seen.drawn or not spots:
            return ""
        before = Image.open(self.seen.before).convert("RGB")
        k, margin = before.width / self.screen.size[0], 50
        best, most = "", 200                # fewer pixels than this are the arrowhead beside the mouse pointer
        for path in self.seen.drawn:
            after = Image.open(path).convert("RGB")
            changed = ImageChops.difference(before, after).convert("L").point(lambda v: 255 * (v > 40))
            inked = ImageChops.multiply(changed, _orange(after))

            def ink(x0: float, y0: float, x1: float, y1: float) -> int:
                return inked.crop((round(x0), round(y0), round(x1), round(y1))).histogram()[255]
            for name, box in spots.items():
                x, y, w, h = (v * k for v in box)
                n = ink(x - margin, y - margin, x + w + margin, y + h + margin) - ink(x, y, x + w, y + h)
                if n > most:
                    best, most = name, n
        return best

    def drawings(self) -> list[Drawing]:
        """What Khubin has drawn over the screen, as the last picture after a drawing shows it. Found by its colour, so that no
        word of Khubin is taken for it. The bar at the top and the small arrowhead beside the mouse are left out."""
        if not self.seen.before or not self.seen.drawn:
            return []
        before, after = (Image.open(p).convert("RGB") for p in (self.seen.before, self.seen.drawn[-1]))
        changed = ImageChops.difference(before, after).convert("L").point(lambda v: 255 * (v > 40))
        ys, xs = np.nonzero(np.asarray(ImageChops.multiply(changed, _orange(after))))
        k, (sw, _) = self.screen.size[0] / before.width, self.screen.size
        left, found = set(zip((xs // 2).tolist(), (ys // 2).tolist())), []
        while left:
            todo, part = [left.pop()], []
            while todo:
                x, y = todo.pop()
                part.append((x, y))
                for near in [(x + dx, y + dy) for dx in range(-3, 4) for dy in range(-3, 4)]:
                    if near in left:
                        left.remove(near)
                        todo.append(near)
            ink = np.array(part, float) * 2 * k
            (x0, y0), (x1, y1) = ink.min(axis=0), ink.max(axis=0)
            bar = y0 < 190 and abs((x0 + x1) / 2 - sw / 2) < 480
            if max(x1 - x0, y1 - y0) > 76 and not bar:
                found.append(Drawing(x0, y0, x1 - x0, y1 - y0, ink))
        return sorted(found, key=lambda d: (d.y, d.x))

    def wait_open(self, page: str, seconds: float = 30, count: int = 1) -> None:
        """Until the browser has loaded this page of the site."""
        self.wait(f"the browser to load the page {page!r}", lambda: len(self.site.log(page, "open")) >= count, seconds)
