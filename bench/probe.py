#!/usr/bin/env python3
"""What the bench itself sees and does on a virtual screen, straight through X, independent of Khubin's own driver.

It runs as a short separate program (see Desk.probe), so that a screen that stopped answering can only hang this
program, which is then ended.

  probe.py windows                 the open windows, bottom to top, as JSON
  probe.py shot OUT [1920x1080]    save the screen with the mouse pointer on it
  probe.py clip | setclip          read the clipboard as JSON, or set it from standard input
  probe.py person JSON             act as the person: [["move",x,y],["click",x,y],["key","ctrl+t"],["type","abc"],["wait",0.2]]
  probe.py window VERB ID [x y w h]   front, close, minimize or place a window, or move it to a workspace, through the window manager
  probe.py reset                   first layout and workspace, buttons and keys released, pointer in the middle
  probe.py places PROGRAM [A5 ...] where the named things of a program are, as it tells the screen readers
"""
from __future__ import annotations

import ctypes as C
import json
import sys
import time

Window, Atom, Display = C.c_ulong, C.c_ulong, C.c_void_p
P = C.POINTER
MODIFIERS = {"ctrl": "Control_L", "alt": "Alt_L", "shift": "Shift_L", "super": "Super_L"}


class XImage(C.Structure):
    _fields_ = [("width", C.c_int), ("height", C.c_int), ("xoffset", C.c_int), ("format", C.c_int), ("data", C.c_void_p),
                ("byte_order", C.c_int), ("unit", C.c_int), ("bit_order", C.c_int), ("pad", C.c_int), ("depth", C.c_int),
                ("bytes_per_line", C.c_int), ("bits_per_pixel", C.c_int)]


class Cursor(C.Structure):
    _fields_ = [("x", C.c_short), ("y", C.c_short), ("width", C.c_ushort), ("height", C.c_ushort), ("xhot", C.c_ushort),
                ("yhot", C.c_ushort), ("serial", C.c_ulong), ("pixels", P(C.c_ulong)), ("atom", Atom), ("name", C.c_char_p)]


class ClientMessage(C.Structure):
    _fields_ = [("type", C.c_int), ("serial", C.c_ulong), ("sent", C.c_int), ("display", C.c_void_p), ("window", Window),
                ("kind", Atom), ("format", C.c_int), ("data", C.c_long * 5), ("pad", C.c_long * 12)]


def _load() -> C.CDLL:
    x = C.CDLL("libX11.so.6")
    for name, result, args in (
        ("XOpenDisplay", Display, [C.c_char_p]),
        ("XDefaultRootWindow", Window, [Display]),
        ("XDisplayWidth", C.c_int, [Display, C.c_int]),
        ("XDisplayHeight", C.c_int, [Display, C.c_int]),
        ("XInternAtom", Atom, [Display, C.c_char_p, C.c_int]),
        ("XGetAtomName", C.c_void_p, [Display, Atom]),
        ("XGetWindowProperty", C.c_int, [Display, Window, Atom, C.c_long, C.c_long, C.c_int, Atom, P(Atom), P(C.c_int),
                                         P(C.c_ulong), P(C.c_ulong), P(C.c_void_p)]),
        ("XGetGeometry", C.c_int, [Display, Window, P(Window), P(C.c_int), P(C.c_int), P(C.c_uint), P(C.c_uint),
                                   P(C.c_uint), P(C.c_uint)]),
        ("XTranslateCoordinates", C.c_int, [Display, Window, Window, C.c_int, C.c_int, P(C.c_int), P(C.c_int), P(Window)]),
        ("XGetImage", P(XImage), [Display, Window, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_ulong, C.c_int]),
        ("XFree", C.c_int, [C.c_void_p]),
        ("XSync", C.c_int, [Display, C.c_int]),
        ("XStringToKeysym", C.c_ulong, [C.c_char_p]),
        ("XKeysymToString", C.c_void_p, [C.c_ulong]),
        ("XKeysymToKeycode", C.c_ubyte, [Display, C.c_ulong]),
        ("XkbKeycodeToKeysym", C.c_ulong, [Display, C.c_ubyte, C.c_int, C.c_int]),
        ("XkbLockGroup", C.c_int, [Display, C.c_uint, C.c_uint]),
        ("XQueryKeymap", C.c_int, [Display, C.c_char * 32]),
        ("XSendEvent", C.c_int, [Display, Window, C.c_int, C.c_long, C.c_void_p]),
    ):
        f = getattr(x, name)
        f.restype, f.argtypes = result, args
    return x


