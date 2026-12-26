"""How the keyboard goes back from the bar to the program in front."""
from __future__ import annotations

import os
from typing import Any, Callable

from AppKit import NSApp, NSStatusWindowLevel, NSWorkspace

from ..system import log
from .loop import after
from .window import KhubinPanel, make_panel

LOOK = 60                                   # ms between two looks whether the keys have gone


class Keyboard:
    """Gives the keyboard back to the program in front, without taking the bar off the screen.

    While somebody writes into a panel of ours, the other program stays in front but its keys come to us. They go back when no window of
    ours takes keys any more, and AppKit finds that out when the window that has them leaves the screen. So that the bar need not
    leave, an invisible window of one point takes the keys from it and leaves instead."""

    def __init__(self) -> None:
        self._catcher = make_panel(1, 1, NSStatusWindowLevel)
        self.id = self._catcher.windowNumber()
        self.settings: Any = None           # their window, an ordinary one, which must not catch the keys on their way; see panel.py
        self.step_back: Callable[[], None] = lambda: None           # what to do when we are in front ourselves and have no such window open

    def give_back(self, panel: KhubinPanel, done: Callable[[], None]) -> None:
        if self.settings:
            self.settings.steps_back = True
        c = self._catcher
        c.takes_keys = True
        c.makeKeyAndOrderFront_(None)
        c.takes_keys = False
        c.orderOut_(None)
        after(LOOK / 4, lambda: self._see(panel, done, 0))

    def _see(self, panel: KhubinPanel, done: Callable[[], None], tries: int) -> None:
        """AppKit calls us active as long as we have the keys, also when another program is in front. So this shows whether they have
        really gone. If not, first the bar blinks, and then we ask to be put behind the others."""
        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        ours = front is not None and front.processIdentifier() == os.getpid()
        if not panel.takes_keys and tries < 4 and (panel.isKeyWindow() or (NSApp.isActive() and not ours)):
            if tries == 2:
                log("the keyboard does not leave the bar by itself")
                panel.takes_keys = True     # only a window that has the keys gives them back by leaving
                panel.makeKeyWindow()
                panel.takes_keys = False
                shown = panel.isVisible()
                panel.orderOut_(None)
                if shown:
                    panel.orderFrontRegardless()
            elif tries == 3:
                log("nor when the bar leaves the screen")
                NSApp.deactivate()
            after(LOOK, lambda: self._see(panel, done, tries + 1))
            return
        if self.settings:
            self.settings.steps_back = False
        if ours and not panel.takes_keys:   # the program in front is ourselves
            if self.settings and self.settings.isVisible():
                self.settings.makeKeyAndOrderFront_(None)
            else:                           # somebody has opened Khubin once more, and that brought it forward
                self.step_back()
        done()
