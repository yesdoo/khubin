"""The drawings: a sheet of glass over the whole screen. The mouse always goes through it, everywhere, whatever the page does.

The small x's that take a drawing away are caught by a second window, which shows nothing and consists only of these places
(Catcher). So no mistake in a page can ever turn the glass into something that swallows every click.
"""
from __future__ import annotations

import ctypes as C
import math
import time
from typing import Any, Callable

from . import pixels
from . import win32 as w
from .bar import FRAME, SETTLED, cut
from .com import RECT
from .loop import Loop, Rect, Window, log, monitor, mouse
from .shapes import shape
from .webview2 import CLEAR, Page, Runtime

FOLLOW = 2.5                                # seconds to wait for the pointer to arrive where the AI sends it
LATER = 350                                 # ms: when a request begins, the bar changes its shape first
PROOF = Rect(0, 0, 96, 54)                  # real pixels: the corner in which the glass proves that it is see-through
BELOW, COLOURS = Rect(0, 0, 16, 8), ((0x4A, 0x4E, 0x56), (0x2A, 0x2E, 0x36))        # and what lies below it meanwhile
PAINTED = 250                               # ms in which the page has painted for certain


class Catcher(Window):
    """A window without any content (that is what WS_EX_NOREDIRECTIONBITMAP says of it), cut down to the small x's."""

    def __init__(self, say: Callable[..., None]):
        super().__init__("Tandem", w.WS_POPUP, w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | w.WS_EX_NOREDIRECTIONBITMAP)
        self._say, self._inside, self._k = say, False, 1.0
        self._spots: list[dict] = []

    def catch(self, spots: list[dict], area: Rect, k: float) -> None:
        self._spots, self._k = spots, k
        self.move(area)
        cut(self.hwnd, [[Rect(math.floor(r["x"] * k), math.floor(r["y"] * k), math.ceil(r["w"] * k), math.ceil(r["h"] * k))] for r in spots])
        w.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE if spots else w.SW_HIDE)
        if spots:
            self.raise_()

    def on_message(self, message: int, _wide: int, long: int) -> int | None:
        if message == w.WM_MOUSEACTIVATE:
            return w.MA_NOACTIVATE
        if message == w.WM_SETCURSOR:
            w.SetCursor(w.LoadCursorW(None, w.IDC_HAND))
            return 1
        x, y = w.signed_low(long) / self._k, w.signed_high(long) / self._k
        if message == w.WM_MOUSEMOVE:
            if not self._inside:            # Windows says once that the mouse has left, when it is asked to
                self._inside = True
                w.TrackMouseEvent(C.byref(w.TRACKMOUSEEVENT(C.sizeof(w.TRACKMOUSEEVENT), w.TME_LEAVE, self.hwnd, 0)))
            self._say("mouse", x=x, y=y)
        elif message == w.WM_MOUSELEAVE:
            self._inside = False
            self._say("mouse")
        elif message == w.WM_LBUTTONUP:
            self._say("press", x=x, y=y)
        else:
            return None
        return 0


class Sample(Window):
    """Two colours side by side in the corner of the screen. Through a glass that is see-through they can still be seen.

    Why not compare with what is on the screen anyway: when the glass turns black over a black desktop, nobody would notice."""

    def __init__(self) -> None:
        super().__init__("Tandem", w.WS_POPUP, w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE)
        self._brushes = [w.CreateSolidBrush(b << 16 | g << 8 | r) for r, g, b in COLOURS]
        self.move(BELOW)

    def on_message(self, message: int, wide: int, _long: int) -> int | None:
        if message != w.WM_ERASEBKGND:
            return None
        half = BELOW.w // 2
        for i, brush in enumerate(self._brushes):
            w.FillRect(wide, C.byref(RECT(i * half, 0, (i + 1) * half, BELOW.h)), brush)
        return 1

    def show(self, on: bool) -> None:
        w.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE if on else w.SW_HIDE)
        if on:
            w.UpdateWindow(self.hwnd)       # paints it now, not when there is nothing else to do
            self.raise_()

    @staticmethod
    def in_sight() -> bool:
        seen = pixels.look(BELOW, 2, 1)
        return bool(seen) and all(map(pixels.alike, seen, COLOURS))


