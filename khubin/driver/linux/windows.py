"""The windows on the screen: which there are, which is in front, which one a click reaches, and bringing one forward.

Sizes are what one sees, without the invisible border that holds the shadow. Places are counted as the connection does it: a
View from the corner of the monitor in use, a plain Display over all monitors.
"""
from __future__ import annotations

import ctypes as C
import select
import time
from typing import Container, NamedTuple

from ..system import Rect, inside
from . import x11
from .monitors import free_area
from .x11 import Display

CORNER = 50             # css px: how far the button that closes a window reaches into it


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

    @property
    def id(self) -> int:
        """What the shared part of the driver calls it."""
        return self.xid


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
    x11.X.XTranslateCoordinates(d.p, d.root, d.root, *d.on_root(x, y), C.byref(ax), C.byref(ay), C.byref(child))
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
    area = free_area(d)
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
        a = d.atom("_KHUBIN_CLOCK")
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
