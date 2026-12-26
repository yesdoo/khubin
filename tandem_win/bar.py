"""The window of the bar: where it sits, which parts of it can be seen and take the mouse, and when it has the keyboard.

The window has one fixed size and is cut into shape: outside the shapes that the page reports it does not exist, neither for the eye
nor for the mouse, a finger or the AI. That is decided by Windows itself for every single click, so nothing can come too late, as it
would if we switched something on and off while the mouse moves. The price: a shadow ends where the window ends. So there is only a
thin one, see RING and the class "cut" in the style sheet.
"""
from __future__ import annotations

import ctypes as C
import math
from typing import Callable

from . import front, pixels, places
from . import win32 as w
from .com import RECT
from .loop import Loop, Rect, Window, animations_on, log, monitor, mouse
from .places import SLOTS
from .webview2 import CLEAR, INK, Page, Runtime

FRAME = 16                                  # ms between two looks at the mouse while something follows it
SETTLED = 400                               # ms after which Windows has made up its mind about a screen that has changed
RING = 3                                    # css px around each shape that still belong to the window: there its round edge ends
                                            # softly, and the thin shadow fits in
GLIDE = 11                                  # pictures that the bar takes to its other place
BACK_AFTER = 3000                           # ms after the last drawing has gone; in a lesson the next one often comes soon


def region(rects: list[Rect]) -> int:
    """These rectangles, from top to bottom, as a region of Windows."""
    data = bytes(w.RGNDATAHEADER(C.sizeof(w.RGNDATAHEADER), w.RDH_RECTANGLES, len(rects), len(rects) * C.sizeof(RECT),
                                 RECT(min(r.x for r in rects), min(r.y for r in rects), max(r.x + r.w for r in rects), max(r.y + r.h for r in rects))))
    data += b"".join(bytes(RECT(r.x, r.y, r.x + r.w, r.y + r.h)) for r in rects)
    return w.ExtCreateRegion(None, len(data), data)


def cut(hwnd: int, shapes: list[list[Rect]]) -> None:
    """Leave only these shapes of the window. No shapes: nothing is left. (Without any region the whole window would be there.)"""
    whole = w.CreateRectRgn(0, 0, 0, 0)
    for shape in filter(None, shapes):
        part = region(shape)
        w.CombineRgn(whole, whole, part, w.RGN_OR)
        w.DeleteObject(part)
    if not w.SetWindowRgn(hwnd, whole, True):               # from now on it belongs to Windows
        w.DeleteObject(whole)


