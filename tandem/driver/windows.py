"""The windows on the screen: which there are, which is in front, which one a click reaches, and bringing one forward.

Sizes are what one sees, without the invisible border that holds the shadow. All places are pixels of the screen.
"""
from __future__ import annotations

import ctypes as C
import select
import time
from contextlib import contextmanager
from typing import Container, Iterable, Iterator, NamedTuple

from . import x11
from .x11 import Display

Rect = tuple[int, int, int, int]
CORNER = 50             # css px: how far the button that closes a window reaches into it
WITHOUT_KEYBOARD = 0.4  # seconds until a new window that did not get the keyboard is given it


class Window(NamedTuple):
    xid: int
    title: str
    instance: str       # the two halves of WM_CLASS
    cls: str
    app_id: str         # GTK programs say which desktop file they are
    pid: int
    rect: Rect          # what one sees: without the invisible border that holds the shadow

    @property
    def app(self) -> str:
        """What the core calls the program."""
        return self.cls or self.instance


def inside(r: Rect, x: float, y: float) -> bool:
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


def visible_rect(d: Display, xid: int) -> Rect | None:
    a, at = d.attributes(xid), d.origin(xid)
    if a is None or at is None:
        return None
    left, right, top, bottom = (d.numbers(xid, "_GTK_FRAME_EXTENTS") + [0] * 4)[:4]
    return at[0] + left, at[1] + top, a.width - left - right, a.height - top - bottom


def describe(d: Display, xid: int) -> Window | None:
    """None when there is no such window, or no longer."""
    rect = visible_rect(d, xid) if xid else None
    if rect is None:
        return None
    instance, _, cls = d.text(xid, "WM_CLASS").rstrip("\0").partition("\0")
    pid = d.numbers(xid, "_NET_WM_PID")
    return Window(xid, title_of(d, xid), instance, cls, d.text(xid, "_GTK_APPLICATION_ID"),
                  pid[0] if pid else 0, rect)


def title_of(d: Display, xid: int) -> str:
    return d.text(xid, "_NET_WM_NAME", "WM_NAME") if xid else ""


def clients(d: Display) -> list[int]:
    """The windows of programs, topmost first."""
    return (d.numbers(d.root, "_NET_CLIENT_LIST_STACKING") or d.numbers(d.root, "_NET_CLIENT_LIST"))[::-1]


def active(d: Display) -> int:
    """The window that has the keyboard, 0 when the desktop itself has it (a menu of GNOME, the overview after the first letter)."""
    return (d.numbers(d.root, "_NET_ACTIVE_WINDOW") or [0])[0]


def top_at(d: Display, x: int, y: int, skip: Container[int] = ()) -> int:
    """The window directly below the root that a click at this point reaches, as if those in `skip` were not there.
    0 when there is none."""
    ax, ay, child = C.c_int(), C.c_int(), C.c_ulong()
    x11.X.XTranslateCoordinates(d.p, d.root, d.root, x, y, C.byref(ax), C.byref(ay), C.byref(child))
    if child.value not in skip:
        return child.value              # the server knows best: it also minds the shapes of windows
    for w in reversed(d.children(d.root)):
        a = d.attributes(w)
        if w in skip or a is None or a.map_state != x11.VIEWABLE:
            continue
        if inside((a.x, a.y, a.width, a.height), x, y) and any(inside(r, x - a.x, y - a.y) for r in input_shape(d, w)):
            return w
    return 0


def client_in(d: Display, top: int, x: int, y: int) -> int:
    """The program's window at a point of `top`: itself, or the one inside the frame that GNOME draws around old
    programs, or that frame when the point is on its title bar. 0 when `top` is a menu or belongs to the desktop."""
    if d.prop(top, "WM_STATE"):
        return top
    for child in d.children(top):
        for w in (child, *d.children(child)):
            if d.prop(w, "WM_STATE"):
                r = visible_rect(d, w)
                return w if r and inside(r, x, y) else top
    return 0


