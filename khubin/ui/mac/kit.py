"""The main loop of AppKit, and what is asked of macOS around our windows: the free part of the screen, the mouse, the clipboard, our icon, the shortcut."""
from __future__ import annotations

import os
import signal
import threading
from math import ceil, floor
from typing import Any, Callable

import objc
from AppKit import (NSApplicationActivationPolicyAccessory, NSApplicationDidChangeScreenParametersNotification, NSPasteboard, NSPasteboardTypeString,
                    NSScreen, NSStatusBar, NSWorkspace)
from Foundation import (NSActivityUserInitiatedAllowingIdleSystemSleep, NSDistributedNotificationCenter, NSLocale, NSNotificationCenter,
                        NSNotificationSuspensionBehaviorDeliverImmediately, NSObject, NSProcessInfo)
from PyObjCTools import AppHelper
from Quartz import CGSessionCopyCurrentDictionary

from ...host.mac_app import KhubinApplication, stop
from ..system import Area, Pointer, Rect
from . import loop, places
from .keyboard import Keyboard
from .loop import Timer, guarded
from .menu import Icon, edit_menu
from .programs import programs
from .shortcut import HotKey, news

LEAVING = 3000                              # ms the core has to end us after macOS has asked us to go


class KhubinFace(NSObject):
    """What AppKit tells about us as a program."""

    kit = None

    def applicationShouldHandleReopen_hasVisibleWindows_(self, _application, _visible):
        """Somebody has opened Khubin once more: macOS starts nothing then, but tells one of the processes that run."""
        guarded(lambda: self.kit.act("open"))
        return False

    def displaysChanged_(self, _note):
        guarded(lambda: self.kit.changed())

    def layoutChanged_(self, _note):
        guarded(lambda: self.kit.shortcut.other_layout())


