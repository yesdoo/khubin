"""The window of the drawings on a Mac: a panel over the whole screen in use, above menu bar, Dock and open menus."""
from __future__ import annotations

from AppKit import NSScreenSaverWindowLevel

from . import places
from .kit import Kit
from .view import View
from .window import Hover, Touch, make_panel


class GlassHost:
    def __init__(self, kit: Kit, view: View):
        self._kit = kit
        p = self._panel = make_panel(100, 100, NSScreenSaverWindowLevel)
        p.setContentView_(view.widget)
        self._touch = Touch(p, careful=True)
        self._hover = Hover(view, self._touch)
        kit.on_change(self._touch.again)
        self.id = p.windowNumber()

    def show(self) -> None:
        self._panel.orderFrontRegardless()

    def hide(self) -> None:
        self._panel.orderOut_(None)

    def visible(self) -> bool:
        return bool(self._panel.isVisible())

    def fit(self) -> tuple[int, int]:
        whole, (left, top) = self._kit.area().whole, self._kit.origin()
        self._panel.setFrame_display_(places.cocoa(left, top, whole.w, whole.h), True)
        return whole.w, whole.h

    def take_input(self, rects: list[dict]) -> None:
        self._touch.set(rects)

    def below_a_menu(self) -> bool:
        return False                        # its level is higher than that of any menu