def on_dock(d: Display, x: int, y: int) -> bool:
    """Whether a point lies on the bar with the programs: a strip that maximised windows leave free, other than the panel
    at the top."""
    area = d.numbers(d.root, "_NET_WORKAREA")[:4]
    if len(area) < 4 or not area[2]:
        return False
    left, top, width, height = area
    return y >= top and (x < left or x >= left + width or y >= top + height)


def closed_by(d: Display, x: int, y: int, scale: float) -> int:
    """The window that a click here most likely closes: the one whose upper right corner this is. 0 when there is none."""
    reach = round(CORNER * scale)
    for w in clients(d):
        r = visible_rect(d, w)
        if r is None or not is_shown(d, w):
            continue
        left, right, top, _ = (d.numbers(w, "_NET_FRAME_EXTENTS") + [0] * 4)[:4]        # the title bar GNOME gives old programs
        x1, y0 = r[0] + r[2] + right, r[1] - top
        if r[0] - left <= x < x1 and y0 <= y < r[1] + r[3]:
            return w if y - y0 < reach and x1 - x <= reach else 0
    return 0


def activate(d: Display, xid: int, wait: float = 1.0) -> bool:
    """Bring a window to the front and give it the keyboard. True once the window manager has done it."""
    # GNOME refuses the keyboard to a request that is older than the last key or click it has seen, and the AI's own
    # input counts. So the request carries the server's time of this very moment, and says that it comes from a tool
    # the person uses (2), not from a program that wants attention (1).
    d.message(xid, "_NET_ACTIVE_WINDOW", 2, _server_time(d), 0)
    until = time.monotonic() + wait
    while time.monotonic() < until:
        if active(d) == xid:
            return True
        time.sleep(0.01)
    return active(d) == xid


def _server_time(d: Display) -> int:
    """The X server's clock. It only tells the time with an event, so a tiny window that is never shown changes itself."""
    w = x11.X.XCreateSimpleWindow(d.p, d.root, -1, -1, 1, 1, 0, 0, 0)
    try:
        x11.X.XSelectInput(d.p, w, x11.PROPERTY_CHANGE)
        a = d.atom("_TANDEM_CLOCK")
        x11.X.XChangeProperty(d.p, w, a, a, 8, 2, b"", 0)
        d.flush()
        event, until = x11.XEvent(), time.monotonic() + 1.0
        while (left := until - time.monotonic()) > 0:
            while x11.X.XPending(d.p):
                x11.X.XNextEvent(d.p, C.byref(event))
                if event.type == x11.PROPERTY_NOTIFY and event.property.window == w:
                    return event.property.time
            select.select([d.fd], [], [], left)
        return 0
    finally:
        x11.X.XDestroyWindow(d.p, w)


def windows(d: Display) -> list[Window]:
    """What is open, topmost first."""
    return [w for xid in clients(d) if (w := describe(d, xid))]


# ------------------------------------------------------------------ our own windows


