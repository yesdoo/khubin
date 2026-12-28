"""Plays the person at the mouse, from a process of its own."""
import ctypes as C
import sys
import time

X, T = C.CDLL("libX11.so.6"), C.CDLL("libXtst.so.6")
X.XOpenDisplay.restype = C.c_void_p
X.XFlush.argtypes = [C.c_void_p]
T.XTestFakeRelativeMotionEvent.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_ulong]
T.XTestFakeMotionEvent.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_ulong]
T.XTestFakeKeyEvent.argtypes = T.XTestFakeButtonEvent.argtypes = [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
d = X.XOpenDisplay(None)
for what in sys.argv[1:]:
    kind, _, v = what.partition(":")
    a = [int(n) for n in v.split(",")]
    if kind == "move":
        T.XTestFakeRelativeMotionEvent(d, a[0], a[1], 0)
    elif kind == "goto":
        T.XTestFakeMotionEvent(d, -1, a[0], a[1], 0)
    elif kind in ("press", "down", "up"):
        for on in {"press": (1, 0), "down": (1,), "up": (0,)}[kind]:
            T.XTestFakeKeyEvent(d, a[0], on, 0)
    elif kind == "button":
        for on in (1, 0):
            T.XTestFakeButtonEvent(d, a[0], on, 0)
    elif kind == "sleep":
        time.sleep(a[0] / 1000)
    X.XFlush(d)
time.sleep(0.05)