class Kit:
    def __init__(self) -> None:
        if CGSessionCopyCurrentDictionary() is None:
            raise RuntimeError("nobody is logged in at the screen of this Mac")
        # Python would hear of a signal only when AppKit next calls us.
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        NSProcessInfo.processInfo().setProcessName_("Khubin")
        self._app = KhubinApplication.sharedApplication()
        self._app.leave = self._leave
        # No Dock icon and no menu bar, but windows. The finished app says the same in its Info.plist; without one the default is "no windows".
        self._app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        self._face = KhubinFace.alloc().init()
        self._face.kit = self
        self._app.setDelegate_(self._face)
        # Or macOS slows us down while the bar is hidden (App Nap), and the shortcut opens it late.
        self._awake = NSProcessInfo.processInfo().beginActivityWithOptions_reason_(NSActivityUserInitiatedAllowingIdleSystemSleep, "waits for the shortcut")
        edit_menu()
        self.keyboard = Keyboard()
        self.others = [self.keyboard.id]
        self.act: Callable[[str], None] = lambda name: None         # what the core has to hear: "open", "open_settings", "quit"
        self._changed: list[Callable[[], None]] = []
        self._at: tuple[float, float] | None = None                 # the middle of the monitor in use, in desktop places
        self._area = Area(Rect(0, 0, 1024, 768), Rect(0, 24, 1024, 744))
        self._origin = 0.0, 0.0
        self._icon: Icon | None = None
        self.shortcut: HotKey | None = None
        NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            self._face, "displaysChanged:", NSApplicationDidChangeScreenParametersNotification, None)

    # ---------------------------------------------------------------- the main loop

    def run(self, begin: Callable[[], None]) -> int:
        begin()
        self._app.run()
        return 0

    def quit(self) -> None:
        self.soon(self._stop)

    def _stop(self) -> None:
        if self._icon:
            self._icon.menu.cancelTracking()                        # an open menu has a loop of its own
        stop(self._app)

    def _leave(self) -> None:
        self.act("quit")
        self.after(LEAVING, lambda: os._exit(0))                    # the core has not heard it

    def soon(self, f: Callable[[], None]) -> None:
        with objc.autorelease_pool():                          # a thread of Python has none, and what piles up there stays until it ends
            AppHelper.callAfter(guarded, f)

    def after(self, ms: int, f: Callable[[], None]) -> Timer:
        return loop.after(ms, f)

    def every(self, ms: int, f: Callable[[], bool]) -> Timer:
        return loop.every(ms, f)

    # ---------------------------------------------------------------- the screen

    def use(self, monitor: dict[str, Any]) -> None:
        self._at = monitor["x"] + monitor["w"] / 2, monitor["y"] + monitor["h"] / 2

    def on_change(self, f: Callable[[], None]) -> None:
        self._changed.append(f)

    def changed(self) -> None:
        for f in self._changed:
            guarded(f)

    def _screen(self) -> Any:
        """The monitor in use, else the main one: the first in the list. `mainScreen` would be the one with the keyboard."""
        all_, high = NSScreen.screens(), places.height()
        for s in all_ if self._at else ():
            f, (x, y) = s.frame(), self._at
            if f.origin.x <= x < f.origin.x + f.size.width and f.origin.y < high - y <= f.origin.y + f.size.height:
                return s
        return all_[0] if len(all_) else None

    def origin(self) -> tuple[float, float]:
        """The top left corner of the monitor in use, in desktop places."""
        if (s := self._screen()) is not None:
            f = s.frame()
            self._origin = f.origin.x, places.height() - f.origin.y - f.size.height
        return self._origin

    def area(self) -> Area:
        if (s := self._screen()) is not None:
            f, free = s.frame(), s.visibleFrame()
            left, right = ceil(free.origin.x - f.origin.x), floor(free.origin.x + free.size.width - f.origin.x)
            top, bottom = f.origin.y + f.size.height - free.origin.y - free.size.height, floor(f.origin.y + f.size.height - free.origin.y)
            if top < 1:                     # the menu bar hides itself: leave the room that it takes when it comes
                top = NSStatusBar.systemStatusBar().thickness()
            top = ceil(max(top, s.safeAreaInsets().top))            # the notch
            self._area = Area(Rect(0, 0, round(f.size.width), round(f.size.height)), Rect(left, top, right - left, bottom - top))
        return self._area

    def scale(self) -> float:
        s = self._screen()
        return s.backingScaleFactor() if s is not None else 1.0

    def pointer(self) -> Pointer:
        p, (x, y) = places.mouse(), self.origin()
        return Pointer(p.x - x, p.y - y, p.pressed)

    def animates(self) -> bool:
        return not NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()

    # ---------------------------------------------------------------- everything else

    def copy(self, text: str) -> None:
        board = NSPasteboard.generalPasteboard()
        board.clearContents()
        board.setString_forType_(text, NSPasteboardTypeString)

    def programs(self, tell: Callable[[list[dict[str, str]]], None]) -> None:
        languages = [str(code) for code in NSLocale.preferredLanguages()]

        def find() -> None:
            found = programs(languages)
            self.soon(lambda: tell(found))
        threading.Thread(target=find, daemon=True, name="programs").start()

    def leave_overview(self) -> None:
        """Mission Control neither covers the bar nor keeps the keyboard from it."""

    def icon(self, words: dict[str, str], act: Callable[[str], None]) -> None:
        self.act = act
        self._icon = self._icon or Icon()
        self._icon.offer(words, act)

    def hotkey(self, text: str, pressed: Callable[[], None]) -> str:
        if not self.shortcut:
            self.shortcut = HotKey()
            for name in news():             # at once: otherwise they wait until we are the active program, which is hardly ever
                NSDistributedNotificationCenter.defaultCenter().addObserver_selector_name_object_suspensionBehavior_(
                    self._face, "layoutChanged:", name, None, NSNotificationSuspensionBehaviorDeliverImmediately)
        return self.shortcut.set(text, pressed)
