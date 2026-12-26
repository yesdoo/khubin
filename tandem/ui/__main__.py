"""The face of Tandem, started by the core as `python -m tandem.ui`: the bar, the drawings, the settings window."""
from __future__ import annotations

import os
import signal
import sys
import threading
from pathlib import Path

# Before GTK is loaded: we place and shape windows through X11, also where a Wayland session offers both.
os.environ["GDK_BACKEND"] = "x11"
# Our pages are painted by the processor, see bridge.py. Without this WebKit opens the graphics card all the same, and with some
# drivers its windows then stay empty.
os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from .. import wire  # noqa: E402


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


def main() -> int:
    conn = wire.Conn()                      # first of all: from here on nothing else can write to the core's pipe
    GLib.set_prgname("tandem")
    GLib.set_application_name("Tandem")
    Gdk.set_program_class("Tandem")
    if not Gtk.init_check(sys.argv)[0]:
        print("ui: cannot open the display", file=sys.stderr)
        return 1
    Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
    try:
        Gtk.Window.set_default_icon_from_file(str(Path(__file__).parent / "icons" / "tandem.svg"))
    except GLib.Error as e:                 # no SVG support in this GTK: the settings window has a plain icon
        print(f"ui: our icon cannot be shown: {e.message}", file=sys.stderr, flush=True)
    motion = follow_motion_setting()        # noqa: F841 (it works as long as it is kept)
    from .app import App

    app = App(conn)

    def listen() -> None:
        try:
            for m, _data in conn.messages():
                GLib.idle_add(app.from_core, m, priority=GLib.PRIORITY_DEFAULT)
        except ValueError as e:
            print(f"ui: the core's messages broke off: {e}", file=sys.stderr, flush=True)
        GLib.idle_add(Gtk.main_quit)        # the core is gone, and so are we

    threading.Thread(target=listen, daemon=True, name="wire").start()
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGTERM, Gtk.main_quit)
    GLib.unix_signal_add(GLib.PRIORITY_HIGH, signal.SIGINT, Gtk.main_quit)
    Gtk.main()
    return 0


if __name__ == "__main__":
    # Not sys.exit: the thread that listens to the core may still wait for it, and Python would then end with a crash report.
    os._exit(main())
