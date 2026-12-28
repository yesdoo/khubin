"""macOS 15 and newer: pictures by ScreenCaptureKit, windows from the window server, mouse and keys as CGEvents, all through PyObjC and ctypes.

    desktop      `system`, which has all the names of System in driver/system.py
    screen       the screen in use; camera: its pictures; windows (skylight, ax, whose): what is where, and bringing one forward
    hand, keyboard (keymap)     mouse and keys out; quartz: how an event has to look; carbon: the few old functions that PyObjC lacks
    watch        the person, in a process of its own: watcher; hotkey: our shortcut
    mainloop     the main thread belongs to macOS
    rights       what macOS lets us do; session: locked, awake, Mission Control and Spotlight
    programs     what is installed, whose window it is, starting and terminals
    reader       the reader of buttons, a process of its own

macOS counts in points, over all monitors. Only this folder knows them: every px is turned into points right before macOS is asked.
"""
from __future__ import annotations

from contextlib import suppress
from typing import Any

with suppress(ImportError):                             # on another system, where only this folder's rules are tried
    from ...host import mac_lazy  # noqa: F401  (before the first framework)


def __getattr__(name: str) -> Any:
    """`system` is made when somebody asks for it. The reader of buttons lives in here too, and has no use for pictures and the mouse."""
    if name != "system":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from .desktop import system
    return system