class Glass(Window):
    """On the screen only while there is something to see or the AI is at work: a window of this size keeps full-screen videos and
    games from being shown without a detour."""

    def __init__(self, loop: Loop, runtime: Runtime, on_blank: Callable[[], None] = lambda: None):
        # LAYERED and TRANSPARENT together let the mouse through to other programs. TRANSPARENT and TOOLWINDOW also tell Chrome,
        # Edge and all programs built on them that they are not hidden below us; without that they would stop painting.
        super().__init__("Tandem drawings", w.WS_POPUP, w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE | w.WS_EX_NOREDIRECTIONBITMAP
                         | w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT)
        w.SetLayeredWindowAttributes(self.hwnd, 0, 255, w.LWA_ALPHA)
        w.SetPropW(self.hwnd, "NonRudeHWND", 1)             # we are no full-screen program: the taskbar stays, and so do notifications
        self.look(w.DWMWA_TRANSITIONS_FORCEDISABLED, 1)
        self._loop, self._on_blank = loop, on_blank
        self._words: dict[str, Any] = {}    # what a page that had to be loaded again has to be told
        self._colours: dict[str, Any] = {}
        self._moving, self._removable = False, True
        self._blank = True                  # nothing is drawn at the moment
        self._later = 0                     # the timer that puts the window on the screen
        self._spots: list[dict] = []
        self._goal = (0.0, 0.0)             # where the AI sends the pointer
        self._follow_until = 0.0
        self._pointer: tuple[int, int] | None = None    # where the mouse was when we last looked, while we look
        self._still = 0                     # how many looks in a row the mouse has not moved
        self._k, self._area = 1.0, Rect(0, 0, 0, 0)
        self.proved: bool | None = None     # see-through? None: nobody has looked yet, so it stays away
        self.page = Page("draw", runtime, self.hwnd, self._from_page, self._tell_everything, loop.call, colour=CLEAR, exact=True)
        self.catcher, self._sample = Catcher(self.page.send), Sample()
        loop.listeners.append(self._on_desktop)
        self._fit()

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
            self._show()
            x, y, _ = mouse()
            self.page.send("mark", ops=good, mouse={"x": (x - self._area.x) / self._k, "y": (y - self._area.y) / self._k})
        return len(ops) - len(good)

    def unmark(self) -> None:
        self.page.send("unmark")

    def pointer(self, x: float, y: float, kind: str, label: str) -> None:
        """The AI is about to do something at x, y. The arrowhead follows the real pointer on its way there; we look at the
        pointer only as long as that lasts."""
        self._show()
        self.page.send("pointer", x=x, y=y, kind=kind, label=label)
        self._goal = (x, y)
        self._follow_until = time.monotonic() + FOLLOW
        if self._pointer is None:
            self._still = 0
            self._follow()
            self._loop.after(FRAME, self._follow)

    # ---------------------------------------------------------------- is it really see-through?

    def prove(self) -> bool:
        """Once, when the page is there: lay a small corner of the glass over two colours and see whether they stay in sight."""
        self._sample.show(True)
        self.move(PROOF)
        self.page.show(True)
        w.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE)
        self.raise_()                       # above the colours
        self._loop.after(PAINTED, self._proved)
        return False

    def _proved(self) -> bool:
        through = self._sample.in_sight()
        w.ShowWindow(self.hwnd, w.SW_HIDE)
        w.DwmFlush()                        # until the screen has been put together without the glass
        alone = self._sample.in_sight()
        self._sample.show(False)
        self.page.show(False)
        self._fit()
        if through:
            self.proved = True
            self._show_or_hide()
        elif alone:
            self.give_up("is not see-through")
        else:                               # nobody can tell: the screen is locked, or something of Windows lies over the corner
            self._loop.after(5000, self.prove)
        return False

    def give_up(self, why: str) -> None:
        """No drawings on this computer. That is better than a sheet that hides everything."""
        log(f"the glass {why} on this computer: there will be no drawings")
        self.proved = False
        w.ShowWindow(self.hwnd, w.SW_HIDE)
        self.page.show(False)
        self._catch()

    # ---------------------------------------------------------------- inside

    def _follow(self) -> bool:
        x, y, _ = mouse()
        self._still = self._still + 1 if (x, y) == self._pointer else 0
        px, py = (x - self._area.x) / self._k, (y - self._area.y) / self._k
        if not self._still:
            self._pointer = x, y
            self.page.send("at", x=px, y=py)
        there = abs(px - self._goal[0]) < 2 and abs(py - self._goal[1]) < 2
        if (there and self._still > 5) or time.monotonic() > self._follow_until:
            self._pointer = None
            return False
        return True

    def _from_page(self, name: str, p: dict) -> None:
        if name == "ready" and self.proved is None:
            self._loop.call(self.prove)
        elif name == "spots":
            self._spots = p["rects"]
            self._catch()
        elif name == "empty":
            self._blank = p["on"]
            self._show_or_hide()
            if self._blank:
                self._on_blank()

    def _catch(self) -> None:
        self.catcher.catch(self._spots if self.visible else [], self._area, self._k)

    def _tell_everything(self) -> None:
        self._blank, self._spots = True, []
        self._catch()
        self.page.send("words", **self._words)
        self.page.send("colours", **self._colours)
        self.page.send("size", **self._size)
        self.mode(self._moving, self._removable)

    def _show_or_hide(self) -> None:
        if not self._blank:
            self._show()
        elif self._moving:
            if not self._later and not self.visible:
                self._later = self._loop.after(LATER, self._show)
        else:
            self._not_later()
            w.ShowWindow(self.hwnd, w.SW_HIDE)
            self.page.show(False)
            self._catch()

    def _show(self) -> bool:
        self._not_later()
        if not self.proved:
            return False
        if not self.visible:
            self.page.show(True)
            w.ShowWindow(self.hwnd, w.SW_SHOWNOACTIVATE)
        self.raise_()                       # the taskbar and other windows that stay on top may have come forward since
        self._catch()
        return False

    def _not_later(self) -> None:
        if self._later:
            self._loop.cancel(self._later)
            self._later = 0

    def _fit(self) -> bool:
        m = monitor()
        # One row short, because Windows too takes a window of exactly that size for a full-screen program.
        self._area, self._k = m.whole._replace(h=m.whole.h - 1), m.scale
        self._size = {"w": self._area.w / self._k, "h": self._area.h / self._k}
        self.move(self._area)
        w.SetLayeredWindowAttributes(self.hwnd, 0, 255, w.LWA_ALPHA)        # it goes by the size that the window had at the last call
        self.page.resize(self._area.w, self._area.h, self._k)
        self.page.send("size", **self._size)
        self._catch()
        return False

    def _on_desktop(self, message: int, _wide: int, _long: int) -> None:
        if message == w.WM_DISPLAYCHANGE:
            self._loop.call(self._fit)
            self._loop.after(SETTLED, self._fit)

    def on_message(self, message: int, _wide: int, _long: int) -> int | None:
        if message == w.WM_ERASEBKGND:
            return 1
        if message == w.WM_DPICHANGED:
            self._loop.call(self._fit)
            return 0
        return None
