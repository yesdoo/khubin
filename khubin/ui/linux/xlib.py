"""What GTK 3 cannot do here without cairo bindings, straight through Xlib.

Which parts of a window take the mouse, where the real pointer is, and giving the keyboard back to the program that
had it. This uses a connection of its own: GDK ignores errors on connections it did not open, so a window that closed
a moment ago can never end the ui.
"""
from __future__ import annotations

import ctypes as C
from typing import Iterable, NamedTuple

from ..system import Rect

VOID, INT, UINT, LONG, ULONG = C.c_void_p, C.c_int, C.c_uint, C.c_long, C.c_ulong
P = C.POINTER

SHAPE_INPUT, SHAPE_SET, UNSORTED = 2, 0, 0
CLIENT_MESSAGE = 33
SUBSTRUCTURE = 1 << 19 | 1 << 20            # what a message to the window manager has to be sent with
BUTTON_1 = 1 << 8
FROM_A_PAGER = 2                            # the window manager always follows these requests
NO_WINDOW, REVERT_TO_NONE = 0, 0
VIEWABLE = 2
GENERIC, RAW_PRESS, RAW_RELEASE = 35, 15, 16        # of XInput2
ALL_MICE = 1


class XWindowAttributes(C.Structure):
    _fields_ = [("x", INT), ("y", INT), ("width", INT), ("height", INT), ("border_width", INT), ("depth", INT), ("visual", VOID), ("root", ULONG),
                ("class_", INT), ("bit_gravity", INT), ("win_gravity", INT), ("backing_store", INT), ("backing_planes", ULONG),
                ("backing_pixel", ULONG), ("save_under", INT), ("colormap", ULONG), ("map_installed", INT), ("map_state", INT),
                ("all_event_masks", LONG), ("your_event_mask", LONG), ("do_not_propagate_mask", LONG), ("override_redirect", INT), ("screen", VOID)]


class XRectangle(C.Structure):
    _fields_ = [("x", C.c_short), ("y", C.c_short), ("width", C.c_ushort), ("height", C.c_ushort)]


class ClientMessage(C.Structure):
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", INT), ("display", VOID), ("window", ULONG),
                ("message_type", ULONG), ("format", INT), ("data", LONG * 5)]


class Cookie(C.Structure):
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", INT), ("display", VOID), ("extension", INT), ("evtype", INT), ("cookie", UINT), ("data", VOID)]


class XEvent(C.Union):
    _fields_ = [("client", ClientMessage), ("cookie", Cookie), ("pad", LONG * 24)]


class RawEvent(C.Structure):
    """The beginning of an XIRawEvent."""
    _fields_ = [*Cookie._fields_[:6], ("time", ULONG), ("deviceid", INT), ("sourceid", INT), ("detail", INT)]


class XIEventMask(C.Structure):
    _fields_ = [("deviceid", INT), ("mask_len", INT), ("mask", P(C.c_ubyte))]


class Pointer(NamedTuple):
    x: int
    y: int
    pressed: bool                           # the first button is down
    top: int = 0                            # the window directly below the root that takes the mouse there


