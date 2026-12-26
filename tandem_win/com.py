"""COM with nothing but ctypes, as much of it as a WebView2 needs: call the objects of others, and be called back.

A COM object is a pointer to a pointer to a table of functions. Which function stands at which place never changes once an
interface is published, so a small table of our own (webview2.py) is enough; tests/test_webview2.py compares it with
Microsoft's header. Nothing in this file is Windows only, so tests/ can run all of it against a pretended WebView2.
"""
from __future__ import annotations

import ctypes as C
import sys
import traceback
import uuid
from typing import Any, Callable, NamedTuple

WINDOWS = sys.platform == "win32"
FUNCTION = C.WINFUNCTYPE if WINDOWS else C.CFUNCTYPE        # on 64 bit there is only one way to call

S_OK = 0
E_NOINTERFACE = 0x80004002 - (1 << 32)
IUNKNOWN = uuid.UUID("00000000-0000-0000-c000-000000000046").bytes_le


class RECT(C.Structure):
    _fields_ = [("left", C.c_int32), ("top", C.c_int32), ("right", C.c_int32), ("bottom", C.c_int32)]


class POINT(C.Structure):
    _fields_ = [("x", C.c_int32), ("y", C.c_int32)]


class COLOR(C.Structure):                                   # COREWEBVIEW2_COLOR: alpha comes first
    _fields_ = [("A", C.c_ubyte), ("R", C.c_ubyte), ("G", C.c_ubyte), ("B", C.c_ubyte)]


# One letter for each kind of argument. s is a text: it goes in as UTF-16 and comes out as memory that we have to free.
KINDS: dict[str, Any] = {"b": C.c_int32, "i": C.c_int32, "u": C.c_uint32, "q": C.c_int64, "d": C.c_double, "s": C.c_void_p, "p": C.c_void_p,
                         "R": RECT, "C": COLOR}


class ComError(OSError):
    def __init__(self, hr: int, what: str):
        self.hr = hr & 0xFFFFFFFF
        super().__init__(f"{what} failed with 0x{self.hr:08X}")


class Method(NamedTuple):
    place: int                                              # in the table of functions
    takes: str                                              # one letter for each argument
    gives: str                                              # what is written through the last argument, "" for nothing


class Interface(NamedTuple):
    iid: bytes
    methods: dict[str, Method]


def read_table(text: str) -> dict[str, Interface]:
    """    ICoreWebView2 76eceacb-0462-4d94-ac83-423a6793775e
             5 Navigate s
            34 add_WebMessageReceived p >q
    """
    out: dict[str, Interface] = {}
    for line in text.splitlines():
        words = line.split("#")[0].split()
        if not words:
            continue
        if not words[0].isdigit():
            methods: dict[str, Method] = {}
            out[words[0]] = Interface(uuid.UUID(words[1]).bytes_le, methods)
            continue
        takes = "".join(w for w in words[2:] if not w.startswith(">"))
        methods[words[1]] = Method(int(words[0]), takes, next((w[1:] for w in words[2:] if w.startswith(">")), ""))
    return out


INTERFACES: dict[str, Interface] = {}                       # filled by webview2.py
free: Callable[[int], None] = lambda _p: None               # CoTaskMemFree, set by webview2.py

_QUERY = FUNCTION(C.c_int32, C.c_void_p, C.c_void_p, C.c_void_p)
_COUNT = FUNCTION(C.c_uint32, C.c_void_p)


def wide(text: str) -> C.Array:
    """A text for a function that wants LPCWSTR. Whoever calls has to keep it until the function returns."""
    return C.create_string_buffer(text.encode("utf-16-le", "surrogatepass") + b"\0")    # the buffer adds the second zero byte


def read_wide(p: int | None) -> str:
    if not p:
        return ""
    if C.sizeof(C.c_wchar) == 2:
        return C.wstring_at(p)
    units, n = C.cast(p, C.POINTER(C.c_uint16)), 0          # only in tests: elsewhere a wchar_t has four bytes
    while units[n]:
        n += 1
    return C.string_at(p, 2 * n).decode("utf-16-le", "surrogatepass")


def pointer_of(thing: Any) -> int | None:
    return thing.pointer if isinstance(thing, (Com, Handler)) else thing


