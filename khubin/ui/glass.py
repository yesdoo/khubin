"""The drawings: a sheet of glass over the whole screen, above the panel. The mouse goes through it, except at the small
x's that take a drawing away."""
from __future__ import annotations

import math
import re
from time import monotonic
from typing import Any, Callable

from .bar import FRAME, when_screen_changes
from .page import Page
from .system import Kit, Rect, System, Timer

FOLLOW = 2.5                                # seconds to wait for the pointer to arrive where the AI sends it
LATER = 350                                 # ms: when a request begins, the bar changes its shape first. Putting a window of
                                            # this size on the screen would make that stutter, and it is not needed yet
# What each drawing needs, in css px. A path stays in the AI's own pixels and brings its scale with it.
SHAPES = {"circle": "x y r ry", "box": "x y w h", "arrow": "x y x2 y2", "text": "x y", "draw": ""}
TIP = 24                                    # css px around the tip of an arrow: there is what it points at
PATH = re.compile(r"[MmLlHhVvCcSsQqTtAaZz0-9eE\s,.+-]{1,6000}")


def shape(op: dict) -> dict | None:
    """One drawing as the page wants it, or None when it makes no sense."""
    kind = op.get("op")
    if kind not in SHAPES:
        return None
    out: dict[str, Any] = {"op": kind, "label": str(op.get("label") or op.get("text") or "")[:400]}
    try:
        for name in SHAPES[kind].split():
            out[name] = float(op.get("ry", op["r"]) if name == "ry" else op[name])      # a round one only says r
            if not math.isfinite(out[name]):
                return None
        if kind == "draw":
            out["path"], out["scale"] = op["path"], float(op.get("scale") or 1)
            if not PATH.fullmatch(out["path"]) or not 0 < out["scale"] < 100:
                return None
    except (KeyError, TypeError, ValueError):
        return None
    return out if out["label"] or kind != "text" else None


def target(op: dict) -> Rect | None:
    """The part of the screen that a drawing points at, which has to stay in sight. None for a mere note."""
    s = shape(op) or {}
    if s.get("op") == "circle":
        x, y, w, h = s["x"] - s["r"], s["y"] - s["ry"], 2 * s["r"], 2 * s["ry"]
    elif s.get("op") == "box":
        x, y, w, h = s["x"], s["y"], s["w"], s["h"]
    elif s.get("op") == "arrow":
        x, y, w, h = s["x2"] - TIP, s["y2"] - TIP, 2 * TIP, 2 * TIP
    else:
        return None
    return Rect(round(x), round(y), max(1, round(w)), max(1, round(h)))


