"""The window of the drawings on GNOME: a sheet over the whole monitor, above the panel."""
from __future__ import annotations

from gi.repository import Gtk

from ..system import Rect
from .kit import Kit
from .view import View
from .window import realized, really_leave, see_through


class GlassHost:
    def __init__(self, kit: Kit, view: View):
        self._kit, self._desktop = kit, kit.desktop
        self._before_us: set[int] = set()   # the menus that were open when this window came: it lies above them
        w = self.window = Gtk.Window(type=Gtk.WindowType.POPUP)     # not managed: that puts it above the panel
        w.set_title("Khubin drawings")
        see_through(w)
        w.set_accept_focus(False)
        view.widget.connect("leave-notify-event", really_leave)
        w.add(view.widget)
        view.widget.show()
        self.fit()
        self.id = realized(w)

    def show(self) -> None:
        if not self.window.get_visible():
            self._before_us = self._desktop.menus()
            self.window.show()
            self._kit.speck.wake()
        self.window.get_window().raise_()   # menus are unmanaged too: whoever comes last is on top

    def hide(self) -> None:
        self.window.hide()

    def visible(self) -> bool:
        return self.window.get_visible()

    def fit(self) -> tuple[int, int]:
        whole = self._kit.area().whole
        # One row short of the screen, because window managers take an unmanaged window of exactly that size for a
        # fullscreen program and may hide the panel.
        width, height = whole.w, whole.h - 1
        self.window.set_size_request(width, height)
        self.window.resize(width, height)
        self.window.move(*self._kit.origin())
        return width, height

    def take_input(self, rects: list[dict]) -> None:
        k = self.window.get_scale_factor()
        self._desktop.take_input(self.id, [Rect(*(round(r[n] * k) for n in "xywh")) for r in rects])
        self._desktop.sync()
        if self.window.get_visible():
            self._kit.speck.wake()

    def below_a_menu(self) -> bool:
        return bool(self._desktop.menus() - self._before_us - {self.id})
