"""The settings: an ordinary window that can be moved, resized and closed.

Its page is loaded when the window opens and thrown away when it closes, because it is rarely needed and a WebKit page
takes tens of megabytes. The window itself exists from the start, so that its id never changes: the driver has to know
which windows are ours.
"""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: E402

from .bridge import Page
from .shortcut import Recorder
from .xlib import Desktop

INK = Gdk.RGBA(18 / 255, 21 / 255, 28 / 255, 1)
LAST_WORDS = 250                            # ms the page has to hand over what is typed but not saved yet
LOOK = 100                                  # ms between two looks whether this window is still in front, while a shortcut is recorded


class Panel:
    SIZE, SMALLEST = (900, 680), (520, 420)

    def __init__(self, desktop: Desktop, receive: Callable[[str, dict], None], fill: Callable[[], None]):
        """receive: what the page says. fill: called when the page is there and has to be told everything."""
        self._desktop, self._receive, self._fill = desktop, receive, fill
        self.page: Page | None = None
        self._leaving = 0                   # the timer that ends the page after the window was closed
        w = self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        w.set_role("settings")
        w.set_default_size(*self.SIZE)
        w.set_size_request(*self.SMALLEST)
        w.set_position(Gtk.WindowPosition.CENTER)
        # The same colour as the page, so that nothing flashes while the page loads or the window grows.
        css = Gtk.CssProvider()
        css.load_from_data(b"window { background: #12151C; }")
        w.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        w.connect("delete-event", self._on_close)
        w.connect("map-event", self._come_to_front)
        w.connect("key-press-event", self._on_key, True)
        w.connect("key-release-event", self._on_key, False)
        w.connect("focus-out-event", self._on_focus_out)
        w.add_events(Gdk.EventMask.PROPERTY_CHANGE_MASK)            # needed to ask for the server's time
        w.realize()
        self.recorder = Recorder(w.get_window(), self._recorded)

    @property
    def xid(self) -> int:
        return self.window.get_window().get_xid()

    def send(self, event: str, /, **p: object) -> None:
        """Nothing to do when the window is closed: the page is told everything when it opens again."""
        if self.page:
            self.page.send(event, **p)

    def open(self, title: str) -> None:
        self.window.set_title(title)
        if self._leaving:
            GLib.source_remove(self._leaving)
            self._leaving = 0
        if self.page is None:
            self.page = Page("settings", self._receive, self._fill, colour=INK)
            self.window.add(self.page.view)
            self.page.view.show()
            self.page.view.grab_focus()
            self._fill()
        if self.window.get_visible():
            self.window.deiconify()
            self._come_to_front()
        else:
            self.window.show()

    def _come_to_front(self, *_: object) -> bool:
        """The person asked for this window, but by a click into the bar, which never takes the keyboard. GNOME would only
        announce that the window is ready, unless the wish comes the way a dock says it."""
        self._desktop.activate(self.xid, GdkX11.x11_get_server_time(self.window.get_window()))
        return False

    def close(self) -> None:
        self.recorder.stop()
        self._tell_core()
        self.send("closing")
        self.window.hide()
        if self.page and not self._leaving:
            self._leaving = GLib.timeout_add(LAST_WORDS, self._forget)

    def _forget(self) -> bool:
        self._leaving = 0
        if self.page:
            self.window.remove(self.page.view)
            self.page.view.destroy()
            self.page = None
        return False

    def _on_close(self, *_: object) -> bool:
        self.close()
        return True

    # ---- recording a shortcut

    def record(self, on: bool) -> None:
        if not on:
            self.recorder.stop()
        elif self.recorder.start():
            GLib.timeout_add(LOOK, self._still_here)
        else:
            self._recorded([], "", "hotkey_busy")
        self._tell_core()

    def _still_here(self) -> bool:
        """While we hold the keyboard nobody tells us that the person has gone to another window, and what they write there
        would vanish."""
        if self.recorder.on and self._desktop.active() != self.xid:
            self._on_focus_out()
        return self.recorder.on

    def _tell_core(self) -> None:
        """The driver hears the keys too: while we record they are no wish to open the bar."""
        self._receive("recording", {"on": self.recorder.on})

    def _recorded(self, held: list[str], done: str, problem: str) -> None:
        self.send("recorded", held=held, done=done, problem=problem, on=self.recorder.on)

    def _on_key(self, _w: Gtk.Window, event: Gdk.EventKey, down: bool) -> bool:
        if not self.recorder.on:
            return False
        (self.recorder.pressed if down else self.recorder.released)(event)
        if not self.recorder.on:                        # done; the keys are still on their way to the core
            GLib.timeout_add(400, lambda: self._tell_core() or False)
        return True

    def _on_focus_out(self, *_: object) -> bool:
        if self.recorder.on:
            self.recorder.stop()
            self._recorded([], "", "")
            self._tell_core()
        return False
