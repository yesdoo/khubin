"""The window of the bar on GNOME: what makes it float, which parts of it take the mouse, and when it has the keyboard."""
from __future__ import annotations

from time import monotonic
from typing import Callable

from gi.repository import Gdk, GdkX11, GLib, Gtk

from ..bar import SETTLED, rounded
from ..system import Rect, log
from .kit import Kit
from .view import View
from .window import realized, really_leave, see_through
from .xlib import Clicks, Pointer

LOOK_AGAIN = 100                            # ms between two looks whether GNOME has given the keyboard back
SWALLOWED = 60                              # ms after the button was let go in which a click that is ours has come to us
REFUSED = 1000                              # ms after which GNOME does not mean to give it any more. It takes some 10, more on a busy machine


class BarHost:
    def __init__(self, kit: Kit, view: View, size: tuple[int, int], on_focus: Callable[[bool, bool], None]):
        self._kit, self._desktop, self._on_focus = kit, kit.desktop, on_focus
        self.focused = False
        self._waiting = 0                   # the timer while GNOME has borrowed the keyboard
        self._want_focus = False
        self._since = 0                     # how old that wish is, in the server's time. 0: they want it now
        self._asked = 0                     # the timer while GNOME has not granted it
        self._before = 0                    # the window that had the keyboard before us
        self._parts: list[Rect] = []        # what takes the mouse, in real pixels
        self._through = False               # nothing does: a click of the AI goes to what lies below
        self._clicks: Clicks | None = None  # while a question is open
        self._listening = 0
        self._down: Pointer | None = None   # where the button went down, if that was on us
        self._heard = 0.0                   # when a press has come to us in the usual way
        self._view = view.widget
        view.widget.connect("button-press-event", self._on_press)
        w = self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        w.set_title("Khubin")
        w.set_role("bar")
        see_through(w)
        w.set_decorated(False)
        w.set_resizable(False)
        # A managed window: that is what gives it the keyboard and input methods. As a utility window that stays above
        # it is missing from the dock and from alt-tab, appears without animation and stays over fullscreen windows.
        w.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        w.set_keep_above(True)
        w.set_skip_taskbar_hint(True)
        w.set_skip_pager_hint(True)
        w.stick()
        w.set_accept_focus(False)
        w.set_focus_on_map(False)
        w.add_events(Gdk.EventMask.PROPERTY_CHANGE_MASK)            # needed to ask for the server's time
        view.widget.set_size_request(*size)
        w.add(view.widget)
        view.widget.show()
        view.widget.grab_focus()
        view.widget.connect("leave-notify-event", really_leave)
        w.connect("map-event", self._on_map)
        w.connect("focus-in-event", self._on_focus_change, True)
        w.connect("focus-out-event", self._on_focus_change, False)
        w.connect("delete-event", lambda *_: True)
        self.id = realized(w)

    # ---- showing

    def show(self) -> None:
        self.window.show()
        self.window.set_keep_above(True)
        self._kit.speck.wake()

    def hide(self) -> None:
        self.window.hide()

    def visible(self) -> bool:
        return self.window.get_visible()

    def move(self, x: int, y: int) -> None:
        left, top = self._kit.origin()
        self.window.move(left + x, top + y)

    def take_input(self, rects: list[dict]) -> None:
        k = self.window.get_scale_factor()
        self._parts = [q for r in rects for q in rounded(
            round(r["x"] * k), round(r["y"] * k), round(r["w"] * k), round(r["h"] * k), round(r.get("r", 0) * k))]
        self._shape()

    def let_through(self, on: bool) -> None:
        """The driver can do this without us here, and does."""
        self._through = on
        self._shape()
        self._desktop.sync()

    def _shape(self) -> None:
        self._desktop.take_input(self.id, [] if self._through else self._parts)
        if self.window.get_visible():
            self._kit.speck.wake()

    # ---- clicks that a menu swallows

    def asks(self, on: bool) -> None:
        """A menu of a program has the mouse for itself as long as it is open: the X server gives it every click, also one on our button, and
        it only closes. The person would have to answer twice. So we listen to the mouse ourselves while a question is open."""
        if on and not self._clicks:
            try:
                self._clicks, self._down = Clicks(), None
            except (RuntimeError, OSError) as e:
                log(f"a click that a menu swallows will not count: {e}")
                return
            self._listening = GLib.io_add_watch(self._clicks.fd, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, self._hear)
        elif not on and self._clicks:
            GLib.source_remove(self._listening)
            self._clicks.end()
            self._clicks = None

    def _on_press(self, *_: object) -> bool:
        self._heard = monotonic()
        return False

    def _hear(self, *_: object) -> bool:
        for pressed in self._clicks.new():
            p = self._desktop.pointer()
            if pressed:
                # Without a program in front it is GNOME that has the mouse: its calendar lies over us and is no window.
                self._down = p if p.top == self.id and self._desktop.active() else None
                self._since = monotonic()
            elif self._down and p.top == self.id:
                GLib.timeout_add(SWALLOWED, self._click, self._clicks, self._down, p, self._since)
        return True

    def _click(self, question: Clicks, down: Pointer, up: Pointer, since: float) -> bool:
        """Hand the page what it would have got without the menu. It decides as always whether that counts."""
        if self._heard > since - SWALLOWED / 1000 or self._clicks is not question:
            return False
        window, k = self._view.get_window(), self.window.get_scale_factor()
        _, left, top = window.get_origin()
        for kind, p, state in ((Gdk.EventType.BUTTON_PRESS, down, 0), (Gdk.EventType.BUTTON_RELEASE, up, Gdk.ModifierType.BUTTON1_MASK)):
            e = Gdk.Event.new(kind)
            b = e.button
            b.window, b.time, b.button, b.state = window, self._time(), 1, state
            b.x_root, b.y_root = p.x / k, p.y / k
            b.x, b.y = b.x_root - left, b.y_root - top
            e.set_device(window.get_display().get_default_seat().get_pointer())
            Gtk.main_do_event(e)
        return False

    # ---- the keyboard

    def take_focus(self, age: float) -> None:
        """Only on the person's own wish: they clicked into a text field, used the shortcut, or started us so many seconds ago.
        Whoever goes on writing a letter while we start must not find half of it in our bar. So GNOME hears how old that wish
        is, and does not grant it when they have clicked or pressed a key since. It is asked when it knows for certain where
        our window takes the mouse and where a click is meant for the letter, see Speck."""
        self._want_focus, self._since = True, (self._time() - round(age * 1000)) % 2 ** 32 if age else 0
        if self.window.get_mapped():
            self._on_map()

    def _ask(self) -> bool:
        if self._want_focus and self.window.get_mapped() and not self.focused:
            now = self._desktop.active()
            if now != self.id:
                self._before = now
            self.window.set_accept_focus(True)
            self.window.get_window().focus(self._since or self._time())
            if self._asked:
                GLib.source_remove(self._asked)
            self._asked = GLib.timeout_add(REFUSED, self._granted)
        return False

    def _granted(self) -> bool:
        """A window that would take the keyboard must not stand about for long: GNOME gives it to such a one when another closes."""
        self._asked = 0
        if self._want_focus and not self._waiting and self._still_borrowed():
            self._waiting = GLib.timeout_add(LOOK_AGAIN, self._still_borrowed)
        return False

    def drop_focus(self) -> None:
        """Give the keyboard back to the program that had it."""
        self._want_focus = False
        self.window.set_accept_focus(False)
        if not self.focused and self._desktop.active() != self.id:
            return
        if self._before and self._desktop.is_on_screen(self._before):
            self._desktop.activate(self._before, self._time())
        else:
            self._desktop.let_go(self._time())

    def _time(self) -> int:
        """The X server's clock: GNOME ignores wishes that are older than the last key or click."""
        return GdkX11.x11_get_server_time(self.window.get_window())

    def _on_map(self, *_: object) -> bool:
        """A window can only be given the keyboard once it is on the screen."""
        if self._since:
            GLib.timeout_add(SETTLED, self._ask)
        else:
            self._ask()
        return False

    def _on_focus_change(self, _w: Gtk.Window, _e: Gdk.EventFocus, on: bool) -> bool:
        self.focused = on
        if not on and not self._borrowed():
            self._lost()
            return False
        self._on_focus(on, not on)
        if not on and not self._waiting:
            self._waiting = GLib.timeout_add(LOOK_AGAIN, self._still_borrowed)
        return False

    def _borrowed(self) -> bool:
        """GNOME takes the keyboard for a moment to switch the layout, for its menus and for the overview, and then gives it
        back to the window that had it, but only if that still takes it. Until then no other window is in front."""
        return self._want_focus and self.window.get_mapped() and self._desktop.active() in (0, self.id)

    def _still_borrowed(self) -> bool:
        if not self.focused and self._borrowed():
            return True
        self._waiting = 0
        if not self.focused:
            self._lost()
        return False

    def _lost(self) -> None:
        self._want_focus = False
        self.window.set_accept_focus(False)
        self._on_focus(False, False)
