"""The drawings: a sheet of glass over the whole screen, above the panel. The mouse goes through it, except at the small
x's that take a drawing away."""
from __future__ import annotations

import math
import re
import time
from typing import Any, Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .bridge import Page
from .windows import FRAME, Speck, really_leave, see_through, when_screen_changes
from .xlib import Desktop, Rect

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


def _whole_screen() -> tuple[int, int]:
    """The size of all monitors together, in css px."""
    d = Gdk.Display.get_default()
    boxes = [d.get_monitor(i).get_geometry() for i in range(d.get_n_monitors())]
    return max(b.x + b.width for b in boxes), max(b.y + b.height for b in boxes)


class Glass:
    """The window is on the screen only while there is something to see or the AI is at work."""

    def __init__(self, desktop: Desktop, speck: Speck, on_blank: Callable[[], None] = lambda: None):
        self._desktop, self._speck, self._on_blank = desktop, speck, on_blank   # on_blank: the last drawing has gone, perhaps with a click of theirs
        self._words: dict[str, Any] = {}    # what a page that had to be loaded again has to be told
        self._colours: dict[str, Any] = {}
        self._moving, self._removable = False, True
        self._blank = True                  # nothing is drawn at the moment
        self._later = 0                     # the timer that puts the window on the screen
        self._spots: list[dict] = []        # the small x's, the only places where this window takes the mouse
        self._goal = (0.0, 0.0)             # where the AI sends the pointer
        self._follow_until = 0.0
        self._pointer: tuple[int, int] | None = None    # where the mouse was when we last looked, while we look
        self._still = 0                     # how many looks in a row the mouse has not moved
        self._before_us: set[int] = set()   # the menus that were open when this window came: it lies above them
        w = self.window = Gtk.Window(type=Gtk.WindowType.POPUP)     # not managed: that puts it above the panel
        w.set_title("Tandem drawings")
        see_through(w)
        w.set_accept_focus(False)
        self.page = Page("draw", self._from_page, self._tell_everything, exact=True)
        self.page.view.connect("leave-notify-event", really_leave)
        w.add(self.page.view)
        self.page.view.show()
        when_screen_changes(w, self._refit)
        self._fit()
        w.realize()
        w.get_display().sync()              # the X server has to know the window before our other connection speaks of it
        self._take_input([])

    @property
    def xid(self) -> int:
        return self.window.get_window().get_xid()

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
            if self.window.get_visible() and self._desktop.menus() - self._before_us - {self.xid}:
                self.window.hide()          # GNOME draws menus and this window in the order in which they came, whatever is raised
            self._show()                    # later: a ring around a line of a menu would be hidden behind the menu
            k, mouse = self.window.get_scale_factor(), self._desktop.pointer()
            self.page.send("mark", ops=good, mouse={"x": mouse.x / k, "y": mouse.y / k})
        return len(ops) - len(good)

    def unmark(self) -> None:
        self.page.send("unmark")

    def pointer(self, x: float, y: float, kind: str, label: str) -> None:
        """The AI is about to do something at x, y. The arrowhead follows the real pointer on its way there; we look
        at the pointer only as long as that lasts."""
        self._show()
        self.page.send("pointer", x=x, y=y, kind=kind, label=label)
        self._goal = (x, y)
        self._follow_until = time.monotonic() + FOLLOW
        if self._pointer is None:
            self._still = 0
            self._follow()
            GLib.timeout_add(FRAME, self._follow)

    # ---------------------------------------------------------------- inside

    def _follow(self) -> bool:
        k = self.window.get_scale_factor()
        px, py, _ = self._desktop.pointer()
        self._still = self._still + 1 if (px, py) == self._pointer else 0
        if not self._still:
            self._pointer = px, py
            self.page.send("at", x=px / k, y=py / k)
        there = abs(px / k - self._goal[0]) < 2 and abs(py / k - self._goal[1]) < 2
        if (there and self._still > 5) or time.monotonic() > self._follow_until:
            self._pointer = None
            return False
        return True

    def _from_page(self, name: str, p: dict) -> None:
        if name == "spots":
            self._take_input(p["rects"])
        elif name == "empty":
            self._blank = p["on"]
            self._show_or_hide()
            if self._blank:
                self._on_blank()

    def _tell_everything(self) -> None:
        self._blank = True
        self._take_input([])
        self.page.send("words", **self._words)
        self.page.send("colours", **self._colours)
        self.page.send("size", **self._size)
        self.mode(self._moving, self._removable)

    def _show_or_hide(self) -> None:
        if not self._blank:
            self._show()
        elif self._moving:
            if not self._later and not self.window.get_visible():
                self._later = GLib.timeout_add(LATER, self._show)
        else:
            self._not_later()
            self.window.hide()

    def _show(self) -> bool:
        self._not_later()
        if not self.window.get_visible():
            self._take_input(self._spots)   # again, to be sure: a whole screen that swallows the mouse would be a disaster
            self._before_us = self._desktop.menus()
            self.window.show()
            self._speck.wake()
        self.window.get_window().raise_()   # menus are unmanaged too: whoever comes last is on top
        return False

    def _not_later(self) -> None:
        if self._later:
            GLib.source_remove(self._later)
            self._later = 0

    def _fit(self) -> None:
        width, height = _whole_screen()
        # One row short of the screen, because window managers take an unmanaged window of exactly that size for a
        # fullscreen program and may hide the panel.
        self.window.set_size_request(width, height - 1)
        self.window.resize(width, height - 1)
        self.window.move(0, 0)
        self._size = {"w": width, "h": height - 1}
        self.page.send("size", **self._size)

    def _refit(self) -> None:
        self._fit()
        self._take_input(self._spots)       # with the new scale

    def _take_input(self, rects: list[dict]) -> None:
        self._spots = rects
        k = self.window.get_scale_factor()
        self._desktop.take_input(self.xid, [Rect(*(round(r[n] * k) for n in "xywh")) for r in rects])
        if self.window.get_visible():
            self._speck.wake()
