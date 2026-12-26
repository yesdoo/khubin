"""Windows 10 22H2 and Windows 11, on x64 and ARM64, through ctypes.

    desktop      `system`, which has all the names of System in driver/system.py
    screen       the screen in use: windows, and the pictures of capture/ (eye.py chooses how they are taken; curtain.py is its helper in our own ui)
    hand, keyboard, send, strokes, boxes, clipboard     mouse and keys out; ledger: what the watch has to know about them
    watch        mouse and keys in; lookout: the process in which it runs
    reach        windows with more rights than ours, the lock screen, a question of Windows
    forward      bringing a window forward, keeping the screen on
    process      what every process of ours has to say first; api: the functions of Windows
    programs     what is installed, and which program a window belongs to
    reader       the reader of buttons, a process of its own
"""
from __future__ import annotations

from typing import Any


def __getattr__(name: str) -> Any:
    """`system` is made when somebody asks for it. The reader of buttons lives in here too, and has no use for pictures and the mouse."""
    if name != "system":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from .desktop import system
    return system