def _load() -> tuple[C.CDLL, C.CDLL]:
    x, ext = C.CDLL("libX11.so.6"), C.CDLL("libXext.so.6")
    for lib, name, result, args in (
        (x, "XOpenDisplay", VOID, [C.c_char_p]),
        (x, "XCloseDisplay", INT, [VOID]),
        (x, "XDefaultRootWindow", ULONG, [VOID]),
        (x, "XInternAtom", ULONG, [VOID, C.c_char_p, INT]),
        (x, "XFlush", INT, [VOID]),
        (x, "XSync", INT, [VOID, INT]),
        (x, "XFree", INT, [VOID]),
        (x, "XQueryPointer", INT, [VOID, ULONG, P(ULONG), P(ULONG), P(INT), P(INT), P(INT), P(INT), P(UINT)]),
        (x, "XGetWindowProperty", INT, [VOID, ULONG, ULONG, LONG, LONG, INT, ULONG, P(ULONG), P(INT), P(ULONG), P(ULONG),
                                        P(VOID)]),
        (x, "XSendEvent", INT, [VOID, ULONG, INT, LONG, P(XEvent)]),
        (x, "XSetInputFocus", INT, [VOID, ULONG, INT, ULONG]),
        (x, "XQueryTree", INT, [VOID, ULONG, P(ULONG), P(ULONG), P(P(ULONG)), P(UINT)]),
        (x, "XGetWindowAttributes", INT, [VOID, ULONG, P(XWindowAttributes)]),
        (ext, "XShapeCombineRectangles", None, [VOID, ULONG, INT, INT, INT, P(XRectangle), INT, INT, INT]),
    ):
        f = getattr(lib, name)
        f.restype, f.argtypes = result, args
    return x, ext


class Clicks:
    """Hears every press of the left button, whatever program has the mouse for itself at that moment, and takes it from nobody. For as long as it is
    kept: `end` it."""

    def __init__(self) -> None:
        x, xi = self._x, self._xi = C.CDLL("libX11.so.6"), C.CDLL("libXi.so.6")
        for f, result, args in ((x.XOpenDisplay, VOID, [C.c_char_p]), (x.XCloseDisplay, INT, [VOID]), (x.XDefaultRootWindow, ULONG, [VOID]), (x.XConnectionNumber, INT, [VOID]),
                                (x.XPending, INT, [VOID]), (x.XNextEvent, INT, [VOID, P(XEvent)]), (x.XGetEventData, INT, [VOID, P(Cookie)]), (x.XFreeEventData, None, [VOID, P(Cookie)]),
                                (x.XQueryExtension, INT, [VOID, C.c_char_p, P(INT), P(INT), P(INT)]), (x.XFlush, INT, [VOID]),
                                (xi.XIQueryVersion, INT, [VOID, P(INT), P(INT)]), (xi.XISelectEvents, INT, [VOID, ULONG, P(XIEventMask), INT])):
            f.restype, f.argtypes = result, args
        self._d, code, a, b = x.XOpenDisplay(None), INT(), INT(), INT()
        if not self._d or not x.XQueryExtension(self._d, b"XInputExtension", C.byref(code), C.byref(a), C.byref(b)):
            raise RuntimeError("the X server has no XInput")
        xi.XIQueryVersion(self._d, C.byref(INT(2)), C.byref(INT(2)))
        kinds = (C.c_ubyte * 4)(0, 0, 0, 0)
        for kind in (RAW_PRESS, RAW_RELEASE):
            kinds[kind >> 3] |= 1 << (kind & 7)
        xi.XISelectEvents(self._d, x.XDefaultRootWindow(self._d), C.byref(XIEventMask(ALL_MICE, 4, kinds)), 1)
        x.XFlush(self._d)
        self._code = code.value
        self.fd: int = x.XConnectionNumber(self._d)

    def new(self) -> list[bool]:
        """What has come since: True for down, False for up."""
        out, e = [], XEvent()
        while self._x.XPending(self._d):
            self._x.XNextEvent(self._d, C.byref(e))
            if e.cookie.type == GENERIC and e.cookie.extension == self._code and self._x.XGetEventData(self._d, C.byref(e.cookie)):
                if C.cast(e.cookie.data, P(RawEvent)).contents.detail == 1:
                    out.append(e.cookie.evtype == RAW_PRESS)
                self._x.XFreeEventData(self._d, C.byref(e.cookie))
        return out

    def end(self) -> None:
        self._x.XCloseDisplay(self._d)