class Screen:
    def __init__(self) -> None:
        self.x = _load()
        self.d = Display(self.x.XOpenDisplay(None))
        if not self.d:
            sys.exit("probe: cannot open the display")
        # A window may close while we ask about it. Xlib's own handler would end this program for that.
        self._on_error = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_void_p)(lambda d, e: 0)
        self.x.XSetErrorHandler(self._on_error)
        self.root = self.x.XDefaultRootWindow(self.d)
        self.w, self.h = self.x.XDisplayWidth(self.d, 0), self.x.XDisplayHeight(self.d, 0)

    def atom(self, name: str) -> int:
        return self.x.XInternAtom(self.d, name.encode(), 0)

    def prop(self, win: int, name: str) -> bytes | list[int]:
        """A window property: bytes for text, numbers for the rest, empty when the window does not have it."""
        kind, fmt, n, more, data = Atom(), C.c_int(), C.c_ulong(), C.c_ulong(), C.c_void_p()
        r = self.x.XGetWindowProperty(self.d, win, self.atom(name), 0, 1 << 16, 0, 0, C.byref(kind), C.byref(fmt),
                                      C.byref(n), C.byref(more), C.byref(data))
        if r != 0 or not data:
            return []
        try:
            if fmt.value == 32:                     # Xlib hands 32-bit values out as C longs
                return list((C.c_ulong * n.value).from_address(data.value))
            return C.string_at(data, n.value)
        finally:
            self.x.XFree(data)

    def text(self, win: int, *names: str) -> str:
        for name in names:
            v = self.prop(win, name)
            if isinstance(v, bytes):
                return v.decode("utf-8", "replace")
        return ""

    def atoms(self, win: int, name: str) -> list[str]:
        out = []
        for a in self.prop(win, name) or []:
            p = self.x.XGetAtomName(self.d, a)
            if p:
                out.append(C.string_at(p).decode())
                self.x.XFree(p)
        return out

    # ---- windows

    def windows(self) -> list[dict]:
        active = (list(self.prop(self.root, "_NET_ACTIVE_WINDOW")) or [0])[0]
        out = []
        for win in self.prop(self.root, "_NET_CLIENT_LIST_STACKING"):
            r, x, y, w, h, b, dep = Window(), C.c_int(), C.c_int(), C.c_uint(), C.c_uint(), C.c_uint(), C.c_uint()
            if not self.x.XGetGeometry(self.d, win, C.byref(r), C.byref(x), C.byref(y), C.byref(w), C.byref(h), C.byref(b),
                                       C.byref(dep)):
                continue
            ax, ay, child = C.c_int(), C.c_int(), Window()
            self.x.XTranslateCoordinates(self.d, win, self.root, 0, 0, C.byref(ax), C.byref(ay), C.byref(child))
            x0, y0, x1, y1 = ax.value, ay.value, ax.value + w.value, ay.value + h.value
            # What a person calls the window: with the title bar, without the shadow that GTK draws around it.
            if len(e := list(self.prop(win, "_GTK_FRAME_EXTENTS"))) == 4:
                x0, x1, y0, y1 = x0 + e[0], x1 - e[1], y0 + e[2], y1 - e[3]
            elif len(e := list(self.prop(win, "_NET_FRAME_EXTENTS"))) == 4:
                x0, x1, y0, y1 = x0 - e[0], x1 + e[1], y0 - e[2], y1 + e[3]
            state = self.atoms(win, "_NET_WM_STATE")
            kinds = self.atoms(win, "_NET_WM_WINDOW_TYPE")
            cls = self.prop(win, "WM_CLASS")
            out.append({
                "id": win, "title": self.text(win, "_NET_WM_NAME", "WM_NAME"),
                "app": cls.decode("utf-8", "replace").strip("\0").split("\0")[-1] if isinstance(cls, bytes) else "",
                "pid": (list(self.prop(win, "_NET_WM_PID")) or [0])[0],
                "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0,
                "kind": kinds[0].removeprefix("_NET_WM_WINDOW_TYPE_").lower() if kinds else "normal",
                "active": win == active, "minimized": "_NET_WM_STATE_HIDDEN" in state,
                "maximized": {"_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ"} <= set(state),
                "fullscreen": "_NET_WM_STATE_FULLSCREEN" in state, "skip": "_NET_WM_STATE_SKIP_TASKBAR" in state,
                "workspace": (list(self.prop(win, "_NET_WM_DESKTOP")) or [0])[0],
            })
        return out

    def ask_wm(self, win: int, kind: str, *data: int) -> None:
        """Ask the window manager for something, the way a dock or a task bar does."""
        e = ClientMessage(33, 0, 1, None, win, self.atom(kind), 32, (C.c_long * 5)(*data))
        self.x.XSendEvent(self.d, self.root, 0, 0x180000, C.byref(e))
        self.x.XSync(self.d, 0)

    def window(self, verb: str, win: int, *box: int) -> None:
        if verb == "front":
            self.ask_wm(win, "_NET_ACTIVE_WINDOW", 2)
        elif verb == "close":
            self.ask_wm(win, "_NET_CLOSE_WINDOW", 0, 2)
        elif verb == "minimize":
            self.ask_wm(win, "WM_CHANGE_STATE", 3)
        elif verb == "workspace" and len(box) == 1:
            self.ask_wm(win, "_NET_WM_DESKTOP", box[0], 2)
        elif verb == "place" and len(box) == 4:
            self.ask_wm(win, "_NET_WM_STATE", 0, self.atom("_NET_WM_STATE_MAXIMIZED_VERT"), self.atom("_NET_WM_STATE_MAXIMIZED_HORZ"), 2)
            time.sleep(0.25)
            # The window manager places the window with its shadow; the caller means the part a person sees.
            x, y, w, h = box
            left, right, top, bottom = list(self.prop(win, "_GTK_FRAME_EXTENTS")) or [0, 0, 0, 0]
            self.ask_wm(win, "_NET_MOVERESIZE_WINDOW", 10 | 0xF00 | 2 << 12, x - left, y - top, w + left + right, h + top + bottom)
        else:
            sys.exit(f"probe: cannot {verb} a window like that")

    # ---- picture

    def image(self):
        from PIL import Image
        im = self.x.XGetImage(self.d, self.root, 0, 0, self.w, self.h, 0xFFFFFFFF, 2)
        if not im:
            sys.exit("probe: the screen cannot be read")
        i = im.contents
        raw = C.string_at(i.data, i.bytes_per_line * i.height)
        pic = Image.frombuffer("RGB", (self.w, self.h), raw, "raw", "BGRX", i.bytes_per_line, 1).copy()
        fixes = C.CDLL("libXfixes.so.3")
        fixes.XFixesGetCursorImage.restype, fixes.XFixesGetCursorImage.argtypes = P(Cursor), [Display]
        if c := fixes.XFixesGetCursorImage(self.d):
            c = c.contents
            n = c.width * c.height
            argb = b"".join((c.pixels[k] & 0xFFFFFFFF).to_bytes(4, "little") for k in range(n))
            arrow = Image.frombuffer("RGBA", (c.width, c.height), argb, "raw", "BGRA", 0, 1)
            pic.paste(arrow.convert("RGB"), (c.x - c.xhot, c.y - c.yhot), arrow.getchannel("A"))
        return pic

    def shot(self, out: str, size: str = "") -> None:
        pic = self.image()
        if size:
            pic.thumbnail(tuple(int(v) for v in size.split("x")), reducing_gap=2)
        if out.lower().endswith((".jpg", ".jpeg")):
            pic.save(out, quality=88)
        else:
            pic.save(out, compress_level=1)

    # ---- the person's hands

    def person(self, steps: list[list]) -> None:
        t = C.CDLL("libXtst.so.6")
        t.XTestFakeMotionEvent.argtypes = [Display, C.c_int, C.c_int, C.c_int, C.c_ulong]
        t.XTestFakeButtonEvent.argtypes = [Display, C.c_uint, C.c_int, C.c_ulong]
        t.XTestFakeKeyEvent.argtypes = [Display, C.c_uint, C.c_int, C.c_ulong]

        def move(x: float, y: float) -> None:
            t.XTestFakeMotionEvent(self.d, -1, round(x), round(y), 0)
            self.x.XSync(self.d, 0)

        def keys(*names: str) -> None:
            """Press these keys one after the other, hold them as long as a finger does, and let go."""
            codes = [self.x.XKeysymToKeycode(self.d, self.x.XStringToKeysym(n.encode())) for n in names]
            if not all(codes):
                sys.exit(f"probe: no key for {'+'.join(names)}")
            for code in codes:
                t.XTestFakeKeyEvent(self.d, code, 1, 0)
            self.x.XSync(self.d, 0)
            time.sleep(0.03)
            for code in reversed(codes):
                t.XTestFakeKeyEvent(self.d, code, 0, 0)
            self.x.XSync(self.d, 0)

        for step in steps:
            what, args = step[0], step[1:]
            if what == "move":
                move(*args)
            elif what == "click":
                move(*args[:2])
                time.sleep(0.03)
                button = args[2] if len(args) > 2 else 1
                t.XTestFakeButtonEvent(self.d, button, 1, 0)
                t.XTestFakeButtonEvent(self.d, button, 0, 0)
                self.x.XSync(self.d, 0)
            elif what == "key":
                *held, last = args[0].split("+")
                keys(*(MODIFIERS[h] for h in held), last)
            elif what == "type":
                self.x.XkbLockGroup(self.d, 0x100, 0)
                for ch in args[0]:                  # Latin letters and signs only, which is what passwords are made of
                    code = self.x.XKeysymToKeycode(self.d, ord(ch))
                    name = C.string_at(self.x.XKeysymToString(ord(ch))).decode()
                    keys(*(["Shift_L"] if self.x.XkbKeycodeToKeysym(self.d, code, 0, 0) != ord(ch) else []), name)
            elif what == "wait":
                self.x.XSync(self.d, 0)
                time.sleep(args[0])
            else:
                sys.exit(f"probe: unknown step {what}")

    def reset(self) -> None:
        t = C.CDLL("libXtst.so.6")
        t.XTestFakeKeyEvent.argtypes = t.XTestFakeButtonEvent.argtypes = [Display, C.c_uint, C.c_int, C.c_ulong]
        t.XTestFakeMotionEvent.argtypes = [Display, C.c_int, C.c_int, C.c_int, C.c_ulong]
        held = (C.c_char * 32)()
        self.x.XQueryKeymap(self.d, held)
        for code in range(8, 256):
            if held.raw[code >> 3] >> (code & 7) & 1:
                t.XTestFakeKeyEvent(self.d, code, 0, 0)
        for button in (1, 2, 3):
            t.XTestFakeButtonEvent(self.d, button, 0, 0)
        self.x.XkbLockGroup(self.d, 0x100, 0)
        self.ask_wm(self.root, "_NET_CURRENT_DESKTOP", 0)
        t.XTestFakeMotionEvent(self.d, -1, self.w // 2, self.h // 2, 0)
        self.x.XSync(self.d, 0)


def clipboard(text: str | None = None) -> str | None:
    """Read the clipboard, or set it when text is given. GNOME keeps what we set after this program ends."""
    import gi
    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk
    board = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
    if text is None:
        return board.wait_for_text()
    board.set_text(text, -1)
    board.store()
    until = time.monotonic() + 0.4
    while time.monotonic() < until:             # answer the shell's clipboard manager, which fetches a copy
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)
    return text


