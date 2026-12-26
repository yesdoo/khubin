"""Our windows on GNOME and other X11 desktops: GTK 3, WebKitGTK, and Xlib for what GTK cannot do."""
import os
from types import SimpleNamespace

import gi

# Before GTK is loaded: we place and shape windows through X11, also where a Wayland session offers both.
os.environ["GDK_BACKEND"] = "x11"
# Our pages are painted by the processor, see view.py. Without this WebKit opens the graphics card all the same, and with some
# drivers its windows then stay empty.
os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
# For every module of this folder. Whoever asks for no version gets the newest one, and GTK 4 cannot place a window.
for name, version in (("Gdk", "3.0"), ("GdkX11", "3.0"), ("Gtk", "3.0"), ("WebKit2", "4.1")):
    gi.require_version(name, version)

from .bar import BarHost  # noqa: E402
from .glass import GlassHost  # noqa: E402
from .keys import Keys  # noqa: E402
from .kit import Kit  # noqa: E402
from .panel import PanelHost  # noqa: E402
from .view import View  # noqa: E402

system = SimpleNamespace(Kit=Kit, View=View, BarHost=BarHost, GlassHost=GlassHost, PanelHost=PanelHost, Keys=Keys)
