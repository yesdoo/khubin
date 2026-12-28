"""The window of the bar on a Mac, and how it takes the keyboard from a program that stays in front, and gives it back."""
from __future__ import annotations

from time import monotonic
from typing import Any, Callable

from AppKit import NSEvent, NSEventMaskLeftMouseDown, NSEventMaskOtherMouseDown, NSEventMaskRightMouseDown, NSStatusWindowLevel
from Foundation import NSObject
from Quartz import (CGEventSourceSecondsSinceLastEventType, kCGEventKeyDown, kCGEventLeftMouseDown, kCGEventOtherMouseDown, kCGEventRightMouseDown,
                    kCGEventSourceStateCombinedSessionState)

from ..system import log
from . import places
from .kit import Kit
from .loop import Timer, after, every, guarded
from .view import View
from .window import Hover, Touch, make_panel

TRY, GIVE_UP = 100, 1.0                     # ms between two wishes for the keyboard; seconds after which it is not going to come
CLICKS = NSEventMaskLeftMouseDown | NSEventMaskRightMouseDown | NSEventMaskOtherMouseDown


def quiet_since(seconds: float) -> bool:
    """Nobody has pressed a key or clicked in this time. Asks for no permission: it hears only when, not what."""
    return all(CGEventSourceSecondsSinceLastEventType(kCGEventSourceStateCombinedSessionState, kind) >= seconds
               for kind in (kCGEventKeyDown, kCGEventLeftMouseDown, kCGEventRightMouseDown, kCGEventOtherMouseDown))


class KhubinWarden(NSObject):
    """What AppKit tells about the window of the bar."""

    keys = None

    def windowDidBecomeKey_(self, _note):
        guarded(self.keys, True)

    def windowDidResignKey_(self, _note):
        guarded(self.keys, False)


class BarHost:
    def __init__(self, kit: Kit, view: View, size: tuple[int, int], on_focus: Callable[[bool, bool], None]):
        self._kit, self._view, self._on_focus = kit, view, on_focus
        self.focused = False
        self._wanted = False                # the person wants to write into it
        self._leaving = False               # the keyboard is on its way back
        self._asking: Timer | None = None
        self._ear: Any = None               # hears clicks on other programs while we have the keyboard
        # Above the menu bar and programs in full screen, but below open menus: they belong to what the person is doing now.
        p = self._panel = make_panel(*size, NSStatusWindowLevel)
        self._warden = KhubinWarden.alloc().init()
        self._warden.keys = self._keys
        p.setDelegate_(self._warden)
        p.setContentView_(view.widget)
        p.makeFirstResponder_(view.widget)
        self._touch = Touch(p, careful=False)
        self._hover = Hover(view, self._touch)
        kit.on_change(self._touch.again)
        self.id = p.windowNumber()

    # ---- showing

    def show(self) -> None:
        self._panel.orderFrontRegardless()

    def hide(self) -> None:
        self._want(False)
        self._panel.orderOut_(None)

    def visible(self) -> bool:
        return bool(self._panel.isVisible())

    def move(self, x: int, y: int) -> None:
        left, top = self._kit.origin()
        size = self._panel.frame().size
        self._panel.setFrameOrigin_(places.cocoa(left + x, top + y, size.width, size.height).origin)

    def take_input(self, rects: list[dict]) -> None:
        self._touch.set(rects)

    def asks(self, on: bool) -> None:
        """A click on us closes a menu of another program and counts here too."""

    def let_through(self, on: bool) -> None:
        self._touch.let_through(on)

    # ---- the keyboard

    def take_focus(self, age: float) -> None:
        """Only on the person's own wish: they clicked into a text field, used the shortcut, or started us so many seconds ago. Whoever goes on
        writing a letter while we start must not find half of it in our bar."""
        if self.focused and not self._leaving:
            return self._on_focus(True, False)
        if age and not quiet_since(age):
            return self._on_focus(False, False)
        self._want(True)
        until = monotonic() + GIVE_UP

        def ask() -> bool:
            if not self._wanted or self._panel.isKeyWindow():
                return False
            if self._panel.isVisible():
                self._panel.makeKeyAndOrderFront_(None)
                self._panel.makeFirstResponder_(self._view.widget)
            if self._panel.isKeyWindow() or monotonic() < until:
                return not self._panel.isKeyWindow()
            log("the bar did not get the keyboard")
            self._want(False)
            self._on_focus(False, False)
            return False
        if ask():
            self._asking = every(TRY, ask)

    def drop_focus(self) -> None:
        self._want(False)
        if self.focused and not self._leaving:
            self._leaving = True
            self._kit.keyboard.give_back(self._panel, self._gone)

    def _want(self, on: bool) -> None:
        if self._asking:
            self._asking.cancel()
            self._asking = None
        self._wanted = self._panel.takes_keys = on

    def _keys(self, on: bool) -> None:
        """AppKit gives our window the keys, or has taken them away."""
        if on:
            self._leaving, self.focused = False, True
            self._listen_elsewhere(True)
            self._on_focus(True, False)
        elif self.focused and not self._leaving:            # they went by themselves: a click on another program, or another one came to the front
            self._gone()

    def _gone(self) -> None:
        """The program in front has the keys again."""
        if self._panel.isKeyWindow():                       # and meanwhile the person has clicked into the field once more
            self._leaving = False
            return
        if self.focused:
            self.focused = self._leaving = False
            self._want(False)
            self._listen_elsewhere(False)
            self._on_focus(False, False)

    def _listen_elsewhere(self, on: bool) -> None:
        """A click on another program takes the keyboard there. When that is the very program that is in front already, nothing changes for
        AppKit, and it does not tell us. This hears only clicks that are not for us, and needs no permission."""
        if on and self._ear is None:
            self._ear = NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(CLICKS, lambda _event: guarded(self._clicked_elsewhere))
        elif not on and self._ear is not None:
            ear, self._ear = self._ear, None
            after(1, lambda: NSEvent.removeMonitor_(ear))   # not from within its own call

    def _clicked_elsewhere(self) -> None:
        after(50, self.drop_focus)
