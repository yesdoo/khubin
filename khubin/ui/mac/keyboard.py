"""How the keyboard goes back from the bar to the program in front."""
from __future__ import annotations

import os
from typing import TYPE_CHECKING, Callable

from AppKit import NSApp, NSStatusWindowLevel, NSWorkspace

from ..system import log
from .loop import after
from .window import KhubinPanel, make_panel

if TYPE_CHECKING:
    from .panel import PanelHost

LOOK = 60                                   # ms between two looks whether the keys have gone


class Keyboard:
    """Gives the keyboard back to the program in front, without taking the bar off the screen.

    While somebody writes into a panel of ours, the other program stays in front but its keys come to us. They go back when no window of
    ours takes keys any more, and AppKit finds that out when the window that has them leaves the screen. So that the bar need not
    leave, an invisible window of one point takes the keys from it and leaves instead."""

    def __init__(self) -> None:
        self._catcher = make_panel(1, 1, NSStatusWindowLevel)
        self.id = self._catcher.windowNumber()
        self.panels: list[PanelHost] = []   # our ordinary windows (settings, start), which must not catch the keys on their way

    def give_back(self, panel: KhubinPanel, done: Callable[[], None]) -> None:
        for p in self.panels:
            p.keep_out(True)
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
        for p in self.panels:
            p.keep_out(False)
        if ours and not panel.takes_keys:   # the program in front is ourselves: one of our windows is open, or somebody has opened Khubin once more
            self.to_the_next()
        done()

    def to_the_next(self) -> None:
        """One of ours has gone while we are in front: the next of our own windows gets the keys, or else the program before us."""
        if there := [p for p in self.panels if p.visible()]:
            min(there, key=lambda p: p.depth()).come_back()
        elif self.panels:
            self.panels[0].step_back()
