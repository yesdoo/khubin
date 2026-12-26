"""The window of the drawings: a sheet over the whole monitor. The mouse always goes through it, everywhere, whatever the page does.

The small x's that take a drawing away are caught by a second window, which shows nothing and consists only of these places. So no mistake in a
page can ever turn the sheet into something that swallows every click.

And before it covers the screen for the first time it has to prove that one can see through it. WebView2 renews itself every few weeks without
asking, and in 2026 see-through pages twice had an opaque background in some of its versions.
"""
from __future__ import annotations

import ctypes as C
import json
import math
from typing import Callable

from ..system import INK, Rect, log
from . import pixels
from . import win32 as w
from .com import RECT
from .kit import Kit
from .view import CLEAR, View, colour
from .window import Window, cut, paint

ALWAYS = w.WS_EX_TOPMOST | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE
CELL, HIGH, SHADES = 8, 8, ("#4A4E56", "#2A2E36", "#4A4E56")     # px; three cells of two shades, in a corner of the screen
LOOK = 50                                   # ms between two looks
SOON, PAINTED, GONE = 1000, 8000, 4000      # ms in which the shades have to appear, a slow computer has painted the page, and it lets them through again
PAUSES = (2, 5, 20, 60, 300)                # seconds until the next try, in another corner, when nobody can tell


class Catcher(Window):
    """Without any content (that is what WS_EX_NOREDIRECTIONBITMAP says of it), and cut down to the small x's."""

    def __init__(self, view: View):
        super().__init__("Khubin", w.WS_POPUP, ALWAYS | w.WS_EX_NOREDIRECTIONBITMAP)
        self._view, self._inside, self._k = view, False, 1.0

    def catch(self, spots: list[dict], area: Rect, k: float) -> None:
        self._k = k
        self.put(area)
        cut(self.id, [[Rect(math.floor(r["x"] * k), math.floor(r["y"] * k), math.ceil(r["w"] * k), math.ceil(r["h"] * k))] for r in spots])
        w.ShowWindow(self.id, w.SW_SHOWNOACTIVATE if spots else w.SW_HIDE)
        if spots:
            self.raise_()

    def on_message(self, message: int, _wide: int, long: int) -> int | None:
        if message == w.WM_MOUSEACTIVATE:
            return w.MA_NOACTIVATE
        if message == w.WM_SETCURSOR:
            w.SetCursor(w.LoadCursorW(None, w.IDC_HAND))
            return 1
        if message == w.WM_MOUSEMOVE and not self._inside:                  # Windows says once that the mouse has left, when it is asked to
            self._inside = True
            w.TrackMouseEvent(C.byref(w.TRACKMOUSEEVENT(C.sizeof(w.TRACKMOUSEEVENT), w.TME_LEAVE, self.id, 0)))
        at = {"x": w.signed_low(long) / self._k, "y": w.signed_high(long) / self._k}
        if message == w.WM_MOUSELEAVE:
            self._inside, at = False, {}
        elif message == w.WM_LBUTTONUP:
            at["click"] = True
        elif message != w.WM_MOUSEMOVE:
            return None
        self._view.tell(json.dumps({"e": "mouse", "p": at}))
        return 0


