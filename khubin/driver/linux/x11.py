"""The X11 libraries the driver needs, through ctypes, and a small class for one connection.

Nothing in here decides anything. Three rules keep it safe:

- one thread per connection: a `Display` is never shared;
- every function has its argument types declared: an undeclared pointer would be cut to 32 bits;
- an X error does not end the process (Xlib's own habit): it is noted, and `trap()` hands it to whoever cares.
"""
from __future__ import annotations

import ctypes as C
import sys
from contextlib import contextmanager
from typing import Iterator, NamedTuple

from ..system import NotHere, Pointer

VOID, INT, UINT, LONG, ULONG, UBYTE, USHORT, BOOL = (
    C.c_void_p, C.c_int, C.c_uint, C.c_long, C.c_ulong, C.c_ubyte, C.c_ushort, C.c_int)
P = C.POINTER

X = C.CDLL("libX11.so.6")
EXT = C.CDLL("libXext.so.6")
TST = C.CDLL("libXtst.so.6")
XI = C.CDLL("libXi.so.6")
COMP = C.CDLL("libXcomposite.so.1")
DAMAGE = C.CDLL("libXdamage.so.1")
RANDR = C.CDLL("libXrandr.so.2")        # GTK needs it too, so it is always there
LIBC = C.CDLL(None, use_errno=True)

# event types and masks
PROPERTY_NOTIFY, CLIENT_MESSAGE, GENERIC_EVENT = 28, 33, 35
SUBSTRUCTURE_NOTIFY, SUBSTRUCTURE_REDIRECT, PROPERTY_CHANGE = 1 << 19, 1 << 20, 1 << 22
XI_RAW_KEY_PRESS, XI_RAW_KEY_RELEASE, XI_RAW_BUTTON_PRESS, XI_RAW_BUTTON_RELEASE, XI_RAW_MOTION = 13, 14, 15, 16, 17
XI_RAW_TOUCH_BEGIN = 22
XI_ALL_MASTERS = 1
XI_POINTER_EMULATED = 1 << 16
XKB_CORE_KEYBOARD = 0x100
XKB_NEW_KEYBOARD = 0
SHIFT, LOCK, CONTROL, MOD1, MOD2, MOD4 = 1, 2, 4, 8, 16, 64
BAD_ACCESS = 10
VIEWABLE, INPUT_ONLY = 2, 2
Z_PIXMAP = 2
ALL_PLANES = 0xFFFFFFFF
SHAPE_INPUT, SHAPE_SET = 2, 0
DAMAGE_NON_EMPTY = 3


class XErrorEvent(C.Structure):
    _fields_ = [("type", INT), ("display", VOID), ("resource", ULONG), ("serial", ULONG), ("code", UBYTE),
                ("request", UBYTE), ("minor", UBYTE)]


class Attributes(C.Structure):
    """XWindowAttributes"""
    _fields_ = [("x", INT), ("y", INT), ("width", INT), ("height", INT), ("border_width", INT), ("depth", INT),
                ("visual", VOID), ("root", ULONG), ("window_class", INT), ("bit_gravity", INT), ("win_gravity", INT),
                ("backing_store", INT), ("backing_planes", ULONG), ("backing_pixel", ULONG), ("save_under", BOOL),
                ("colormap", ULONG), ("map_installed", BOOL), ("map_state", INT), ("all_event_masks", LONG),
                ("your_event_mask", LONG), ("do_not_propagate_mask", LONG), ("override_redirect", BOOL),
                ("screen", VOID)]


class XImage(C.Structure):
    _fields_ = [("width", INT), ("height", INT), ("xoffset", INT), ("format", INT), ("data", VOID),
                ("byte_order", INT), ("bitmap_unit", INT), ("bitmap_bit_order", INT), ("bitmap_pad", INT),
                ("depth", INT), ("bytes_per_line", INT), ("bits_per_pixel", INT), ("red_mask", ULONG),
                ("green_mask", ULONG), ("blue_mask", ULONG), ("obdata", VOID),
                ("create_image", VOID), ("destroy_image", C.CFUNCTYPE(INT, VOID)), ("get_pixel", VOID),
                ("put_pixel", VOID), ("sub_image", VOID), ("add_pixel", VOID)]


class ShmInfo(C.Structure):
    """XShmSegmentInfo"""
    _fields_ = [("shmseg", ULONG), ("shmid", INT), ("shmaddr", VOID), ("read_only", BOOL)]


class Rectangle(C.Structure):
    _fields_ = [("x", C.c_short), ("y", C.c_short), ("width", USHORT), ("height", USHORT)]