class Own:
    """Tandem's own windows. The AI neither sees them nor clicks on them, and what happens in them is no takeover."""

    def __init__(self) -> None:
        self.windows: frozenset[int] = frozenset()
        self.bars: tuple[int, ...] = ()
        self.overlay = 0
        self.last_front = 0             # the program that had the keyboard before one of ours took it

    def set(self, windows: Iterable[int], bars: Iterable[int], overlay: int) -> None:
        self.bars = tuple(b for b in bars if b)
        self.overlay = overlay or 0
        self.windows = frozenset(w for w in (*windows, *self.bars, self.overlay) if w)

    def is_at(self, d: Display, x: int, y: int) -> bool:
        """Is one of our ordinary windows there, the settings for instance? They are for the person only. The bar and the
        drawings do not count: what goes to them is meant for the program below."""
        floating = {*self.bars, self.overlay}
        ordinary = self.windows - floating
        top = top_at(d, x, y, floating) if ordinary else 0
        return bool(top) and (top in ordinary or top in {d.toplevel(w) for w in ordinary})      # GNOME draws a frame around it

    def have_keyboard(self, d: Display) -> bool:
        """Does one of our windows get the keys at this very moment? GNOME says so only some milliseconds later."""
        at, revert = C.c_ulong(), C.c_int()
        x11.X.XGetInputFocus(d.p, C.byref(at), C.byref(revert))
        window = at.value                       # often a part of a window
        while window not in (0, 1, d.root):
            if window in self.windows:
                return True
            window = d.parent(window)
        return False

    def front(self, d: Display) -> int:
        """The program window in front, as if ours were not there; 0 when the desktop itself has the keyboard."""
        now = active(d)
        if now not in self.windows:
            return now
        theirs = [w for w in clients(d) if w not in self.windows and is_shown(d, w)]
        return self.last_front if self.last_front in theirs else next(iter(theirs), 0)

    def shapes(self, d: Display) -> list[Rect]:
        """Where our bar can be seen (its window is larger than what it shows)."""
        out = []
        for bar in self.bars:
            a = d.attributes(bar)
            if a is None or a.map_state != x11.VIEWABLE:
                continue
            at = d.origin(bar) or (a.x, a.y)
            out += [(at[0] + r[0], at[1] + r[1], r[2], r[3]) for r in input_shape(d, bar)]
        return out

    @contextmanager
    def aside(self, d: Display, x: int, y: int) -> Iterator[None]:
        """For the length of the block a click at this point goes through our windows to what is below them."""
        moved = []
        for _ in range(4):
            top = top_at(d, x, y)
            if top not in self.windows:
                break
            moved.append((top, input_shape(d, top)))
            x11.EXT.XShapeCombineRectangles(d.p, top, x11.SHAPE_INPUT, 0, 0, None, 0, x11.SHAPE_SET, 0)
            d.sync()
        try:
            yield
        finally:
            for window, shape in moved:
                if input_shape(d, window):
                    continue                    # it has shown something else since then, and has said itself what takes clicks
                rects = (x11.Rectangle * len(shape))(*[x11.Rectangle(*r) for r in shape])
                x11.EXT.XShapeCombineRectangles(d.p, window, x11.SHAPE_INPUT, 0, 0, rects, len(shape), x11.SHAPE_SET, 0)
            if moved:
                d.sync()

    def bring_forward(self, d: Display, x: int, y: int) -> None:
        """Before a click through one of ours: the window below comes to the front, as it would with the click. GNOME keeps a click on
        any other window until it has done that, and only then lets it go on. By that time ours would be in its place again."""
        if top_at(d, x, y) not in self.windows:
            return
        top = top_at(d, x, y, self.windows)
        below = next((w for w in clients(d) if top in (w, d.toplevel(w))), 0)
        if below and below != active(d):
            activate(d, below, 0.3)

    def give_back(self, d: Display) -> None:
        """If one of ours has the keyboard, the program that had it before gets it again."""
        if active(d) in self.windows and (front := self.front(d)):
            activate(d, front)


def input_shape(d: Display, window: int) -> list[Rect]:
    """The parts of a window that take clicks, relative to it. None at all: clicks go through."""
    count, order = C.c_int(), C.c_int()
    shape = x11.EXT.XShapeGetRectangles(d.p, window, x11.SHAPE_INPUT, C.byref(count), C.byref(order))
    if not shape:
        return []
    try:
        return [(r.x, r.y, r.width, r.height) for r in shape[:count.value]]
    finally:
        x11.X.XFree(shape)


def is_shown(d: Display, window: int) -> bool:
    """Not minimised and not on another workspace."""
    if d.atom("_NET_WM_STATE_HIDDEN") in d.numbers(window, "_NET_WM_STATE"):
        return False
    here, its = d.numbers(d.root, "_NET_CURRENT_DESKTOP"), d.numbers(window, "_NET_WM_DESKTOP")
    return not here or not its or its[0] in (here[0], 0xFFFFFFFF)
