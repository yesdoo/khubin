"""Linux with a desktop on Xorg: X11 through ctypes, GNOME and systemd over D-Bus, AT-SPI, desktop files, /proc.

    desktop      `system`, which has all the names of System in driver/system.py
    screen       the screen in use: camera (pictures), windows, monitors
    hand, keyboard (keymap, loans, repaints), watch     mouse and keys out and in; ledger: which of them were ours
    lock         the lock screen, sleeping, the overview
    programs     which program a window belongs to, starting them; apps_files: what is installed; terminals: what runs in one
    a11y_worker  the reader of buttons, a process of its own: a11y_bus, _programs, _tree, _pages, _names
"""
from __future__ import annotations

from typing import Any


def __getattr__(name: str) -> Any:
    """`system` is made when somebody asks for it. The reader of buttons lives in here too, and has no use for pictures and the mouse."""
    if name != "system":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from .desktop import system
    return system
