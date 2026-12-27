"""The main loop of GTK, and what is asked of GNOME around our windows: the free part of the screen, the mouse, the clipboard."""
from __future__ import annotations

import signal
import sys
from pathlib import Path
from typing import Any, Callable

from gi.repository import Gdk, Gio, GLib, Gtk

from ..system import Area, Pointer, Rect, log
from .programs import programs
from .window import Speck
from .xlib import Desktop


def follow_motion_setting() -> Gio.Settings | None:
    """Switch our animations off when the person has switched GNOME's off, also while we run. GTK should do this by itself,
    but on some desktops the setting does not reach it. The caller has to keep what this returns."""
    source = Gio.SettingsSchemaSource.get_default()
    schema = source and source.lookup("org.gnome.desktop.interface", True)
    if not schema or not schema.has_key("enable-animations"):
        return None
    gnome = Gio.Settings.new("org.gnome.desktop.interface")

    def follow(*_: object) -> None:
        Gtk.Settings.get_default().set_property("gtk-enable-animations", gnome.get_boolean("enable-animations"))

    gnome.connect("changed::enable-animations", follow)
    follow()
    return gnome


class Timer:
    def __init__(self, ms: int, f: Callable[[], bool]):
        self._f = f
        self._id = GLib.timeout_add(ms, self._ring)

    def _ring(self) -> bool:
        again = False
        try:
            again = bool(self._f())
        finally:
            if not again:
                self._id = 0                # GLib complains when it is told to end a timer that has ended
        return again

    def cancel(self) -> None:
        id_, self._id = self._id, 0
        if id_:
            GLib.source_remove(id_)


class Kit:
    def __init__(self) -> None:
        GLib.set_prgname("khubin")
        GLib.set_application_name("Khubin")
        Gdk.set_program_class("Khubin")
        if not Gtk.init_check(sys.argv)[0]:
            raise RuntimeError("cannot open the display")
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
        try:
            Gtk.Window.set_default_icon_from_file(str(Path(__file__).resolve().parents[1] / "icons" / "khubin.svg"))
        except GLib.Error as e:             # no SVG support in this GTK: the settings window has a plain icon
            log(f"our icon cannot be shown: {e.message}")
        self._motion = follow_motion_setting()      # it works as long as it is kept
        self.desktop = Desktop()
        self.speck = Speck(self.desktop)
        self.others: list[int] = []         # the speck neither takes the mouse nor stands in a list of windows: the driver never meets it
        self._at: tuple[float, float] | None = None         # a place on the monitor in use, in root pixels

    # ---------------------------------------------------------------- the main loop

    def run(self, begin: Callable[[], None]) -> int:
        begin()
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, Gtk.main_quit)
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, Gtk.main_quit)
        Gtk.main()
        return 0

    def quit(self) -> None:
        GLib.idle_add(Gtk.main_quit)        # with less haste than `soon`: what the core said last still counts

    def soon(self, f: Callable[[], None]) -> None:
        GLib.idle_add(lambda: f() and False, priority=GLib.PRIORITY_DEFAULT)

    def after(self, ms: int, f: Callable[[], None]) -> Timer:
        return Timer(ms, lambda: f() and False)

    def every(self, ms: int, f: Callable[[], bool]) -> Timer:
        return Timer(ms, f)

    # ---------------------------------------------------------------- the screen

    def use(self, monitor: dict[str, Any]) -> None:
        self._at = monitor["x"] + monitor["w"] / 2, monitor["y"] + monitor["h"] / 2

    def on_change(self, f: Callable[[], None]) -> None:
        screen = Gdk.Screen.get_default()
        screen.connect("monitors-changed", lambda *_: f())
        screen.connect("size-changed", lambda *_: f())
        self.speck.window.connect("notify::scale-factor", lambda *_: f())

    def _monitor(self) -> Gdk.Monitor:
        display = Gdk.Display.get_default()
        if self._at and display.get_n_monitors() > 1:
            k = self.scale()
            return display.get_monitor_at_point(round(self._at[0] / k), round(self._at[1] / k))
        return display.get_primary_monitor() or display.get_monitor(0)

    def origin(self) -> tuple[int, int]:
        """Where GTK has the top left corner of the monitor in use."""
        g = self._monitor().get_geometry()
        return g.x, g.y

    def area(self) -> Area:
        monitor = self._monitor()
        free, whole = monitor.get_workarea(), monitor.get_geometry()
        return Area(Rect(0, 0, whole.width, whole.height), Rect(free.x - whole.x, free.y - whole.y, free.width, free.height))

    def scale(self) -> float:
        return self.speck.window.get_scale_factor()

    def pointer(self) -> Pointer:
        p, k, (x, y) = self.desktop.pointer(), self.scale(), self.origin()
        return Pointer(p.x / k - x, p.y / k - y, p.pressed)

    def animates(self) -> bool:
        return Gtk.Settings.get_default().get_property("gtk-enable-animations")

    # ---------------------------------------------------------------- everything else

    def copy(self, text: str) -> None:
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)

    def programs(self, tell: Callable[[list[dict[str, str]]], None]) -> None:
        tell(programs())

    def leave_overview(self) -> None:
        """GNOME's overview covers the bar and keeps the keyboard. On other desktops nobody answers this, and nothing happens."""
        wish = GLib.Variant("(ssv)", ("org.gnome.Shell", "OverviewActive", GLib.Variant("b", False)))
        try:
            Gio.bus_get_sync(Gio.BusType.SESSION).call("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Set", wish,
                                                       None, Gio.DBusCallFlags.NO_AUTO_START, 1000)
        except GLib.Error as e:
            log(f"the overview cannot be closed: {e.message}")

    def icon(self, words: dict[str, str], act: Callable[[str], None]) -> None:
        """GNOME shows no such icons without an extension."""

    def hotkey(self, text: str, pressed: Callable[[], None]) -> str:
        return ""                           # the driver hears it