class Com:
    """An object of somebody else, seen through one of its interfaces. The names in the table are its methods; what comes back
    through the last argument is returned. An error is raised as ComError.

    `with` or release() gives the object back. What lives as long as we do need not be given back."""

    def __init__(self, pointer: int, interface: str):
        self.pointer, self.interface = pointer, interface
        self._table = C.cast(pointer, C.POINTER(C.POINTER(C.c_void_p)))[0]

    def __getattr__(self, name: str) -> Callable[..., Any]:
        try:
            method = INTERFACES[self.interface].methods[name]
        except KeyError:
            raise AttributeError(f"{self.interface} has no {name} in our table") from None
        self.__dict__[name] = call = self._bind(name, method)
        return call

    def _bind(self, name: str, m: Method) -> Callable[..., Any]:
        out = KINDS[m.gives] if m.gives else None
        function = FUNCTION(C.c_int32, C.c_void_p, *(KINDS[k] for k in m.takes), *([C.c_void_p] if out else []))(self._table[m.place])

        def call(*given: Any) -> Any:
            if len(given) != len(m.takes):
                raise TypeError(f"{name} takes {len(m.takes)} arguments, not {len(given)}")
            args = [wide(v) if k == "s" and v is not None else pointer_of(v) for k, v in zip(m.takes, given)]
            box = [out()] if out else []
            hr = function(self.pointer, *args, *(C.byref(b) for b in box))
            if hr < 0:
                raise ComError(hr, f"{self.interface}.{name}")
            if not box:
                return None
            if m.gives == "s":
                try:
                    return read_wide(box[0].value)
                finally:
                    if box[0].value:
                        free(box[0].value)
            return bool(box[0].value) if m.gives == "b" else box[0].value if hasattr(box[0], "value") else box[0]
        return call

    def as_(self, interface: str) -> Com | None:
        """The same object through another interface, None when it does not have that: the runtime may be older than our table."""
        box, iid = C.c_void_p(), C.create_string_buffer(INTERFACES[interface].iid, 16)
        hr = _QUERY(self._table[0])(self.pointer, C.addressof(iid), C.byref(box))
        return Com(box.value, interface) if hr >= 0 and box.value else None

    def keep(self) -> Com:
        """What a handler is given is only lent to it. Whoever wants to go on using it says so."""
        _COUNT(self._table[1])(self.pointer)
        return self

    def release(self) -> None:
        if self.pointer:
            _COUNT(self._table[2])(self.pointer)
            self.pointer = 0

    def __enter__(self) -> Com:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


class Handler:
    """An object of ours with the one method Invoke, for the other side to call, always on our own thread.

    shape says what Invoke is given: "pp" an event (sender, args), "ip" an answer (error, object). act gets the args of an event, or
    both parts of an answer. It must not raise and must not wait: whatever opens a menu or runs a loop of its own has to be put off
    until after the call (Loop.call).

    These objects are never thrown away. There are a few dozen of them at most, and forgetting one too early would end us."""

    kept: list[Handler] = []

    def __init__(self, iid: str, shape: str, act: Callable[..., None], args: str = ""):
        self.act, own = act, uuid.UUID(iid).bytes_le

        def query(this: int, wanted: int, out: int) -> int:
            known = C.string_at(wanted, 16) in (own, IUNKNOWN)
            C.c_void_p.from_address(out).value = this if known else None
            return S_OK if known else E_NOINTERFACE

        def invoke(_this: int, first: Any, second: Any) -> int:
            try:
                if shape == "pp":
                    act(Com(second, args) if args and second else second)
                else:
                    act(first, second)
            except Exception:                               # nothing of ours may get into the browser's own calls
                traceback.print_exc()
            return S_OK

        self._functions = (_QUERY(query), _COUNT(lambda _this: 2), _COUNT(lambda _this: 1),
                           FUNCTION(C.c_int32, C.c_void_p, *(KINDS[k] for k in shape))(invoke))
        self._table = (C.c_void_p * 4)(*(C.cast(f, C.c_void_p).value for f in self._functions))
        self._object = C.c_void_p(C.addressof(self._table))
        self.pointer = C.addressof(self._object)
        Handler.kept.append(self)
