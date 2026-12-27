"""What the windows of the bar and of the drawings have in common on a Mac: panels without a frame, mostly empty, which make nobody
the program in front; and how such a window takes the mouse."""
from __future__ import annotations

import os
from AppKit import (NSBackingStoreBuffered, NSColor, NSPanel, NSTrackingActiveAlways, NSTrackingArea, NSTrackingInVisibleRect, NSTrackingMouseEnteredAndExited,
                    NSTrackingMouseMoved, NSWindow, NSWindowAnimationBehaviorNone, NSWindowCollectionBehaviorCanJoinAllApplications,
                    NSWindowCollectionBehaviorCanJoinAllSpaces, NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorIgnoresCycle,
                    NSWindowCollectionBehaviorStationary, NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel)
from Foundation import NSMakeRect, NSObject, NSZeroRect

from ..bar import FRAME, rounded
from ..system import Rect, log
from . import places, wserver
from .loop import Timer, after, every, guarded
from .view import View

EVERYWHERE = (NSWindowCollectionBehaviorCanJoinAllSpaces            # on every Space
              | NSWindowCollectionBehaviorFullScreenAuxiliary       # also on the one of a program in full screen
              | NSWindowCollectionBehaviorCanJoinAllApplications    # and beside any program in Stage Manager
              | NSWindowCollectionBehaviorStationary                # stays where it is in Mission Control
              | NSWindowCollectionBehaviorIgnoresCycle)             # not a stop for Cmd+`


class KhubinPanel(NSPanel):
    takes_keys = False                      # only while somebody writes into this window

    def canBecomeKeyWindow(self):
        return self.takes_keys

    def canBecomeMainWindow(self):
        return False

    def constrainFrameRect_toScreen_(self, rect, _screen):
        """AppKit would push a window away from the menu bar. We know where ours belong."""
        return rect


def make_panel(w: float, h: float, level: int) -> KhubinPanel:
    """See-through, on every Space, and at first deaf to the mouse. The style has to be complete from the start: only now does AppKit tell the
    window server that a click on this window activates nobody."""
    p = KhubinPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        NSMakeRect(0, 0, w, h), NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
    p.setReleasedWhenClosed_(False)
    p.setTitle_("Khubin")
    p.setLevel_(level)                      # not setFloatingPanel_, which would take the level back down
    p.setCollectionBehavior_(EVERYWHERE)
    p.setOpaque_(False)
    p.setBackgroundColor_(NSColor.clearColor())
    p.setHasShadow_(False)                  # the page draws its own
    p.setIgnoresMouseEvents_(True)
    p.setHidesOnDeactivate_(False)          # a panel would vanish whenever we are not in front, which is always
    p.setBecomesKeyOnlyIfNeeded_(True)
    p.setCanHide_(False)
    p.setMovable_(False)
    p.setExcludedFromWindowsMenu_(True)
    p.setAnimationBehavior_(NSWindowAnimationBehaviorNone)
    return p


