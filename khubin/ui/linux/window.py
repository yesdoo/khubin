"""What the windows of the bar and of the drawings have in common on GNOME: both are mostly empty."""
from __future__ import annotations

from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: F401  (GdkX11 gives every window its number)

from .xlib import Desktop


def see_through(window: Gtk.Window) -> None:
    window.set_visual(window.get_screen().get_rgba_visual() or window.get_screen().get_system_visual())
    window.set_app_paintable(True)


def realized(window: Gtk.Window) -> int:
    """Let the window begin to exist, still unseen. Returns its number."""
    window.realize()
    window.get_display().sync()             # the X server has to know the window before our other connection speaks of it
    return window.get_window().get_xid()


def really_leave(_view: Gtk.Widget, event: Gdk.EventCrossing) -> bool:
    """The mouse has left a visible part of a window that is mostly empty, so it may still be inside the window. WebKit
    goes by the place and would believe that the mouse is still there. So the place is moved outside."""
    event.x = event.y = -100.0
    return False


class Speck:
    """A window of a single point in the corner of the screen, without any colour, that comes and goes.

    GNOME works out what the mouse is over when something on the screen comes, goes or changes its place, and keeps that in
    mind. When a window of ours comes, it looks before it has heard which parts of it take the mouse, and when these change it
    does not look again. Then it takes a mouse that rests beside the bar, or anywhere below the drawings, to be over us. A program
    that is clicked there does not get the keyboard, and the panel and the dock are dead to every click, the person's and the
    AI's, until something else comes or goes. So something does."""

    AFTER = (15, 60, 250, 700)              # ms until it comes. It stays for 30

    def __init__(self, desktop: Desktop):
        self._timers: list[int] = []
        w = self.window = Gtk.Window(type=Gtk.WindowType.POPUP)
        w.set_title("Khubin")
        see_through(w)
        w.set_accept_focus(False)
        w.set_size_request(1, 1)
        w.resize(1, 1)
        w.move(0, 0)
        desktop.take_input(realized(w), [])

    def wake(self) -> None:
        """A window of ours has come, or takes the mouse in other places than before."""
        for timer in self._timers:
            GLib.source_remove(timer)
        self._timers = [GLib.timeout_add(ms + (0 if on else 30), self._blink, on) for ms in self.AFTER for on in (True, False)]

    def _blink(self, on: bool) -> bool:
        self._timers.pop(0)
        self.window.set_visible(on)
        return False
