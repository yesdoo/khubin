"""Which program a window belongs to, and which accessible objects stand for the window and the menus it has open."""
from __future__ import annotations

from typing import Generator

from ..a11y_items import Box, overlap
from ..a11y_roles import S
from . import windows
from .a11y_bus import APPLICATION, DAEMON, REGISTRY, SOON, Bus, Call, Patient, Ref, as_bits, as_refs, ask, extents, kids, prop, state
from .a11y_tree import App, Surface
from .windows import Window
from .x11 import VIEWABLE, Display

FRAMES = "mutter-x11-fram"  # the kernel keeps 15 letters of a program's name


class Programs:
    def __init__(self, display: Display, bus: Bus):
        self.display, self.bus = display, bus
        self._programs: dict[str, tuple[int, Ref]] = {}         # name on the bus -> (process, root object)
        self._apps: dict[str, App] = {}

    def forget(self, name: str) -> None:
        self._programs.pop(name, None)
        self._apps.pop(name, None)

    # ---- which program

    def _look_around(self) -> Generator[list[Call], list, None]:
        """Bring the list of programs on the bus up to date."""
        roots = as_refs((yield [kids(REGISTRY)])[0])
        fresh = [r for r in roots if r[0] not in self._programs]
        if fresh:
            pids = yield [ask(DAEMON, DAEMON[0], "GetConnectionUnixProcessID", "s", r[0]) for r in fresh]
            self._programs |= {r[0]: (int(p), r) for r, p in zip(fresh, pids) if p}

    def find(self, window: Window) -> Generator[list[Call], list, App | None]:
        """The program of a window."""
        yield from self._look_around()
        mine = next((r for pid, r in self._programs.values() if pid == window.pid), None)
        if mine is None and window.title:
            # A program in a sandbox may not know its real process number. Its window's title is the same everywhere, but
            # the program that draws GNOME's title bars uses it too.
            others = [r for pid, r in self._programs.values() if not self.bus.silent(r[0]) and process_name(pid) != FRAMES]
            tops = [(r, k) for r, answer in zip(others, (yield Patient([kids(r) for r in others], SOON))) for k in as_refs(answer)[:20]]
            names = yield Patient([prop(k, "Name") for _, k in tops], SOON)
            mine = next((r for (r, _), name in zip(tops, names) if str(name or "") == window.title), None)
        return (yield from self._about(mine)) if mine else None

    def shell(self) -> Generator[list[Call], list, App | None]:
        """GNOME Shell: the bar, the dock, the overview, and its own menus and dialogs."""
        yield from self._look_around()
        mine = next((r for pid, r in self._programs.values() if process_name(pid) == "gnome-shell"), None)
        return (yield from self._about(mine)) if mine else None

    def _about(self, ref: Ref) -> Generator[list[Call], list, App | None]:
        if self.bus.silent(ref[0]) and (yield Patient([state(ref)], SOON))[0] is None:
            return None                     # it hangs: no use in waiting out the whole time
        if ref[0] not in self._apps:
            name, toolkit, version = yield [prop(ref, "Name"), prop(ref, "ToolkitName", APPLICATION), prop(ref, "Version", APPLICATION)]
            if name is None:
                return None
            self._apps[ref[0]] = App(str(name), ref, nested=toolkit == "GTK" and str(version or "").startswith("4"),
                                     vcl=str(name).startswith("soffice"), shell=name == "gnome-shell", gecko=toolkit == "Gecko")
        return self._apps[ref[0]]

    # ---- which windows of it

    def popups(self, xid: int) -> list[Box]:
        """The menus and lists the program of this window has open: windows the window manager does not manage."""
        d, found = self.display, []
        for w in d.children(d.root):
            if w != xid and same_client(w, xid):
                a = d.attributes(w)
                if a and a.override_redirect and a.map_state == VIEWABLE and a.width > 16 and a.height > 16 \
                        and d.atom("_NET_WM_WINDOW_TYPE_TOOLTIP") not in d.numbers(w, "_NET_WM_WINDOW_TYPE"):
                    found.append((a.x, a.y, a.width, a.height))
        return found

    def above(self, xid: int, skip: set[int]) -> list[Box]:
        """Other windows that lie over this one."""
        found = []
        for w in windows.clients(self.display):             # topmost first
            if w == xid:
                return found
            if w not in skip and windows.is_shown(self.display, w) and (r := windows.visible_rect(self.display, w)):
                found.append(r)
        return []

    def surfaces(self, app: App, window: Window, popups: list[Box]) -> Generator[list[Call], list, list[Surface]]:
        """The accessible objects behind an X window and its popups. The window comes first."""
        tops = as_refs((yield [kids(app.root)])[0])
        answers = yield [c for t in tops for c in (prop(t, "Name"), state(t), extents(t))]
        attributes = self.display.attributes(window.xid)
        whole = attributes.width if attributes else 0
        known = [(t, str(name or ""), as_bits(st), raw) for t, name, st, raw in zip(tops, *(answers[i::3] for i in range(3)))
                 if raw is not None and raw[2] > 1]
        ranked, in_front = [], window.xid == windows.active(self.display)
        for t, name, st, raw in known:
            scale = window_scale(raw[2], window.rect[2], whole)
            wide = abs(raw[2] * scale - window.rect[2]) < 130 * scale       # give or take the shadow
            placed = not app.nested and abs((raw[0] + raw[2]) * scale - window.rect[0] - window.rect[2]) < 130 * scale
            score = 4 * (name == window.title) + 2 * wide + 2 * placed + (bool(st & S.ACTIVE) == in_front)
            # Two windows can have the same title, as when Files shows a folder twice.
            off = sum(abs(v * scale - w) for v, w in list(zip(raw, window.rect))[2 * app.nested:])
            ranked.append((score, -round(off / (8 * scale)), t, scale))
        ranked.sort(key=lambda r: r[:2], reverse=True)
        if not ranked or ranked[0][0] < 2 or app.nested and [r[:2] for r in ranked[:2]].count(ranked[0][:2]) > 1:
            return []                       # at least the title or the place must fit; and GTK 4 does not tell the place
        main, scale = ranked[0][2:]
        screen: Box = (0, 0, *self.display.size())
        surfaces = [Surface(main, *(window.rect[:2] if app.nested else (0, 0)), scale, overlap(window.rect, screen), real_points=app.gecko)]
        if not app.nested:                  # a popover of GTK 4 hangs in the tree of its window
            for t, _, _, raw in known:
                p = next((p for p in popups if all(abs(v * scale - q) <= 4 for v, q in zip(raw, p))), None)
                if p and t != main:
                    surfaces.append(Surface(t, 0, 0, scale, p, popup=True))
        return surfaces

    def panels(self, app: App) -> Generator[list[Call], list, list[Surface]]:
        """The shell has one window as large as the screen, and gives real pixels."""
        w, h = self.display.size()
        return [Surface(ref, 0, 0, 1.0, (0, 0, w, h)) for ref in as_refs((yield [kids(app.root)])[0])]

    def window_at(self, x: int, y: int, skip: set[int]) -> tuple[Window | None, Box | None]:
        """The window under a point and, if that is a menu or a list, its rectangle. (None, None) is the desktop's own."""
        d = self.display
        top = windows.top_at(d, x, y, skip)
        if not top:
            return None, None
        if client := windows.client_in(d, top, x, y):
            return windows.describe(d, client), None
        a = d.attributes(top)
        owner = next((c for c in windows.clients(d) if same_client(c, top)), 0)
        if a is None or not owner:
            return None, None
        return windows.describe(d, owner), (a.x, a.y, a.width, a.height)

    def front(self, skip: set[int]) -> Generator[list[Call], list, tuple[App | None, Window | None, bool]]:
        """The program in front, its window (None: the desktop itself), and whether it has the keyboard now. When one of
        ours has it, the program that will get it back counts."""
        d = self.display
        xid, holds = windows.active(d), True
        if xid in skip:
            xid = next((w for w in windows.clients(d) if w not in skip and windows.is_shown(d, w)), 0)
            holds = False
        window = windows.describe(d, xid) if xid else None
        if window is None and not holds:
            return None, None, False
        return (yield from (self.find(window) if window else self.shell())), window, holds


# ------------------------------------------------------------------ small things


def process_name(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/comm") as f:
            return f.read().strip()
    except OSError:
        return ""


def same_client(a: int, b: int) -> bool:
    """Do two windows belong to one program's connection? The server numbers the windows of each in one block."""
    return a >> 21 == b >> 21


def window_scale(reported: float, visible: float, whole: float) -> float:
    """Pixels per logical pixel of a window whose accessible object says it is `reported` wide.

    Some programs count the invisible border with the shadow, some do not: the right one gives a round number.
    """
    def off(scale: float) -> float:
        return abs(scale * 4 - round(scale * 4))
    scale = min((v / reported for v in (visible, whole) if v > 0), key=off, default=1.0)
    return round(scale * 4) / 4 if off(scale) < 0.08 and scale > 0.4 else scale
