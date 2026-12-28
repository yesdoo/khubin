"""Stands for Khubin's drawings: a clear window over the whole screen with one orange square on it. The mouse goes through.

fakeglass.py X Y SIZE [follow] (css px)     prints {"glass": id}. follow: the square flies after the mouse, as Khubin's arrowhead does
"""
import ctypes as C
import json
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: E402,F401

x, y, size = map(int, sys.argv[1:4])
screen = Gdk.Screen.get_default()
win = Gtk.Window(type=Gtk.WindowType.POPUP)
win.set_visual(screen.get_rgba_visual())
win.set_app_paintable(True)
css = Gtk.CssProvider()
css.load_from_data(b"window{background:transparent} box{background:#ff7a1a}")
Gtk.StyleContext.add_provider_for_screen(screen, css, 800)
square = Gtk.Box()
square.set_size_request(size, size)
sheet = Gtk.Fixed()
sheet.put(square, x, y)
win.add(sheet)
area = Gdk.Display.get_default().get_monitor(0).get_geometry()
win.resize(area.width, area.height - 1)
win.show_all()


def through():
    X, E = C.CDLL("libX11.so.6"), C.CDLL("libXext.so.6")
    X.XOpenDisplay.restype = C.c_void_p
    d = C.c_void_p(X.XOpenDisplay(None))
    xid = win.get_window().get_xid()
    E.XShapeCombineRectangles.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_int, C.c_void_p, C.c_int, C.c_int, C.c_int]
    E.XShapeCombineRectangles(d, xid, 2, 0, 0, None, 0, 0, 0)
    X.XSync(d, 0)
    print(json.dumps({"glass": xid}), flush=True)
    return False


def follow():
    global x, y
    _, px, py = Gdk.Display.get_default().get_default_seat().get_pointer().get_position()
    x, y = x + (px + 6 - x) * .4, y + (py + 6 - y) * .4
    if abs(px + 6 - x) + abs(py + 6 - y) > .5:
        sheet.move(square, round(x), round(y))
    return True


if sys.argv[4:] == ["follow"]:
    GLib.timeout_add(16, follow)
GLib.timeout_add(400, through)
Gtk.main()