class Glass:
    """The window is on the screen only while there is something to see or the AI is at work."""

    def __init__(self, kit: Kit, system: System, on_blank: Callable[[], None] = lambda: None):
        self._kit, self._on_blank = kit, on_blank   # on_blank: the last drawing has gone, perhaps with a click of theirs
        self._words: dict[str, Any] = {}    # what a page that had to be loaded again has to be told
        self._colours: dict[str, Any] = {}
        self._size: dict[str, int] = {}
        self._moving, self._removable = False, True
        self._blank = True                  # nothing is drawn at the moment
        self._marks = 0                     # how often something was drawn
        self._later: Timer | None = None    # puts the window on the screen
        self._spots: list[dict] = []        # the small x's, the only places where this window takes the mouse
        self._aside = False                 # not even there: the clicks of the AI go through it
        self._goal = (0.0, 0.0)             # where the AI sends the pointer
        self._follow_until = 0.0
        self._pointer: tuple[float, float] | None = None    # where the mouse was when we last looked, while we look
        self._still = 0                     # how many looks in a row the mouse has not moved
        self.page = Page(kit, system.View, "draw", self._from_page, self._tell_everything, exact=True)
        self.host = system.GlassHost(kit, self.page.view)
        when_screen_changes(kit, self.fit)
        self.fit()

    # ---------------------------------------------------------------- for the app

    def words(self, words: dict[str, str], language: str) -> None:
        self._words = {"words": words, "language": language}
        self.page.send("words", **self._words)

    def colours(self, theme: dict) -> None:
        self._colours = theme
        self.page.send("colours", **theme)

    def avoid(self, rects: list[dict]) -> None:
        """Where the bar is: notes are not put there."""
        self.page.send("avoid", rects=rects)

    def mode(self, moving: bool, removable: bool) -> None:
        """moving: the AI has its hands on the mouse. removable: the drawings may show their small x."""
        self._moving, self._removable = moving, removable
        self.page.send("mode", moving=moving, removable=removable)
        self._show_or_hide()

    def mark(self, ops: list[dict]) -> int:
        """Draw. Returns how many of the drawings made no sense."""
        good = [op for raw in ops if (op := shape(raw))]
        if good:
            if self.host.visible() and self.host.below_a_menu():
                self.host.hide()            # GNOME draws menus and this window in the order in which they came, whatever is raised
            self._show()                    # later: a ring around a line of a menu would be hidden behind the menu
            mouse = self._kit.pointer()
            self._marks += 1
            self.page.send("mark", ops=good, mouse={"x": mouse.x, "y": mouse.y}, n=self._marks)
        return len(ops) - len(good)

    def unmark(self) -> None:
        self.page.send("unmark")

    def pointer(self, x: float, y: float, kind: str, label: str) -> None:
        """The AI is about to do something at x, y. The arrowhead follows the real pointer on its way there; we look
        at the pointer only as long as that lasts."""
        self._show()
        self.page.send("pointer", x=x, y=y, kind=kind, label=label)
        self._goal = (x, y)
        self._follow_until = monotonic() + FOLLOW
        if self._pointer is None:
            self._still = 0
            self._follow()
            self._kit.every(FRAME, self._follow)

    def let_through(self, on: bool) -> None:
        """The AI is about to click on what lies below."""
        self._aside = on
        self._take_input(self._spots)

    def fit(self) -> None:
        """The screen has changed, or it is another one."""
        w, h = self.host.fit()
        self._size = {"w": w, "h": h}
        self.page.send("size", **self._size)
        self._take_input(self._spots)       # with the new scale

    # ---------------------------------------------------------------- inside

    def _follow(self) -> bool:
        x, y, _ = self._kit.pointer()
        self._still = self._still + 1 if (x, y) == self._pointer else 0
        if not self._still:
            self._pointer = x, y
            self.page.send("at", x=x, y=y)
        there = abs(x - self._goal[0]) < 2 and abs(y - self._goal[1]) < 2
        if (there and self._still > 5) or monotonic() > self._follow_until:
            self._pointer = None
            return False
        return True

    def _from_page(self, name: str, p: dict) -> None:
        if name == "spots":
            self._take_input(p["rects"])
        elif name == "empty":
            if p["on"] and p.get("marks", self._marks) != self._marks:
                return                      # the arrowhead has gone, and a drawing is on its way: the bar must not come back below the person's mouse
            self._blank = p["on"]
            self._show_or_hide()
            if self._blank:
                self._on_blank()

    def _tell_everything(self) -> None:
        self._blank, self._marks = True, 0
        self._take_input([])
        self.page.send("words", **self._words)
        self.page.send("colours", **self._colours)
        self.page.send("size", **self._size)
        self.mode(self._moving, self._removable)

    def _show_or_hide(self) -> None:
        if not self._blank:
            self._show()
        elif self._moving:
            if not self._later and not self.host.visible():
                self._later = self._kit.after(LATER, self._show)
        else:
            self._not_later()
            self.host.hide()

    def _show(self) -> None:
        self._not_later()
        if not self.host.visible():
            self._take_input(self._spots)   # again, to be sure: a whole screen that swallows the mouse would be a disaster
        self.host.show()

    def _not_later(self) -> None:
        if self._later:
            self._later.cancel()
            self._later = None

    def _take_input(self, rects: list[dict]) -> None:
        self._spots = rects
        self.host.take_input([] if self._aside else rects)