class XkbState(C.Structure):
    _fields_ = [("group", UBYTE), ("locked_group", UBYTE), ("base_group", USHORT), ("latched_group", C.c_short),
                ("mods", UBYTE), ("base_mods", UBYTE), ("latched_mods", UBYTE), ("locked_mods", UBYTE),
                ("compat_state", UBYTE), ("grab_mods", UBYTE), ("compat_grab_mods", UBYTE), ("lookup_mods", UBYTE),
                ("compat_lookup_mods", UBYTE), ("ptr_buttons", USHORT)]


class XkbMods(C.Structure):
    _fields_ = [("mask", UBYTE), ("real_mods", UBYTE), ("vmods", USHORT)]


class XkbKTMapEntry(C.Structure):
    _fields_ = [("active", BOOL), ("level", UBYTE), ("mods", XkbMods)]


class XkbKeyType(C.Structure):
    _fields_ = [("mods", XkbMods), ("num_levels", UBYTE), ("map_count", UBYTE), ("map", P(XkbKTMapEntry)),
                ("preserve", P(XkbMods)), ("name", ULONG), ("level_names", P(ULONG))]


class XkbSymMap(C.Structure):
    _fields_ = [("kt_index", UBYTE * 4), ("group_info", UBYTE), ("width", UBYTE), ("offset", USHORT)]


class XkbClientMap(C.Structure):
    _fields_ = [("size_types", UBYTE), ("num_types", UBYTE), ("types", P(XkbKeyType)), ("size_syms", USHORT),
                ("num_syms", USHORT), ("syms", P(ULONG)), ("key_sym_map", P(XkbSymMap)), ("modmap", P(UBYTE))]


class XkbDesc(C.Structure):
    _fields_ = [("dpy", VOID), ("flags", USHORT), ("device_spec", USHORT), ("min_key_code", UBYTE),
                ("max_key_code", UBYTE), ("ctrls", VOID), ("server", VOID), ("map", P(XkbClientMap)),
                ("indicators", VOID), ("names", VOID), ("compat", VOID), ("geom", VOID)]


class ValuatorState(C.Structure):
    _fields_ = [("mask_len", INT), ("mask", P(UBYTE)), ("values", P(C.c_double))]


class RawEvent(C.Structure):
    """XIRawEvent"""
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", BOOL), ("display", VOID), ("extension", INT),
                ("evtype", INT), ("time", ULONG), ("deviceid", INT), ("sourceid", INT), ("detail", INT),
                ("flags", INT), ("valuators", ValuatorState), ("raw_values", P(C.c_double))]


class XIEventMask(C.Structure):
    _fields_ = [("deviceid", INT), ("mask_len", INT), ("mask", P(UBYTE))]


class XIGrabModifiers(C.Structure):
    _fields_ = [("modifiers", INT), ("status", INT)]


class CookieEvent(C.Structure):
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", BOOL), ("display", VOID), ("extension", INT),
                ("evtype", INT), ("cookie", UINT), ("data", VOID)]


class PropertyEvent(C.Structure):
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", BOOL), ("display", VOID), ("window", ULONG),
                ("atom", ULONG), ("time", ULONG), ("state", INT)]


class ClientMessage(C.Structure):
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", BOOL), ("display", VOID), ("window", ULONG),
                ("message_type", ULONG), ("format", INT), ("data", LONG * 5)]


class XkbAnyEvent(C.Structure):
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", BOOL), ("display", VOID), ("time", ULONG),
                ("xkb_type", INT), ("device", UINT)]


class MonitorInfo(C.Structure):
    """XRRMonitorInfo"""
    _fields_ = [("name", ULONG), ("primary", BOOL), ("automatic", BOOL), ("noutput", INT), ("x", INT), ("y", INT), ("width", INT),
                ("height", INT), ("mwidth", INT), ("mheight", INT), ("outputs", VOID)]


class DamageEvent(C.Structure):
    _fields_ = [("type", INT), ("serial", ULONG), ("send_event", BOOL), ("display", VOID), ("drawable", ULONG),
                ("damage", ULONG)]


class XEvent(C.Union):
    _fields_ = [("type", INT), ("cookie", CookieEvent), ("property", PropertyEvent),
                ("client", ClientMessage), ("xkb", XkbAnyEvent), ("damage", DamageEvent), ("pad", LONG * 24)]


def _declare(lib: C.CDLL, table: dict[str, tuple]) -> None:
    for name, (result, *args) in table.items():
        f = getattr(lib, name)
        f.restype, f.argtypes = result, args