class BarWindow(Window):
    """solid: for a computer without a usable graphics card. There a page cannot be see-through; then the window is as it always was
    in Windows, the page has our own opaque background, and the shapes are cut exactly."""

    def __init__(self, loop: Loop, runtime: Runtime, receive: Callable[[str, dict], None], lost: Callable[[], None],
                 on_focus: Callable[[bool, bool], None], on_place: Callable[[str], None], on_scale: Callable[[float], None], solid: bool = False):
        # Stays on top, is missing in the taskbar and in Alt+Tab, does not take the keyboard when it is clicked. The last one: what
        # is see-through in the page is see-through on the screen. It can only be said when the window is made.
        super().__init__("Tandem", w.WS_POPUP, w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | (0 if solid else w.WS_EX_NOREDIRECTIONBITMAP))
        self._loop, self._on_focus, self._on_place, self._on_scale, self.solid = loop, on_focus, on_place, on_scale, solid
        self.at = 0.5                       # where along the top: 0 is the left end, 1 the right end
        self.slot = "center"                # the place it remembers
        self.focused = False
        self.rects: list[dict] = []         # the parts that can be seen, in css px
        self._home: float | None = None     # where it belongs while it makes room for a drawing
        self._gliding = self._returning = 0     # timers
        self.before = 0                     # the window that had the keyboard before us
        self._k = 0.0                       # real pixels per css px
        self.look(w.DWMWA_TRANSITIONS_FORCEDISABLED, 1)
        self.look(w.DWMWA_WINDOW_CORNER_PREFERENCE, w.DWMWCP_DONOTROUND)
        self.page = Page("bar", runtime, self.hwnd, receive, lost, loop.call, colour=INK if solid else CLEAR, exact=True)
        loop.listeners.append(self._on_desktop)
        self._hear = w.WINEVENTPROC(self._on_front)         # kept, because Windows only has its address
        w.SetWinEventHook(w.EVENT_SYSTEM_FOREGROUND, w.EVENT_SYSTEM_FOREGROUND, None, self._hear, 0, 0, w.WINEVENT_OUTOFCONTEXT)
        self.take_input([])
        self.place()

    # ---- showing

    def show(self) -> None:
        if not self.visible:
            self.place()
            self.page.show(True)
            w.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE)
        self.raise_()

    def hide(self) -> None:
        w.ShowWindow(self.hwnd, w.SW_HIDE)
        self.page.show(False)

    def take_input(self, rects: list[dict]) -> None:
        """The page has a new shape. While it changes, the page names the old and the new one, so nothing is cut off."""
        self.rects = rects
        k, ring = self._k or self.scale, 0 if self.solid else RING
        shapes = []
        for r in rects:
            left, top = math.floor((r["x"] - ring) * k), math.floor((r["y"] - ring) * k)
            right, bottom = math.ceil((r["x"] + r["w"] + ring) * k), math.ceil((r["y"] + r["h"] + ring) * k)
            shapes.append([Rect(*q) for q in places.rounded(left, top, right - left, bottom - top, round((r.get("r", 0) + ring) * k))])
        cut(self.hwnd, shapes)

    def can_be_seen(self, colour: pixels.Colour) -> bool | None:
        """Is the capsule on the screen, in its colour? None when nobody can tell at the moment."""
        if not self.visible or not self.rects:
            return None
        r, me, k = self.rects[0], self.rect(), self._k
        x = round(me.x + (r["x"] + r["w"] / 2) * k)
        inside, above = (round(me.y + (r["y"] + y) * k) for y in (4, -6))       # over the words, and outside of the window's shape
        if w.GetAncestor(w.WindowFromPoint(w.POINT(x, inside)), w.GA_ROOT) != self.hwnd:
            return None                     # somebody else is in front of us
        here, there = (pixels.look(Rect(x, y, 1, 1)) for y in (inside, above))
        if not here or not there:
            return None                     # the screen is locked
        ours = pixels.alike(here[0], colour)
        return None if ours and pixels.alike(there[0], colour) else ours        # in front of a dark window that proves nothing

    # ---- where it sits. All of this is the same on every system, only the last step is not

    def _screen(self) -> tuple[places.Rect, places.Rect, float]:
        m = monitor()
        return *(places.Rect(*(round(v / m.scale) for v in r)) for r in (m.whole, m.free)), m.scale

    def position(self) -> tuple[float, float]:
        me = self.rect()
        return me.x / self._k, me.y / self._k

    def put(self, slot: str) -> None:
        """Go to one of the three places. A bar that was dragged a little beside its place stays where it is."""
        if slot != self.slot and slot in SLOTS:
            self._stay()
            self.slot, self.at = slot, SLOTS[slot]
            self.place()

    def place(self) -> None:
        whole, free, k = self._screen()
        x, y = places.corner(self.at, whole, free)
        size = math.ceil(places.WIDTH * k), math.ceil(places.HEIGHT * k)
        self.move(Rect(round(x * k), round(y * k), *size))
        if k != self._k:
            before, self._k = self._k, k
            self.page.resize(*size, k)
            self.take_input(self.rects)
            if before:
                self._on_scale(k)
        self.page.send("anchor", at=self.at)

    def _fit(self) -> bool:
        self.place()
        return False

    def make_room(self, spots: list[places.Rect], card: bool = False) -> places.Rect:
        """These places are pointed at, so the person has to see them, and may have to click there. Go to that end of the screen
        where we hide the least of them. Returns what we may cover there."""
        whole, free, _k = self._screen()
        home = self.at if self._home is None else self._home
        best = places.best(spots, home, whole, free, card)
        if self._returning:
            self._loop.cancel(self._returning)
            self._returning = 0
        if best != self.at:
            self._home = home if best != home else None
            self._glide(best)
        return places.room(best, whole, free, card)

    def come_back(self) -> None:
        """Nothing is drawn any more."""
        if self._home is not None and not self._returning:
            self._returning = self._loop.after(BACK_AFTER, self._go_home)

    def _go_home(self) -> bool:
        self._returning, home, self._home = 0, self._home, None
        self._glide(home)
        return False

    def _glide(self, to: float) -> None:
        if self._gliding:
            self._loop.cancel(self._gliding)
            self._gliding = 0
        start, steps = self.at, iter(range(1, GLIDE + 1))
        if not self.visible or not animations_on():
            steps = iter([GLIDE])

        def step() -> bool:
            p = next(steps, GLIDE) / GLIDE
            self.at = to if p == 1 else start + (to - start) * p * p * (3 - 2 * p)
            self.place()
            if p == 1:
                self._gliding = 0
            return p < 1
        if step():
            self._gliding = self._loop.after(FRAME, step)

    def _stay(self) -> None:
        """They have moved it themselves."""
        for timer in (self._gliding, self._returning):
            if timer:
                self._loop.cancel(timer)
        self._gliding = self._returning = 0
        self._home = None

    def drag(self, grip: float, width: float) -> None:
        """Follow the mouse along the top until the button is let go; then remember the nearest place."""
        self._stay()
        whole, free, k = self._screen()

        def follow() -> bool:
            x, _y, pressed = mouse()
            self.at = places.dragged(x / k, grip, width, whole, free)
            if not pressed:
                self.slot, there = min(SLOTS.items(), key=lambda s: abs(s[1] - self.at))
                if abs(there - self.at) < 0.05:
                    self.at = there         # close enough: sit exactly in the place
                self._on_place(self.slot)
            self.place()
            return pressed

        self._loop.after(FRAME, follow)

    # ---- the keyboard

    def take_focus(self, age: float = 0) -> None:
        """Only on the person's own wish: they clicked into a text field, used the shortcut, or started us so many seconds ago.
        Whoever goes on writing a letter while we start must not find half of it in our bar."""
        if age and front.used_since(age):
            return self._on_focus(False, False)
        now = front.in_front()
        if now and now != self.hwnd and not front.is_ours(now):
            self.before = now
        if self.visible and front.to_front(self.hwnd):
            self.page.focus()
        else:
            log("the bar did not get the keyboard")
        self._look()
        if not self.focused:
            self._on_focus(False, False)

    def drop_focus(self) -> None:
        """Give the keyboard back to the program that had it."""
        if front.in_front() == self.hwnd:
            front.give_back(self.before)
        self._look()

    def _look(self) -> None:
        """Only this counts: a click on our page makes our window the active one of our own input, although the program below keeps
        the keyboard. So a message that says "you are active" proves nothing."""
        on = front.in_front() == self.hwnd
        if on != self.focused:
            self.focused = on
            if on:
                self.page.focus()
            self._on_focus(on, False)

    def _pass_on(self) -> None:
        if front.in_front() == self.hwnd:
            self.page.focus()

    def _on_front(self, _hook: int, _event: int, hwnd: int | None, *_: int) -> None:
        """Some window has come to the front, ours or another one."""
        if hwnd and hwnd != self.hwnd and not front.is_ours(hwnd):
            self.before = hwnd
        self._loop.call(self._look)         # Windows is in the middle of it

    def step_aside(self, on: bool) -> None:
        """For a click of the AI on something that lies below the bar: it goes through us. The picture does not change."""
        both = w.WS_EX_TRANSPARENT | w.WS_EX_LAYERED
        self.style(on=both) if on else self.style(off=both)
        if on:
            w.SetLayeredWindowAttributes(self.hwnd, 0, 255, w.LWA_ALPHA)

    # ---- messages

    def _on_desktop(self, message: int, _wide: int, _long: int) -> None:
        """A monitor, its resolution or its scale has changed, or the taskbar has moved."""
        if message in (w.WM_DISPLAYCHANGE, w.WM_SETTINGCHANGE):
            self._loop.call(self._fit)
            self._loop.after(SETTLED, self._fit)

    def on_message(self, message: int, _wide: int, _long: int) -> int | None:
        if message == w.WM_MOUSEACTIVATE:
            return w.MA_NOACTIVATE
        if message == w.WM_MOVE:
            self.page.moved()
        elif message == w.WM_ACTIVATE:
            self._loop.call(self._look)
        elif message == w.WM_SETFOCUS:      # Windows gives the keyboard to our window itself. Where it is needed is in the page
            self._loop.call(self._pass_on)
        elif message == w.WM_DPICHANGED:
            self._loop.call(self._fit)
            return 0
        elif message == w.WM_ERASEBKGND:
            return 1
        elif message == w.WM_CLOSE:         # Alt+F4 while somebody writes into the bar
            return 0
        return None