class Touch:
    """Which parts of a window take the mouse. Everywhere else it goes to what lies below, as with an input shape on X11.

    The window server keeps such a shape for each window (wserver.py). It is exact, and no click can be faster than it. Where that call is missing
    or does nothing, `careful` says what happens instead: False follows the mouse and switches the whole window on and off, which works for a
    hand but not for a click that jumps there; True lets everything through, because a window that covers the screen and swallows the mouse
    would be a disaster."""

    CHECK = 120                             # ms after which the window server has the new shape for certain

    def __init__(self, panel: KhubinPanel, careful: bool):
        self._panel, self._careful = panel, careful
        self._rects: list[dict] = []        # in points from the top left corner of the window, with `r` for round corners
        self._aside = False                 # let everything through for a moment
        self._exact = os.environ.get("KHUBIN_SHAPE") != "never"     # until something shows the opposite. The variable is for tests/real
        self._checked = False
        self._following: Timer | None = None

    def set(self, rects: list[dict]) -> None:
        self._rects = rects
        self._apply()

    def let_through(self, on: bool) -> None:
        """By the shape alone, which holds when this returns. `ignoresMouseEvents` would not do: AppKit tells the window server of it a moment later."""
        self._aside = on
        if not on or not self._exact or not self._shape([]):
            self._apply()

    def again(self) -> None:
        """The displays have changed: say it once more, and look once more whether it is kept to."""
        self._checked = False
        self._apply()

    def _apply(self) -> None:
        rects, deaf = [] if self._aside else self._rects, self._panel.ignoresMouseEvents()
        if not rects and not deaf:          # first deaf, then without a shape: in between it must not take the whole window
            self._panel.setIgnoresMouseEvents_(True)
        if self._exact:
            parts = [q for r in rects for q in rounded(*(round(r[k]) for k in "xywh"), round(r.get("r", 0)))]
            self._exact = self._shape(parts)
            if self._exact and rects and deaf:
                self._panel.setIgnoresMouseEvents_(False)
                self._shape(parts)          # last of all the shape, whatever AppKit has just told the window server
            if self._exact and rects and not self._checked:
                after(self.CHECK, lambda: self._check(self._rects, 0))
        if not self._exact and rects and not self._careful:
            self._follow()

    def _shape(self, parts: list[Rect]) -> bool:
        return wserver.shape(self._panel.windowNumber(), parts)

    def _check(self, rects: list[dict], looks: int) -> None:
        """Once: does the window server keep to the shape? It is asked the same question as for a click. A window that has just come, or has just got
        another shape, may not be there yet, so one bad answer means nothing."""
        if self._checked or not self._panel.isVisible() or not self._rects or self._aside or rects is not self._rects:
            return
        size = self._panel.frame().size
        w, h, r = size.width, size.height, rects[-1]
        free = [p for p in ((2, h - 2), (w - 2, h - 2), (w / 2, h - 2), (2, h / 2), (w - 2, h / 2)) if not self.inside(*p)]
        if any(self._reached(*p) for p in free) or not self._reached(r["x"] + r["w"] / 2, r["y"] + r["h"] / 2):
            if looks < 3:
                after(self.CHECK, lambda: self._check(rects, looks + 1))
                return
            log("the window server does not keep to the shape of our window")
            self._exact = False
            self._panel.setIgnoresMouseEvents_(True)
            self._shape([Rect(0, 0, round(4 * w), round(4 * h))])       # take the shape away again, whatever its unit is
            self._apply()
        self._checked = True

    def _reached(self, x: float, y: float) -> bool:
        """Would a click on this place of the window reach us, if nothing lay above? An open menu does."""
        (left, top), number, at = places.corner(self._panel), self._panel.windowNumber(), 0
        for _ in range(20):                 # from window to window, downwards
            at = NSWindow.windowNumberAtPoint_belowWindowWithWindowNumber_(places.point(left + x, top + y), at)
            if at in (number, 0):
                break
        return at == number

    def inside(self, x: float, y: float) -> bool:
        return any(r["x"] <= x < r["x"] + r["w"] and r["y"] <= y < r["y"] + r["h"] for r in self._rects)

    def mouse(self) -> tuple[float, float, bool]:
        """Where the mouse is in this window, and whether its button is down."""
        p, (left, top) = places.mouse(), places.corner(self._panel)
        return p.x - left, p.y - top, p.pressed

    def _follow(self) -> None:
        """Without a shape: the window takes the mouse only while the mouse is over one of our parts."""
        if self._following and self._following.on:
            return

        def look() -> bool:
            if not self._panel.isVisible() or not self._rects:
                self._panel.setIgnoresMouseEvents_(True)
                return bool(self._rects)
            x, y, pressed = self.mouse()
            if not pressed:                 # not in the middle of a click or while something is dragged
                self._panel.setIgnoresMouseEvents_(self._aside or not self.inside(x, y))
            return True
        self._following = every(FRAME, look)


class KhubinFeeler(NSObject):
    """Hears the mouse over a window of a program that is not in front."""

    look = None

    def mouseMoved_(self, _event):
        guarded(self.look)

    def mouseEntered_(self, _event):
        guarded(self.look)

    def mouseExited_(self, _event):
        guarded(self.look)


class Hover:
    """Tells a page where the mouse is. WebKit does that only for the window that has the keyboard, and ours hardly ever has it: the page
    would neither light up a button nor notice that the mouse has come."""

    LOOK = 80                               # ms between two looks: nobody tells us when it leaves only the shape, or when the page changes below it

    def __init__(self, view: View, touch: Touch):
        self._view, self._touch = view, touch
        self._over = False
        self._watching: Timer | None = None
        self._feeler = KhubinFeeler.alloc().init()
        self._feeler.look = self._look
        how = NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved | NSTrackingActiveAlways | NSTrackingInVisibleRect
        view.widget.addTrackingArea_(NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(NSZeroRect, how, self._feeler, None))

    def _look(self) -> bool:
        window = self._view.widget.window()
        x, y, _ = self._touch.mouse()
        here = window is not None and window.isVisible() and self._touch.inside(x, y)
        if here or self._over:
            self._view.mouse(x, y) if here else self._view.mouse()
        self._over = here
        if here and not (self._watching and self._watching.on):
            self._watching = every(self.LOOK, self._look)
        return here