_declare(X, {
    "XOpenDisplay": (VOID, C.c_char_p), "XCloseDisplay": (INT, VOID), "XDefaultRootWindow": (ULONG, VOID),
    "XDefaultVisual": (VOID, VOID, INT), "XDefaultDepth": (INT, VOID, INT), "XConnectionNumber": (INT, VOID),
    "XPending": (INT, VOID), "XNextEvent": (INT, VOID, P(XEvent)), "XFlush": (INT, VOID), "XSync": (INT, VOID, BOOL),
    "XGrabServer": (INT, VOID), "XUngrabServer": (INT, VOID), "XFree": (INT, VOID),
    "XInternAtom": (ULONG, VOID, C.c_char_p, BOOL),
    "XGetWindowProperty": (INT, VOID, ULONG, ULONG, LONG, LONG, BOOL, ULONG, P(ULONG), P(INT), P(ULONG), P(ULONG),
                           P(P(UBYTE))),
    "XQueryTree": (INT, VOID, ULONG, P(ULONG), P(ULONG), P(P(ULONG)), P(UINT)),
    "XGetWindowAttributes": (INT, VOID, ULONG, P(Attributes)),
    "XGetGeometry": (INT, VOID, ULONG, P(ULONG), P(INT), P(INT), P(UINT), P(UINT), P(UINT), P(UINT)),
    "XTranslateCoordinates": (BOOL, VOID, ULONG, ULONG, INT, INT, P(INT), P(INT), P(ULONG)),
    "XQueryPointer": (BOOL, VOID, ULONG, P(ULONG), P(ULONG), P(INT), P(INT), P(INT), P(INT), P(UINT)),
    "XGetInputFocus": (INT, VOID, P(ULONG), P(INT)), "XSelectInput": (INT, VOID, ULONG, LONG),
    "XCreateSimpleWindow": (ULONG, VOID, ULONG, INT, INT, UINT, UINT, UINT, ULONG, ULONG), "XDestroyWindow": (INT, VOID, ULONG),
    "XChangeProperty": (INT, VOID, ULONG, ULONG, ULONG, INT, INT, C.c_char_p, INT),
    "XSendEvent": (INT, VOID, ULONG, BOOL, LONG, P(XEvent)),
    "XGrabKey": (INT, VOID, INT, UINT, ULONG, BOOL, INT, INT), "XUngrabKey": (INT, VOID, INT, UINT, ULONG),
    "XQueryExtension": (BOOL, VOID, C.c_char_p, P(INT), P(INT), P(INT)),
    "XGetEventData": (BOOL, VOID, P(CookieEvent)), "XFreeEventData": (None, VOID, P(CookieEvent)),
    "XStringToKeysym": (ULONG, C.c_char_p), "XQueryKeymap": (INT, VOID, P(UBYTE)),
    "XChangeKeyboardMapping": (INT, VOID, INT, INT, P(ULONG), INT),
    "XGetImage": (P(XImage), VOID, ULONG, INT, INT, UINT, UINT, ULONG, INT), "XFreePixmap": (INT, VOID, ULONG),
    "XkbQueryExtension": (BOOL, VOID, P(INT), P(INT), P(INT), P(INT), P(INT)),
    "XkbGetState": (INT, VOID, UINT, P(XkbState)), "XkbLatchGroup": (BOOL, VOID, UINT, INT),
    "XkbLockModifiers": (BOOL, VOID, UINT, UINT, UINT), "XkbLatchModifiers": (BOOL, VOID, UINT, UINT, UINT),
    "XkbGetMap": (P(XkbDesc), VOID, UINT, UINT), "XkbFreeKeyboard": (None, P(XkbDesc), UINT, BOOL),
    "XkbSelectEvents": (BOOL, VOID, UINT, ULONG, ULONG),
})
_declare(EXT, {
    "XShmQueryExtension": (BOOL, VOID), "XShmAttach": (BOOL, VOID, P(ShmInfo)), "XShmDetach": (BOOL, VOID, P(ShmInfo)),
    "XShmCreateImage": (P(XImage), VOID, VOID, UINT, INT, VOID, P(ShmInfo), UINT, UINT),
    "XShmGetImage": (BOOL, VOID, ULONG, P(XImage), INT, INT, ULONG),
    "XShapeCombineRectangles": (None, VOID, ULONG, INT, INT, INT, P(Rectangle), INT, INT, INT),
    "XShapeGetRectangles": (P(Rectangle), VOID, ULONG, INT, P(INT), P(INT)),
})
_declare(TST, {
    "XTestFakeKeyEvent": (INT, VOID, UINT, BOOL, ULONG), "XTestFakeButtonEvent": (INT, VOID, UINT, BOOL, ULONG),
    "XTestFakeMotionEvent": (INT, VOID, INT, INT, INT, ULONG),
})
_declare(XI, {
    "XIQueryVersion": (INT, VOID, P(INT), P(INT)), "XISelectEvents": (INT, VOID, ULONG, P(XIEventMask), INT),
    "XIGrabKeycode": (INT, VOID, INT, INT, ULONG, INT, INT, BOOL, P(XIEventMask), INT, P(XIGrabModifiers)),
})
_declare(COMP, {
    "XCompositeNameWindowPixmap": (ULONG, VOID, ULONG),
})
_declare(DAMAGE, {
    "XDamageQueryExtension": (BOOL, VOID, P(INT), P(INT)), "XDamageCreate": (ULONG, VOID, ULONG, INT),
    "XDamageDestroy": (None, VOID, ULONG), "XDamageSubtract": (None, VOID, ULONG, ULONG, ULONG),
})
_declare(RANDR, {
    "XRRGetMonitors": (P(MonitorInfo), VOID, ULONG, BOOL, P(INT)), "XRRFreeMonitors": (None, P(MonitorInfo)),
})
_declare(LIBC, {
    "shmget": (INT, INT, C.c_size_t, INT), "shmat": (VOID, INT, VOID, INT), "shmdt": (INT, VOID),
    "shmctl": (INT, INT, INT, VOID),
})


