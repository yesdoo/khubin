"""The window of the bar: where it sits, which parts of it take the mouse, and when it has the keyboard."""
from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: E402

from .bridge import Page
from .xlib import Desktop, Rect, rounded

FRAME = 16                                  # ms between two looks at the mouse while something follows it
SETTLED = 400                               # ms after which GNOME has made up its mind about a screen that has changed
LOOK_AGAIN = 100                            # ms between two looks whether GNOME has given the keyboard back
REFUSED = 1000                              # ms after which GNOME does not mean to give it any more. It takes some 10, more on a busy machine


def _overlap(a: Rect, b: Rect) -> int:
    return max(0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x)) * max(0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))


def see_through(window: Gtk.Window) -> None:
    window.set_visual(window.get_screen().get_rgba_visual() or window.get_screen().get_system_visual())
    window.set_app_paintable(True)


def when_screen_changes(window: Gtk.Window, fit: Callable[[], None]) -> None:
    """Call `fit` when the resolution, the scale or the monitors have changed: at once, and again a little later. GNOME works
    out the free part of the new screen only after that, and nobody tells us when it has."""
    def changed(*_: object) -> None:
        fit()
        GLib.timeout_add(SETTLED, lambda: fit() or False)

    window.get_screen().connect("monitors-changed", changed)
    window.get_screen().connect("size-changed", changed)
    window.connect("notify::scale-factor", changed)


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
        w = self._window = Gtk.Window(type=Gtk.WindowType.POPUP)
        w.set_title("Tandem")
        see_through(w)
        w.set_accept_focus(False)
        w.set_size_request(1, 1)
        w.resize(1, 1)
        w.move(0, 0)
        w.realize()
        w.get_display().sync()              # the X server has to know the window before our other connection speaks of it
        desktop.take_input(w.get_window().get_xid(), [])

    def wake(self) -> None:
        """A window of ours has come, or takes the mouse in other places than before."""
        for timer in self._timers:
            GLib.source_remove(timer)
        self._timers = [GLib.timeout_add(ms + (0 if on else 30), self._blink, on) for ms in self.AFTER for on in (True, False)]

    def _blink(self, on: bool) -> bool:
        self._timers.pop(0)
        self._window.set_visible(on)
        return False