class Desktop:
    def __init__(self) -> None:
        self._x, self._ext = _load()
        self._d = self._x.XOpenDisplay(None)
        if not self._d:
            raise RuntimeError("cannot reach the X server (is DISPLAY set?)")
        self._root = self._x.XDefaultRootWindow(self._d)

    def sync(self) -> None:
        """Wait until the server has done everything we asked for."""
        self._x.XSync(self._d, 0)

    # ---- the mouse

    def take_input(self, window: int, rects: Iterable[Rect]) -> None:
        """Only these parts of the window see the mouse; everywhere else it goes to what lies below."""
        items = [XRectangle(q.x, q.y, q.w, q.h) for q in rects]
        self._ext.XShapeCombineRectangles(self._d, window, SHAPE_INPUT, 0, 0, (XRectangle * len(items))(*items), len(items),
                                          SHAPE_SET, UNSORTED)
        self._x.XFlush(self._d)

    def pointer(self) -> Pointer:
        """Where the mouse is, in screen pixels."""
        root, child, mask = ULONG(), ULONG(), UINT()
        x, y, wx, wy = INT(), INT(), INT(), INT()
        self._x.XQueryPointer(self._d, self._root, *map(C.byref, (root, child, x, y, wx, wy, mask)))
        return Pointer(x.value, y.value, bool(mask.value & BUTTON_1), child.value)

    # ---- other windows

    def menus(self) -> set[int]:
        """What is on the screen without being managed by the window manager: menus, lists, tooltips, and our own drawings."""
        root, parent, children, count = ULONG(), ULONG(), P(ULONG)(), UINT()
        if not self._x.XQueryTree(self._d, self._root, *map(C.byref, (root, parent, children, count))) or not children:
            return set()
        try:
            found, a = set(), XWindowAttributes()
            for w in children[:count.value]:
                if self._x.XGetWindowAttributes(self._d, w, C.byref(a)) and a.override_redirect and a.map_state == VIEWABLE and a.width > 16:
                    found.add(w)
            return found
        finally:
            self._x.XFree(children)

    # ---- the keyboard

    def active(self) -> int:
        """The window the person works in, 0 when there is none."""
        found = self._numbers(self._root, "_NET_ACTIVE_WINDOW")
        return found[0] if found else 0

    def activate(self, window: int, time: int) -> None:
        event = XEvent()
        m = event.client
        m.type, m.window, m.message_type, m.format = CLIENT_MESSAGE, window, self._atom("_NET_ACTIVE_WINDOW"), 32
        m.data[0], m.data[1] = FROM_A_PAGER, time
        self._x.XSendEvent(self._d, self._root, 0, SUBSTRUCTURE, C.byref(event))
        self._x.XFlush(self._d)

    def let_go(self, time: int) -> None:
        """Give the keyboard to no window at all. The window manager then picks the one that should have it."""
        self._x.XSetInputFocus(self._d, NO_WINDOW, REVERT_TO_NONE, time)
        self._x.XFlush(self._d)

    def is_on_screen(self, window: int) -> bool:
        """Still open and not minimised. GNOME may go on calling a window active that the person has just minimised."""
        return (window in self._numbers(self._root, "_NET_CLIENT_LIST")
                and self._atom("_NET_WM_STATE_HIDDEN") not in self._numbers(window, "_NET_WM_STATE"))

    def _atom(self, name: str) -> int:
        return self._x.XInternAtom(self._d, name.encode(), 0)

    def _numbers(self, window: int, name: str) -> list[int]:
        """A property that lists windows or atoms, empty when the window does not have it (or has just closed)."""
        kind, size, count, left, data = ULONG(), INT(), ULONG(), ULONG(), VOID()
        failed = self._x.XGetWindowProperty(self._d, window, self._atom(name), 0, 4096, 0, 0, C.byref(kind), C.byref(size),
                                            C.byref(count), C.byref(left), C.byref(data))
        if failed or not data:
            return []
        try:
            return list((ULONG * count.value).from_address(data.value)) if size.value == 32 else []
        finally:
            self._x.XFree(data)