# ------------------------------------------------------------------ errors


class NoDisplay(NotHere):
    """There is no X server to talk to, or it lacks something the driver cannot do without."""


class XError(NamedTuple):
    code: int
    request: int
    minor: int
    resource: int

    def __str__(self) -> str:
        return f"X error {self.code} (request {self.request}.{self.minor}, resource {self.resource:#x})"


_errors: dict[int, list[XError]] = {}


@C.CFUNCTYPE(INT, VOID, P(XErrorEvent))
def _note_error(display: int, event) -> int:
    e = event.contents
    notes = _errors.setdefault(display, [])
    if len(notes) < 200:                # an untrapped error in a loop must not eat the memory
        notes.append(XError(e.code, e.request, e.minor, e.resource))
    return 0


X.XSetErrorHandler.argtypes, X.XSetErrorHandler.restype = [VOID], VOID
X.XSetErrorHandler(C.cast(_note_error, VOID))


# ------------------------------------------------------------------ one connection


class Display:
    def __init__(self, name: str | None = None):
        self.p = X.XOpenDisplay(name.encode() if name else None)
        if not self.p:
            raise NoDisplay("cannot reach the X server (is DISPLAY set?)")
        _errors[self.p] = []
        self.root: int = X.XDefaultRootWindow(self.p)
        self.fd: int = X.XConnectionNumber(self.p)
        self._atoms: dict[str, int] = {}

    def close(self) -> None:
        if self.p:
            p, self.p = self.p, None
            X.XCloseDisplay(p)
            _errors.pop(p, None)

    def flush(self) -> None:
        X.XFlush(self.p)

    def sync(self) -> None:
        """Wait until the server has carried out everything sent so far."""
        X.XSync(self.p, 0)

    # ---- errors

    @contextmanager
    def trap(self) -> Iterator[list[XError]]:
        """Collect the errors of the requests made in the block. The list is complete once the block has ended."""
        self.sync()
        self.log_errors()
        caught: list[XError] = []
        try:
            yield caught
        finally:
            self.sync()
            notes = _errors[self.p]
            caught += notes
            notes.clear()

    def log_errors(self) -> None:
        """Errors nobody waited for: nearly always a window that closed while we looked at it."""
        notes = _errors.get(self.p)
        if notes:
            print(f"driver: {len(notes)} untrapped, first {notes[0]}", file=sys.stderr, flush=True)
            notes.clear()

    # ---- windows and properties

    def atom(self, name: str) -> int:
        a = self._atoms.get(name)
        if a is None:
            a = self._atoms[name] = X.XInternAtom(self.p, name.encode(), 0)
        return a

    def prop(self, window: int, name: str, longs: int = 4096) -> tuple[int, bytes] | None:
        """(format, raw value) of a window property, None when it is not set. 32 bit items take 8 bytes each."""
        kind, size, count, left, data = ULONG(), INT(), ULONG(), ULONG(), P(UBYTE)()
        failed = X.XGetWindowProperty(self.p, window, self.atom(name), 0, longs, 0, 0, C.byref(kind), C.byref(size),
                                      C.byref(count), C.byref(left), C.byref(data))
        if failed or not data:
            return None
        try:
            if not kind.value:
                return None
            width = {8: 1, 16: 2, 32: C.sizeof(LONG)}[size.value]
            return size.value, C.string_at(data, count.value * width)
        finally:
            X.XFree(data)

    def numbers(self, window: int, name: str) -> list[int]:
        """A property made of 32 bit items (window ids, atoms, cardinals)."""
        got = self.prop(window, name)
        if not got or got[0] != 32:
            return []
        return [v & 0xFFFFFFFF for v in memoryview(got[1]).cast("l")]

    def text(self, window: int, *names: str) -> str:
        """The first of these text properties that is set."""
        for name in names:
            got = self.prop(window, name)
            if got and got[0] == 8 and got[1]:
                try:
                    return got[1].decode()
                except UnicodeDecodeError:
                    return got[1].decode("latin-1")
        return ""

    def children(self, window: int) -> list[int]:
        """Child windows, lowest first."""
        root, parent, kids, count = ULONG(), ULONG(), P(ULONG)(), UINT()
        if not X.XQueryTree(self.p, window, C.byref(root), C.byref(parent), C.byref(kids), C.byref(count)):
            return []
        try:
            return kids[:count.value] if kids else []
        finally:
            if kids:
                X.XFree(kids)

    def parent(self, window: int) -> int:
        root, parent, kids, count = ULONG(), ULONG(), P(ULONG)(), UINT()
        if not X.XQueryTree(self.p, window, C.byref(root), C.byref(parent), C.byref(kids), C.byref(count)):
            return 0
        if kids:
            X.XFree(kids)
        return parent.value

    def toplevel(self, window: int) -> int:
        """The direct child of the root that holds this window (its frame, or the window itself), or 0."""
        for _ in range(64):             # a window tree is never this deep
            if window in (0, 1, self.root):
                return 0
            above = self.parent(window)
            if above == self.root:
                return window
            window = above
        return 0

    def attributes(self, window: int) -> Attributes | None:
        a = Attributes()
        return a if X.XGetWindowAttributes(self.p, window, C.byref(a)) else None

    def size(self) -> tuple[int, int]:
        """The size of the screen right now (it changes with xrandr, a new monitor or a remote session)."""
        root, x, y, w, h, border, depth = ULONG(), INT(), INT(), UINT(), UINT(), UINT(), UINT()
        if not X.XGetGeometry(self.p, self.root, *map(C.byref, (root, x, y, w, h, border, depth))):
            raise NoDisplay("the X server does not answer")
        return w.value, h.value

    def on_root(self, x: int, y: int) -> tuple[int, int]:
        """A place as this connection counts it, in pixels of the root window."""
        return x, y

    def origin(self, window: int) -> tuple[int, int] | None:
        """Where the inside of a window starts on the screen."""
        x, y, child = INT(), INT(), ULONG()
        if not X.XTranslateCoordinates(self.p, window, self.root, 0, 0, C.byref(x), C.byref(y), C.byref(child)):
            return None
        return x.value, y.value

    def pointer(self) -> Pointer:
        root, child = ULONG(), ULONG()
        x, y, wx, wy, mask = INT(), INT(), INT(), INT(), UINT()
        X.XQueryPointer(self.p, self.root, *map(C.byref, (root, child, x, y, wx, wy, mask)))
        return Pointer(x.value, y.value)

    def message(self, window: int, name: str, *data: int) -> None:
        """Ask the window manager for something (EWMH client message to the root window)."""
        e = XEvent()
        m = e.client
        m.type, m.window, m.message_type, m.format = CLIENT_MESSAGE, window, self.atom(name), 32
        for i, value in enumerate(data):
            m.data[i] = value
        X.XSendEvent(self.p, self.root, 0, SUBSTRUCTURE_NOTIFY | SUBSTRUCTURE_REDIRECT, C.byref(e))
        self.flush()

    def extension(self, name: str) -> int:
        """The major opcode of an extension, 0 when the server lacks it."""
        major, event, error = INT(), INT(), INT()
        found = X.XQueryExtension(self.p, name.encode(), C.byref(major), C.byref(event), C.byref(error))
        return major.value if found else 0


def event_mask(*kinds: int) -> C.Array:
    """The bit field XInput2 wants for a set of event types."""
    bits = (UBYTE * 4)()
    for k in kinds:
        bits[k >> 3] |= 1 << (k & 7)
    return bits
