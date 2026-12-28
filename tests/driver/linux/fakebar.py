"""Stands for Khubin's bar: a window above all others that shows, and takes clicks, only in part of its area.

Prints {"bar": id} and a line for every click it gets. fakebar.py X Y WIDTH HEIGHT (css px); the shown part is the upper 60 px.
For every line it reads it says anew what takes the mouse, as the real one does whenever its words change.
"""
import ctypes as C
import json
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk  # noqa: E402,F401

x, y, w, h = map(int, sys.argv[1:5])
win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
win.set_title("bar")
win.set_visual(Gdk.Screen.get_default().get_rgba_visual())
win.set_app_paintable(True)
win.set_decorated(False)
win.set_keep_above(True)
win.set_type_hint(Gdk.WindowTypeHint.UTILITY)
win.set_default_size(w, h)
css = Gtk.CssProvider()
css.load_from_data(b"window{background:transparent} box{background:#12151C;border-radius:22px} entry{margin:8px}")
Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 800)
outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
outer.set_name("none")
shown = Gtk.EventBox()
box = Gtk.Box()
entry = Gtk.Entry()
box.pack_start(entry, True, True, 0)
shown.add(box)
shown.set_size_request(w, 60)
holder = Gtk.Fixed()
holder.put(shown, 0, 0)
win.add(holder)
win.connect("button-press-event", lambda *_: print(json.dumps({"clicked": True}), flush=True))
entry.connect("changed", lambda e: print(json.dumps({"text": e.get_text()}), flush=True))
win.show_all()
win.move(x, y)


class R(C.Structure):
    _fields_ = [("x", C.c_short), ("y", C.c_short), ("w", C.c_ushort), ("h", C.c_ushort)]


X, E = C.CDLL("libX11.so.6"), C.CDLL("libXext.so.6")
X.XOpenDisplay.restype = C.c_void_p
E.XShapeCombineRectangles.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_int, C.POINTER(R), C.c_int, C.c_int, C.c_int]
d = C.c_void_p(X.XOpenDisplay(None))


def shape():
    s = win.get_scale_factor()
    r = R(0, 0, w * s, 60 * s)
    xid = win.get_window().get_xid()
    E.XShapeCombineRectangles(d, xid, 2, 0, 0, C.byref(r), 1, 0, 0)
    X.XSync(d, 0)
    return xid


def begin():
    print(json.dumps({"bar": shape()}), flush=True)
    GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, lambda f, _: bool(f.readline()) and bool(shape()))
    return False


GLib.timeout_add(600, begin)
Gtk.main()