class Sample(Window):
    """Two shades side by side. Through a sheet that is see-through they can still be seen.

    Why not compare with what is on the screen anyway: when the sheet turns black over a black desktop, nobody would notice."""

    def __init__(self) -> None:
        super().__init__("Khubin", w.WS_POPUP, ALWAYS)
        self._brushes = [w.CreateSolidBrush(paint(c)) for c in SHADES]
        self.alone: list[pixels.Colour] = []        # how they look on this screen while nothing lies over them

    def on_message(self, message: int, wide: int, _long: int) -> int | None:
        if message != w.WM_ERASEBKGND:
            return None
        for i, brush in enumerate(self._brushes):
            w.FillRect(wide, C.byref(RECT(i * CELL, 0, (i + 1) * CELL, HIGH)), brush)
        return 1

    def show(self, at: Rect) -> None:
        self.put(at)
        w.ShowWindow(self.id, w.SW_SHOWNOACTIVATE)
        w.UpdateWindow(self.id)             # paints it now, not when there is nothing else to do
        self.raise_()

    def cells(self) -> list[pixels.Colour]:
        """The middle of each cell, [] when the screen cannot be read."""
        n = len(SHADES)
        seen = pixels.look(self.rect(), n * CELL, HIGH)
        return [seen[HIGH // 2 * n * CELL + i * CELL + CELL // 2] for i in range(n)] if seen else []

    def appeared(self) -> bool:
        """They may look a little different from what we have painted: a screen with high dynamic range, a colour profile. So whatever they look
        like now is what we compare with."""
        seen = self.cells()
        self.alone = seen if seen and not pixels.alike(seen[0], seen[1]) and pixels.alike(seen[0], seen[2]) else []
        return bool(self.alone)

    def covered(self) -> bool:
        seen = self.cells()
        return bool(seen) and pixels.alike(seen[0], seen[1]) and not pixels.alike(seen[0], self.alone[0])

    def in_sight(self) -> bool:
        seen = self.cells()
        return bool(seen) and all(map(pixels.alike, seen, self.alone))


class GlassHost(Window):
    def __init__(self, kit: Kit, view: View):
        # LAYERED and TRANSPARENT together let the mouse through to other programs. TRANSPARENT and TOOLWINDOW also tell Chrome, Edge and all
        # programs built on them that they are not hidden below us; without that they would stop painting.
        super().__init__("Khubin drawings", w.WS_POPUP, ALWAYS | w.WS_EX_NOREDIRECTIONBITMAP | w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT)
        w.SetPropW(self.id, "NonRudeHWND", 1)       # we are no full-screen program: the taskbar stays, and so do notifications
        self.look(w.DWMWA_TRANSITIONS_FORCEDISABLED, 1)
        self._kit, self._view = kit, view
        self._catcher, self._sample = Catcher(view), Sample()
        kit.others += [self._catcher.id, self._sample.id]
        self._spots: list[dict] = []
        self._wanted = False                # it should be on the screen
        self._proved = False                # one can see through it
        self._waited, self._tries = 0, 0    # ms in this step of the proof, and how often nobody could tell
        self._area, self._k = Rect(0, 0, 0, 0), 1.0
        self.fit()
        view.into(self.id)
        kit.every(LOOK, self._prove)
        kit.curtain(kit.bar, self.id)

    # ---------------------------------------------------------------- for the shared part

    def show(self) -> None:
        self._wanted = True
        if self._proved:                    # else at the end of the proof
            if not self.on_screen():
                self.fit()                  # nobody tells a hidden window for certain that the scale is another one now
                self._view.show(True)
                w.ShowWindow(self.id, w.SW_SHOWNOACTIVATE)
            self.raise_()                   # the taskbar, a menu and other windows that stay on top may have come forward since
            self._catch()

    def hide(self) -> None:
        self._wanted = False
        if self._proved:
            w.ShowWindow(self.id, w.SW_HIDE)
            self._view.show(False)
            self._catch()

    def visible(self) -> bool:
        return self._proved and self.on_screen()

    def fit(self) -> tuple[int, int]:
        m = self._kit.monitor()
        self._area, self._k = m.whole._replace(h=m.whole.h - 1), m.scale     # Windows too takes a window of exactly the size of the screen for a full-screen program
        if self._proved:
            self._cover(self._area)
            self._catch()
        return tuple(math.ceil(v / self._k) for v in self._area[2:])       # as a page counts: a px that is only partly there is one

    def take_input(self, rects: list[dict]) -> None:
        self._spots = rects
        self._catch()

    def below_a_menu(self) -> bool:
        return False                        # `raise_` brings it above menus

    # ---------------------------------------------------------------- inside

    def _cover(self, area: Rect) -> None:
        self.put(area)
        w.SetLayeredWindowAttributes(self.id, 0, 255, w.LWA_ALPHA)          # for the mouse it goes by the size that the window had at the last call
        self._view.resize(area.w, area.h, self._k)

    def _catch(self) -> None:
        self._catcher.catch(self._spots if self.visible() else [], self._area, self._k)

    def on_message(self, message: int, _wide: int, _long: int) -> int | None:
        if message == w.WM_ERASEBKGND:
            return 1
        if message == w.WM_CLOSE:
            return 0
        if message == w.WM_DPICHANGED:
            self._kit.soon(self._kit.changed)
            return 0
        return None

    # ---------------------------------------------------------------- can one see through it?

    # In a corner of the screen, 24 x 8 px, in some tenths of a second. (1) Two shades appear. (2) The sheet comes over them with an opaque page:
    # what is not painted yet would be see-through too, and prove nothing. (3) The page becomes clear, and the shades have to be there again.

    def _prove(self) -> bool:
        if not self._view.paint(colour(INK)):
            return True                     # there is no page yet
        m, wide = self._kit.monitor().whole, CELL * len(SHADES)
        self._corner = Rect(m.x + (m.w - wide) * (self._tries % 2), m.y + (m.h - HIGH) * (self._tries // 2 % 2), wide, HIGH)
        self._sample.show(self._corner)
        self._step(self._until_there)
        return False

    def _step(self, look: Callable[[], bool]) -> bool:
        self._waited = 0
        self._kit.every(LOOK, look)
        return False

    def _until_there(self) -> bool:
        self._waited += LOOK
        if not self._sample.appeared():
            return self._waited < SOON or self._nobody_can_tell()
        self._cover(self._corner)
        self._view.show(True)
        w.ShowWindow(self.id, w.SW_SHOWNOACTIVATE)
        self.raise_()
        return self._step(self._until_covered)

    def _until_covered(self) -> bool:
        self._waited += LOOK
        if not self._sample.covered():
            return self._waited < PAINTED or self._nobody_can_tell()
        self._view.paint(CLEAR)
        return self._step(self._until_clear)

    def _until_clear(self) -> bool:
        self._waited += LOOK
        if self._sample.in_sight():
            log("one can see through the drawings")
            self._put_away()
            self._proved = True
            self.fit()
            if self._wanted:
                self.show()
            return False
        if self._waited < GONE:
            return True
        w.ShowWindow(self.id, w.SW_HIDE)
        w.DwmFlush()                        # until the screen has been put together without the sheet
        if not self._sample.in_sight():
            return self._nobody_can_tell()  # it was not the sheet that hid them
        self._put_away()
        log("this WebView2 paints the drawings on an opaque sheet: there will be none, because nothing else could be seen")
        return False

    def _nobody_can_tell(self) -> bool:
        """The screen is locked, or something of Windows lies over this corner."""
        self._put_away()
        log("nobody can tell whether one can see through the drawings; later again")
        self._kit.after(1000 * PAUSES[min(self._tries, len(PAUSES) - 1)], lambda: self._kit.every(LOOK, self._prove) and None)
        self._tries += 1
        return False

    def _put_away(self) -> None:
        self._view.paint(CLEAR)
        self._view.show(False)
        for window in (self, self._sample):
            w.ShowWindow(window.id, w.SW_HIDE)