def places(program: str, cells: list[str]) -> dict[str, list[int]]:
    """{name: [x, y, width, height]} in pixels of the screen, for everything of a program that can be seen and has a name, and
    for these cells of a sheet. For programs of GTK 3 and LibreOffice; those of GTK 4 do not know where their windows are."""
    import gi
    gi.require_version("Atspi", "2.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Atspi, Gdk
    k = Gdk.Display.get_default().get_monitor(0).get_scale_factor()
    out: dict[str, list[int]] = {}
    lost = 0                                    # LibreOffice forgets the height of its menu bar in the parts it draws itself

    def place(o, below: int) -> list[int] | None:
        try:
            e = o.get_extents(Atspi.CoordType.SCREEN)
        except Exception:                       # it has no place
            return None
        return [e.x * k, (e.y + below) * k, e.width * k, e.height * k]

    def walk(o, depth: int, below: int) -> None:
        nonlocal lost
        for i in range(min(o.get_child_count(), 300)):
            try:
                c = o.get_child_at_index(i)
                if c is None or not c.get_state_set().contains(Atspi.StateType.SHOWING):
                    continue
                role, name = c.get_role(), c.get_name() or ""
                at = place(c, below)
                if role == Atspi.Role.MENU_BAR and not lost and at:
                    lost = at[3] // k
                if name and at:
                    out.setdefault(name, at)
                if role == Atspi.Role.TABLE and cells:
                    table = c.get_table_iface()
                    for ref in cells:
                        column = 0
                        for letter in ref.rstrip("0123456789"):
                            column = column * 26 + ord(letter) - 64
                        cell = table.get_accessible_at(int(ref.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")) - 1, column - 1)
                        if cell and (at := place(cell, below)):
                            out[ref] = at
                elif depth < 30:
                    walk(c, depth + 1, below or (lost if role == Atspi.Role.ROOT_PANE else 0))
            except Exception:                   # gone while we asked about it
                continue
    top = Atspi.get_desktop(0)
    for i in range(top.get_child_count()):
        app = top.get_child_at_index(i)
        if app and program.lower() in (app.get_name() or "").lower():
            walk(app, 0, 0)
    return out


def main() -> None:
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "windows":
        print(json.dumps(Screen().windows(), ensure_ascii=False))
    elif cmd == "shot":
        Screen().shot(*args)
    elif cmd == "clip":
        print(json.dumps({"text": clipboard()}, ensure_ascii=False))
    elif cmd == "setclip":
        clipboard(sys.stdin.read())
    elif cmd == "window":
        Screen().window(args[0], *map(int, args[1:]))
    elif cmd == "person":
        Screen().person(json.loads(args[0]))
    elif cmd == "reset":
        Screen().reset()
    elif cmd == "places":
        print(json.dumps(places(args[0], args[1:]), ensure_ascii=False))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
