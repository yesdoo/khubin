"""What we ask of GNOME: is the lock screen there, please keep it away while somebody is at work, is the overview open, close it.

When the screen is locked there is nothing to see, and whatever we typed would go into the field for the password.
"""
from __future__ import annotations

import sys
from typing import Any

# Who knows whether the screen is locked. The last one is KDE's; elsewhere somebody may answer there who does not know.
BUSES = tuple((f"org.{who}.ScreenSaver", f"/org/{who}/ScreenSaver") for who in ("gnome", "cinnamon", "mate", "xfce", "freedesktop"))
IDLE = 8                        # for GNOME's session manager: do not call the session idle


def session_bus() -> Any:
    from gi.repository import Gio
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    bus.set_exit_on_close(False)        # GLib's own habit is to end the process together with the bus
    return bus


def call(to: str, path: str, interface: str, method: str, args: Any, seconds: float) -> None:
    """A message on the session bus. Raises GLib.Error."""
    from gi.repository import Gio
    session_bus().call_sync(to, path, interface, method, args, None, Gio.DBusCallFlags.NONE, round(seconds * 1000))


class Awake:
    """While somebody works through a phone, nobody touches the mouse here, and GNOME would lock the screen after a few
    minutes. GNOME forgets the wish by itself when we end."""

    def __init__(self) -> None:
        self._cookie = 0

    def set(self, on: bool) -> None:
        from gi.repository import Gio, GLib
        if on == bool(self._cookie):
            return
        try:
            method, args = ("Inhibit", GLib.Variant("(susu)", ("khubin", 0, "Working for you", IDLE))) if on else ("Uninhibit", GLib.Variant("(u)", (self._cookie,)))
            got = session_bus().call_sync("org.gnome.SessionManager", "/org/gnome/SessionManager", "org.gnome.SessionManager", method, args, None,
                                           Gio.DBusCallFlags.NO_AUTO_START, 1000)
            self._cookie = got.unpack()[0] if on else 0
        except GLib.Error as e:
            self._cookie = 0
            print(f"driver: the screen may lock itself while we work: {e.message}", file=sys.stderr)


def overview_is_open() -> bool:
    """Takes about 0.3 ms. False when nobody can tell."""
    from gi.repository import Gio, GLib
    try:
        got = session_bus().call_sync("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Get",
                                       GLib.Variant("(ss)", ("org.gnome.Shell", "OverviewActive")), GLib.VariantType("(v)"),
                                       Gio.DBusCallFlags.NO_AUTO_START, 500)
    except GLib.Error:
        return False
    return bool(got.unpack()[0])


def leave_overview() -> None:
    """While GNOME shows its overview, every window is only a small picture in it, also one that is new or brought to the
    front. The overview closes by itself only for what is started from it."""
    from gi.repository import Gio, GLib
    closed = GLib.Variant("(ssv)", ("org.gnome.Shell", "OverviewActive", GLib.Variant("b", False)))
    try:
        call("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Set", closed, 0.5)
    except GLib.Error as e:
        if not e.matches(Gio.dbus_error_quark(), Gio.DBusError.SERVICE_UNKNOWN):        # that is another desktop
            print(f"apps: the overview may still be open: {e.message}", file=sys.stderr)


class Lock:
    def __init__(self) -> None:
        self._bus: Any = None
        self._where: tuple[str, str] | None = None
        self._none = False              # there is no bus on which to ask
        self._said = False              # the last answer

    def is_on(self) -> bool:
        """Asks the desktop; takes about a millisecond. When it is too busy to answer, what it said last counts: a locked screen has not become an open one.
        False when nobody can tell."""
        if self._none:
            return False
        from gi.repository import Gio, GLib
        try:
            self._bus = self._bus or session_bus()
        except GLib.Error:
            self._none = True
            return False
        patience = 1000 if self._said else 150          # ms: every step waits for it, but behind a locked screen nobody is in a hurry
        for where in (self._where,) if self._where else BUSES:
            try:
                got = self._bus.call_sync(*where, where[0], "GetActive", None, GLib.VariantType("(b)"), Gio.DBusCallFlags.NO_AUTO_START, patience)
            except GLib.Error as e:
                if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.TIMED_OUT) or e.matches(Gio.dbus_error_quark(), Gio.DBusError.NO_REPLY):
                    return self._said
                continue                # another desktop, or it has only begun, or is being restarted: ask again with the next picture
            self._where, self._said = where, bool(got.unpack()[0])
            return self._said
        return False
