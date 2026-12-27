"""The keyboard while the person chooses a new shortcut, and which ones macOS uses itself."""
from __future__ import annotations

from typing import Any, Callable

from AppKit import (NSEvent, NSEventMaskFlagsChanged, NSEventMaskKeyDown, NSEventMaskKeyUp, NSEventModifierFlagCommand, NSEventModifierFlagControl,
                    NSEventModifierFlagOption, NSEventModifierFlagShift, NSEventTypeFlagsChanged, NSEventTypeKeyDown)

from . import shortcut
from .kit import Kit
from .loop import after, guarded
from .panel import PanelHost

HELD = {"super": NSEventModifierFlagCommand, "ctrl": NSEventModifierFlagControl, "alt": NSEventModifierFlagOption, "shift": NSEventModifierFlagShift}


class Keys:
    """What macOS keeps for itself (Cmd+Space, Cmd+Tab) never arrives here, so nobody can choose it."""

    COMMAND, FREE, HOLD = "super", "alt", ("super", "ctrl")
    NAMES = {"super": "Cmd", "alt": "Option", "enter": "Return"}

    def __init__(self, kit: Kit, panel: PanelHost, heard: Callable[[str, bool], None]):
        self._kit, self._heard = kit, heard
        self._ear: Any = None
        self._held: set[str] = set()
        self._names: dict[int, str] = {}

    def start(self) -> bool:
        """Every key that comes to our own windows is ours from now on and goes no further."""
        self.stop()
        self._held, self._names = set(), shortcut.keys()
        if self._kit.shortcut:
            self._kit.shortcut.rest(True)
        self._ear = NSEvent.addLocalMonitorForEventsMatchingMask_handler_(NSEventMaskKeyDown | NSEventMaskKeyUp | NSEventMaskFlagsChanged, self._on_event)
        return True

    def stop(self) -> None:
        if self._ear is not None:
            ear, self._ear = self._ear, None
            after(1, lambda: NSEvent.removeMonitor_(ear))           # not from within its own call
            if self._kit.shortcut:
                self._kit.shortcut.rest(False)

    def taken(self) -> set[str]:
        return shortcut.taken()

    def _on_event(self, event: Any) -> Any:
        if self._ear is None:               # stopped, but not yet removed
            return event
        guarded(self._key, event)
        return None

    def _key(self, event: Any) -> None:
        now = {name for name, flag in HELD.items() if event.modifierFlags() & flag}
        for name in sorted(self._held ^ now):
            self._heard(name, name in now)
        self._held = now
        if event.type() != NSEventTypeFlagsChanged and not (event.type() == NSEventTypeKeyDown and event.isARepeat()):
            self._heard(self._names.get(event.keyCode(), ""), event.type() == NSEventTypeKeyDown)
