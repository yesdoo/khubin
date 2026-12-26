"""The two ways to count on a Mac.

AppKit counts from the bottom left corner of the main display upwards. The mouse events, the list of windows, the pictures and all of Khubin count
from its top left corner downwards. Both use points: what a page calls a css px. This is the only file where the two meet.
"""
from __future__ import annotations

from typing import Any

from AppKit import NSEvent, NSMakePoint, NSMakeRect, NSScreen

from ..system import Pointer


def height() -> float:
    """Of the main display, the one with the menu bar: always the first in this list, and where both ways to count begin. The list is empty for a
    moment while a computer without a screen of its own changes displays."""
    all_ = NSScreen.screens()
    return all_[0].frame().size.height if len(all_) else 0.0


def cocoa(x: float, y: float, w: float, h: float) -> Any:
    """One of our rectangles for AppKit."""
    return NSMakeRect(x, height() - y - h, w, h)


def point(x: float, y: float) -> Any:
    return NSMakePoint(x, height() - y)


def corner(window: Any) -> tuple[float, float]:
    """The top left corner of a window."""
    f = window.frame()
    return f.origin.x, height() - f.origin.y - f.size.height


def mouse() -> Pointer:
    p = NSEvent.mouseLocation()
    return Pointer(p.x, height() - p.y, bool(NSEvent.pressedMouseButtons() & 1))
