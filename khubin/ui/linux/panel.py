"""The settings window on GNOME: an ordinary window."""
from __future__ import annotations

from typing import Callable

from gi.repository import Gdk, GdkX11, Gtk

from ..system import INK
from .kit import Kit
from .view import View
from .window import realized


class PanelHost:
    def __init__(self, kit: Kit, size: tuple[int, int], smallest: tuple[int, int], closed: Callable[[], None]):
        self._desktop = kit.desktop
        self._view: View | None = None
        w = self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        w.set_role("settings")
        w.set_default_size(*size)
        w.set_size_request(*smallest)
        w.set_position(Gtk.WindowPosition.CENTER)
        # The same colour as the page, so that nothing flashes while the page loads or the window grows.
        css = Gtk.CssProvider()
        css.load_from_data(f"window {{ background: {INK}; }}".encode())
        w.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        w.connect("delete-event", lambda *_: closed() or True)
        w.connect("map-event", self._come_to_front)
        w.add_events(Gdk.EventMask.PROPERTY_CHANGE_MASK)            # needed to ask for the server's time
        self.id = realized(w)

    def fill(self, view: View | None) -> None:
        if self._view:
            self.window.remove(self._view.widget)
        self._view = view
        if view:
            self.window.add(view.widget)
            view.widget.show()
            view.widget.grab_focus()

    def title(self, text: str) -> None:
        self.window.set_title(text)

    def show(self) -> None:
        if self.window.get_visible():
            self.window.deiconify()
            self._come_to_front()
        else:
            self.window.show()

    def hide(self) -> None:
        self.window.hide()

    def visible(self) -> bool:
        return self.window.get_visible()

    def active(self) -> bool:
        return self._desktop.active() == self.id

    def _come_to_front(self, *_: object) -> bool:
        """The person asked for this window, but by a click into the bar, which never takes the keyboard. GNOME would only
        announce that the window is ready, unless the wish comes the way a dock says it."""
        self._desktop.activate(self.id, GdkX11.x11_get_server_time(self.window.get_window()))
        return False
