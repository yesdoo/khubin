"""The menu that nobody sees, and our icon in the menu bar with the small one."""
from __future__ import annotations

from typing import Any, Callable

from AppKit import (NSApp, NSBezierPath, NSColor, NSEventModifierFlagCommand, NSEventModifierFlagShift, NSImage, NSLineJoinStyleRound, NSMenu, NSMenuItem,
                    NSSquareStatusItemLength, NSStatusBar)
from Foundation import NSMakePoint, NSMakeSize, NSObject

from .loop import guarded

HEAD = ((0, 0), (12.6, 4.7), (6.7, 6.7), (4.7, 12.6))               # one arrowhead of our mark, see common.js
MARK = ((1.7, 1.7, 1.0), (10.9, 10.9, 0.86))                         # where the two are on a field of 24 x 24, and how large
# For the text fields, and the last three for the settings: somebody who wants to be rid of a window may press Cmd+Q.
SHORTCUTS = (("undo:", "z", False), ("redo:", "z", True), ("cut:", "x", False), ("copy:", "c", False), ("paste:", "v", False), ("pasteAsPlainText:", "v", True),
             ("selectAll:", "a", False), ("performMiniaturize:", "m", False), ("performClose:", "w", False), ("performClose:", "q", False))


def edit_menu() -> None:
    """An app without a Dock icon shows no menu bar, but AppKit looks for shortcuts in this menu all the same. Without it Cmd+V and the like do
    nothing in our text fields: WebKit leaves these keys to the menu."""
    bar, menu = NSMenu.alloc().initWithTitle_(""), NSMenu.alloc().initWithTitle_("")
    for action, key, shift in SHORTCUTS:
        item = menu.addItemWithTitle_action_keyEquivalent_(action, action, key)
        item.setKeyEquivalentModifierMask_(NSEventModifierFlagCommand | (NSEventModifierFlagShift if shift else 0))
    head = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_("", None, "")
    head.setSubmenu_(menu)
    bar.addItem_(head)
    NSApp.setMainMenu_(bar)


def mark(size: float = 18.0) -> Any:
    """Our two arrowheads in one colour. As a template macOS paints them to suit the menu bar, light or dark."""
    def draw(_rect: Any) -> bool:
        k = size / 24
        NSColor.blackColor().set()
        for x, y, share in MARK:
            path = NSBezierPath.bezierPath()
            for i, (px, py) in enumerate(HEAD):
                at = NSMakePoint((x + px * share) * k, (y + py * share) * k)
                path.moveToPoint_(at) if i == 0 else path.lineToPoint_(at)
            path.closePath()
            path.setLineJoinStyle_(NSLineJoinStyleRound)
            path.setLineWidth_(1.7 * k)
            path.fill()
            path.stroke()
        return True
    image = NSImage.imageWithSize_flipped_drawingHandler_(NSMakeSize(size, size), True, draw)
    image.setTemplate_(True)
    return image


class KhubinChoices(NSObject):
    act = None

    def choose_(self, item):
        guarded(self.act, str(item.representedObject()))


class Icon:
    """Only a convenience: since macOS 26 the person decides in System Settings > Menu Bar whether it is shown, a notch may hide it, and nobody
    tells us either way."""

    def __init__(self) -> None:
        self._choices = KhubinChoices.alloc().init()
        self._item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSSquareStatusItemLength)
        self._item.setAutosaveName_("Khubin")                       # it comes back where the person has put it
        self._item.button().setImage_(mark())
        self._item.button().setToolTip_("Khubin")
        self._item.button().setAccessibilityLabel_("Khubin")
        self.menu = NSMenu.alloc().initWithTitle_("Khubin")
        self._item.setMenu_(self.menu)

    def offer(self, words: dict[str, str], act: Callable[[str], None]) -> None:
        self._choices.act = act
        self.menu.removeAllItems()
        for name, text in words.items():
            item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(text, "choose:", "")
            item.setTarget_(self._choices)
            item.setRepresentedObject_(name)
            self.menu.addItem_(item)