class BarWindow:
    """A window of one fixed size, mostly empty. Only the parts that show something take the mouse."""

    WIDTH, HEIGHT = 584, 660
    EDGE = 12                               # between the capsule and the side of the screen, at the left and right end
    SLOTS = {"left": 0.0, "center": 0.5, "right": 1.0}
    ROOM = (460, 222)                       # what the capsule and the sentence below it may cover, from the top of the window on
    CARD = 400                              # its height when a question is open
    GLIDE = 11                              # pictures that the bar takes to its other place
    BACK_AFTER = 3000                       # ms after the last drawing has gone; in a lesson the next one often comes soon

    def __init__(self, desktop: Desktop, speck: Speck, receive: Callable[[str, dict], None], lost: Callable[[], None],
                 on_focus: Callable[[bool, bool], None], on_place: Callable[[str], None]):
        self._desktop, self._speck, self._on_focus, self._on_place = desktop, speck, on_focus, on_place
        self.at = 0.5                       # where along the top: 0 is the left end, 1 the right end
        self.slot = "center"                # the place it remembers
        self.focused = False
        self._waiting = 0                   # the timer while GNOME has borrowed the keyboard
        self.rects: list[dict] = []         # the parts that take the mouse, in css px
        self._home: float | None = None     # where it belongs while it makes room for a drawing
        self._gliding = self._returning = 0     # timers
        self._want_focus = False
        self._since = 0                     # how old that wish is, in the server's time. 0: they want it now
        self._asked = 0                     # the timer while GNOME has not granted it
        self._before = 0                    # the window that had the keyboard before us
        w = self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        w.set_title("Tandem")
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
        self.page = Page("bar", receive, lost, exact=True)
        self.page.view.set_size_request(self.WIDTH, self.HEIGHT)
        w.add(self.page.view)
        self.page.view.show()
        self.page.view.grab_focus()
        self.page.view.connect("leave-notify-event", really_leave)
        w.connect("map-event", self._on_map)
        w.connect("focus-in-event", self._on_focus_change, True)
        w.connect("focus-out-event", self._on_focus_change, False)
        w.connect("delete-event", lambda *_: True)
        when_screen_changes(w, self._fit)
        w.realize()
        w.get_display().sync()              # the X server has to know the window before our other connection speaks of it
        self.take_input([])
        self.place()

    @property
    def xid(self) -> int:
        return self.window.get_window().get_xid()

    # ---- showing

    def show(self) -> None:
        if not self.window.get_visible():
            self.place()
            self.window.show()
            self.window.set_keep_above(True)
            self._speck.wake()

    def hide(self) -> None:
        self.window.hide()

    def _fit(self) -> None:
        self.place()
        self.take_input(self.rects)        # with the new scale

    def take_input(self, rects: list[dict]) -> None:
        self.rects = rects
        k = self.window.get_scale_factor()
        self._desktop.take_input(self.xid, [q for r in rects for q in rounded(
            round(r["x"] * k), round(r["y"] * k), round(r["w"] * k), round(r["h"] * k), round(r.get("r", 0) * k))])
        if self.window.get_visible():
            self._speck.wake()

    # ---- where it sits

    def put(self, slot: str) -> None:
        """Go to one of the three places. A bar that was dragged a little beside its place stays where it is."""
        if slot != self.slot and slot in self.SLOTS:
            self._stay()
            self.slot, self.at = slot, self.SLOTS[slot]
            self.place()

    def _ends(self) -> tuple[float, float, float, int]:
        """Where our window has to be for a capsule at the left end, in the middle and at the right end, and its top.
        It never leaves the free part of the screen, because GNOME would push it back. The middle is the middle of the
        screen, below the clock."""
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        free, whole = monitor.get_workarea(), monitor.get_geometry()
        return free.x, whole.x + (whole.width - self.WIDTH) / 2, free.x + free.width - self.WIDTH, free.y

    def place(self) -> None:
        """Just below the panel. The page moves the capsule inside the window by the same share, so that a capsule at
        the left end grows to the right only, and one in the middle to both sides."""
        self.window.move(*self._corner(self.at))
        self.page.send("anchor", at=self.at)

    def _corner(self, at: float) -> tuple[int, int]:
        """Where the window is when the bar is there."""
        left, middle, right, top = self._ends()
        return round(left + (middle - left) * at * 2 if at < 0.5 else middle + (right - middle) * (at * 2 - 1)), top

    # ---- making room for a drawing

    def room(self, at: float, card: bool = False) -> Rect:
        """What the bar and whatever opens below it may cover when it is there, on the screen in css px."""
        (x, y), (w, h) = self._corner(at), self.ROOM
        return Rect(round(x + self.EDGE + at * (self.WIDTH - 2 * self.EDGE - w)), y, w, self.CARD if card else h)

    def make_room(self, spots: list[Rect], card: bool = False) -> Rect:
        """These places are pointed at, so the person has to see them, and may have to click there. Go to that end of the screen
        where we hide the least of them. Returns what we may cover there."""
        def hidden(at: float) -> float:
            r = self.room(at, card)
            return sum(_overlap(r, q) / max(1, q.w * q.h) for q in spots)
        home = self.at if self._home is None else self._home
        best = min((home, *sorted(self.SLOTS.values(), key=lambda at: abs(at - home))), key=lambda at: round(hidden(at), 1))
        if self._returning:
            GLib.source_remove(self._returning)
            self._returning = 0
        if best != self.at:
            self._home = home if best != home else None
            self._glide(best)
        return self.room(best, card)

    def come_back(self) -> None:
        """Nothing is drawn any more."""
        if self._home is not None and not self._returning:
            self._returning = GLib.timeout_add(self.BACK_AFTER, self._go_home)

    def _go_home(self) -> bool:
        self._returning, home, self._home = 0, self._home, None
        self._glide(home)
        return False

    def _glide(self, to: float) -> None:
        if self._gliding:
            GLib.source_remove(self._gliding)
            self._gliding = 0
        start, steps = self.at, iter(range(1, self.GLIDE + 1))
        if not self.window.get_mapped() or not self.window.get_settings().get_property("gtk-enable-animations"):
            steps = iter([self.GLIDE])

        def step() -> bool:
            p = next(steps, self.GLIDE) / self.GLIDE
            self.at = to if p == 1 else start + (to - start) * p * p * (3 - 2 * p)
            self.place()
            if p == 1:
                self._gliding = 0
            return p < 1
        if step():
            self._gliding = GLib.timeout_add(FRAME, step)

    def _stay(self) -> None:
        """They have moved it themselves."""
        for timer in (self._gliding, self._returning):
            if timer:
                GLib.source_remove(timer)
        self._gliding = self._returning = 0
        self._home = None

    def drag(self, grip: float, width: float) -> None:
        """Follow the mouse along the top until the button is let go; then remember the nearest place."""
        self._stay()
        k = self.window.get_scale_factor()
        spare = self.WIDTH - 2 * self.EDGE - width
        # where the left side of the capsule is on the screen at the three places
        left, middle, right = (x + self.EDGE + share * spare for x, share in zip(self._ends(), self.SLOTS.values()))

        def follow() -> bool:
            p = self._desktop.pointer()
            x = min(right, max(left, p.x / k - grip))
            self.at = (x - left) / (middle - left) / 2 if x < middle else 0.5 + (x - middle) / (right - middle) / 2
            if not p.pressed:
                self.slot, there = min(self.SLOTS.items(), key=lambda s: abs(s[1] - self.at))
                if abs(there - self.at) < 0.05:
                    self.at = there         # close enough: sit exactly in the place
                self._on_place(self.slot)
            self.place()
            return p.pressed

        GLib.timeout_add(FRAME, follow)

    # ---- the keyboard

    def take_focus(self, age: float = 0) -> None:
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
            if now != self.xid:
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
        if not self.focused and self._desktop.active() != self.xid:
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
        return self._want_focus and self.window.get_mapped() and self._desktop.active() in (0, self.xid)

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
