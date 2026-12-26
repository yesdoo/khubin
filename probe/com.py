"""Calls to COM and WinRT objects through ctypes alone: nothing is generated, nothing is written to a disk.

An interface is a class whose methods say where they stand in the table of the object and what they take:

    class IUIAutomation(IUnknown):
        IID = "30cbe57d-d9d0-452a-ab13-7ac5ac4825ee"
        GetRootElement = method(5, gives=lambda: IUIAutomationElement)

`tests/check_tables.py` compares every one of these lines with Microsoft's own metadata. A pointer is released when Python
forgets its object. Every call lets other threads run, and an object of the multithreaded apartment may be used by all of them.
"""
from __future__ import annotations

import ctypes as C
import sys
import uuid
from typing import Any, Callable

FUNC = getattr(C, "WINFUNCTYPE", C.CFUNCTYPE)       # on Linux only the tests come here, with objects made of Python functions
PTR, INT, UINT, WSTR = C.c_void_p, C.c_int32, C.c_uint32, C.c_wchar_p

MULTITHREADED, APARTMENT, NO_DDE = 0, 2, 4          # for CoInitializeEx
INPROC, LOCAL = 1, 4                                # for CoCreateInstance
VT_EMPTY, VT_I4, VT_BSTR, VT_BOOL, VT_UNKNOWN, VT_R8, VT_LPWSTR, VT_UI4 = 0, 3, 8, 11, 13, 5, 31, 19


class ComError(OSError):
    def __init__(self, hresult: int, what: str):
        self.hresult = hresult & 0xFFFFFFFF
        super().__init__(f"{what}: 0x{self.hresult:08X}")


class GUID(C.Structure):
    _fields_ = [("a", C.c_uint32), ("b", C.c_uint16), ("c", C.c_uint16), ("d", C.c_ubyte * 8)]

    def __str__(self) -> str:
        return str(uuid.UUID(bytes_le=bytes(self)))


def guid(text: str) -> GUID:
    return GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class POINT(C.Structure):
    _fields_ = [("x", INT), ("y", INT)]


class RECT(C.Structure):
    _fields_ = [("left", INT), ("top", INT), ("right", INT), ("bottom", INT)]

    @property
    def box(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.right - self.left, self.bottom - self.top


class VARIANT(C.Structure):
    """VARIANT, and PROPVARIANT too: both begin with their type, and their value lies at the same place. 24 bytes on 64 bit."""
    _fields_ = [("vt", C.c_uint16), ("reserved", C.c_uint16 * 3), ("value", C.c_int64), ("more", C.c_int64)]


class PROPERTYKEY(C.Structure):
    _fields_ = [("fmtid", GUID), ("pid", C.c_uint32)]


def key(fmtid: str, pid: int) -> PROPERTYKEY:
    return PROPERTYKEY(guid(fmtid), pid)


def variant(value: int | bool) -> VARIANT:
    return VARIANT(VT_BOOL, value=0xFFFF if value else 0) if isinstance(value, bool) else VARIANT(VT_I4, value=value)


# ------------------------------------------------------------------ the few functions of Windows this needs


class _Windows:
    """Looked up at the first use, so that this file can be read everywhere. The tests put their own in here."""

    def __getattr__(self, name: str) -> Any:
        where, result, takes = _FUNCTIONS[name]
        f = getattr(C.WinDLL(where), name)
        f.restype, f.argtypes = result, takes
        setattr(self, name, f)
        return f


_FUNCTIONS: dict[str, tuple[str, Any, list]] = {
    "CoInitializeEx": ("ole32", INT, [PTR, UINT]),
    "CoUninitialize": ("ole32", None, []),
    "CoCreateInstance": ("ole32", INT, [PTR, PTR, UINT, PTR, PTR]),
    "CoTaskMemFree": ("ole32", None, [PTR]),
    "PropVariantClear": ("ole32", INT, [PTR]),
    "SysStringLen": ("oleaut32", UINT, [PTR]),
    "SysFreeString": ("oleaut32", None, [PTR]),
    "VariantClear": ("oleaut32", INT, [PTR]),
    "RoInitialize": ("combase", INT, [UINT]),
    "RoGetActivationFactory": ("combase", INT, [PTR, PTR, PTR]),
    "RoActivateInstance": ("combase", INT, [PTR, PTR]),
    "WindowsCreateString": ("combase", INT, [WSTR, UINT, PTR]),
    "WindowsDeleteString": ("combase", INT, [PTR]),
}
OS = _Windows()


def check(hresult: int, what: str) -> int:
    if hresult < 0:
        raise ComError(hresult, what)
    return hresult


def begin(model: int = MULTITHREADED) -> None:
    """Every thread that uses COM says so once. It is no error when it has been said before."""
    hr = OS.CoInitializeEx(None, model)
    if hr < 0 and hr & 0xFFFFFFFF != 0x80010106:        # RPC_E_CHANGED_MODE: somebody else has chosen the other model
        raise ComError(hr, "CoInitializeEx")


# ------------------------------------------------------------------ what a call gives back


def take_bstr(p: int | None) -> str:
    if not p:
        return ""
    try:
        return C.string_at(p, 2 * OS.SysStringLen(p)).decode("utf-16-le", "replace")
    finally:
        OS.SysFreeString(p)


def take_task_string(p: int | None) -> str:
    if not p:
        return ""
    try:
        return C.wstring_at(p)
    finally:
        OS.CoTaskMemFree(p)


def take_variant(v: VARIANT, clear: str = "VariantClear") -> Any:
    """Its value, or None for the types nobody here asks for. UI Automation says "not supported" with an object (VT_UNKNOWN)."""
    try:
        if v.vt == VT_I4 or v.vt == VT_UI4:
            return INT(v.value).value if v.vt == VT_I4 else UINT(v.value).value
        if v.vt == VT_BOOL:
            return bool(v.value & 0xFFFF)
        if v.vt == VT_R8:
            return C.c_double.from_buffer_copy(C.c_int64(v.value)).value
        if v.vt == VT_BSTR:
            return C.string_at(v.value, 2 * OS.SysStringLen(v.value)).decode("utf-16-le", "replace") if v.value else ""
        if v.vt == VT_LPWSTR:
            return C.wstring_at(v.value) if v.value else ""
        return None
    finally:
        getattr(OS, clear)(C.byref(v))


class Bstr:
    """Marks a result as a BSTR, which belongs to us."""


class TaskString:
    """Marks a result as a string from CoTaskMemAlloc, which belongs to us."""


# ------------------------------------------------------------------ interfaces


def method(index: int, *takes: Any, gives: Any = None) -> Callable:
    """One method of an interface. `gives`: what its last parameter, a pointer, brings back: a ctypes type, Bstr, TaskString,
    VARIANT, RECT, or (in a function without arguments, because it may be defined further down) an interface."""
    raw = {Bstr: PTR, TaskString: PTR}.get(gives) or (gives if isinstance(gives, type) else PTR if gives else None)
    kind = FUNC(INT, PTR, *takes, *([PTR] if raw else []))
    place, known = index * C.sizeof(PTR), {}            # address of the code -> what to call: most objects share theirs

    def call(self: "IUnknown", *args: Any) -> Any:
        ptr = self.ptr
        address = PTR.from_address(PTR.from_address(ptr).value + place).value
        f = known.get(address)
        if f is None:
            f = known[address] = kind(address)
        # Not into `args` again: that is all that holds an object which was made only for this call, f(g()). It would be given back, and gone,
        # before Windows gets to see it.
        given = [a.ptr if isinstance(a, IUnknown) else a for a in args]
        box = raw() if raw else None
        hr = f(ptr, *given) if raw is None else f(ptr, *given, C.byref(box))
        if hr < 0:
            raise ComError(hr, f"{type(self).__name__}.{call.__name__}")
        if raw is None:
            return hr
        if gives is Bstr:
            return take_bstr(box.value)
        if gives is TaskString:
            return take_task_string(box.value)
        if gives is VARIANT:
            return take_variant(box)
        if gives is RECT:
            return box.box
        if isinstance(gives, type):
            return box.value
        return gives()(box.value) if box.value else None

    call.table = (index, takes, gives)                  # for tests/check_tables.py
    return call


class IUnknown:
    IID = "00000000-0000-0000-c000-000000000046"
    __slots__ = ("ptr", "__weakref__")

    def __init_subclass__(cls) -> None:
        for name, f in vars(cls).items():
            if hasattr(f, "table"):
                f.__name__ = name

    def __init__(self, ptr: int):
        self.ptr = ptr                              # one reference, which is ours now

    def __del__(self, _type: Any = FUNC(UINT, PTR), _at: Any = PTR.from_address, _place: int = 2 * C.sizeof(PTR), _known: dict = {}) -> None:     # noqa: B006
        ptr, self.ptr = getattr(self, "ptr", None), None
        if ptr and not sys.is_finalizing():         # by then the other side may be gone
            address = _at(_at(ptr).value + _place).value
            (_known.get(address) or _known.setdefault(address, _type(address)))(ptr)

    def query(self, interface: type["IUnknown"]) -> Any:
        """The same object seen as another interface. Raises ComError when it has none like that."""
        out = PTR()
        f = FUNC(INT, PTR, PTR, PTR)(PTR.from_address(PTR.from_address(self.ptr).value).value)
        check(f(self.ptr, C.byref(guid(interface.IID)), C.byref(out)), f"{type(self).__name__} as {interface.__name__}")
        return interface(out.value)

    def keep(self) -> None:
        """One more reference, for a pointer that was only lent to us, as those are that a callback gets."""
        FUNC(UINT, PTR)(PTR.from_address(PTR.from_address(self.ptr).value + C.sizeof(PTR)).value)(self.ptr)


def create(clsid: str, interface: type[IUnknown], where: int = INPROC) -> Any:
    out = PTR()
    check(OS.CoCreateInstance(C.byref(guid(clsid)), None, where, C.byref(guid(interface.IID)), C.byref(out)), f"create {interface.__name__}")
    return interface(out.value)


# ------------------------------------------------------------------ an object of ours that somebody else calls


class Callback:
    """A COM object with one method, such as a handler of events. It lives as long as Python keeps it; the counting of
    references is only acted. Windows calls it in threads of its own. `heard` gets what the method gets, without its object."""

    def __init__(self, iid: str, takes: list, heard: Callable[..., Any]):
        wanted = {uuid.UUID(iid), uuid.UUID(IUnknown.IID), uuid.UUID("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90")}     # the last: IAgileObject

        def query(me: int, iid_: int, out: int) -> int:
            fits = uuid.UUID(bytes_le=C.string_at(iid_, 16)) in wanted
            PTR.from_address(out).value = me if fits else None
            return 0 if fits else -2147467262       # E_NOINTERFACE

        def called(me: int, *args: Any) -> int:
            try:
                heard(*args)
            except Exception as e:                  # nothing may come out into the code of somebody else
                print(f"com: a callback failed: {e!r}", file=sys.stderr)
            return 0

        self._functions = (FUNC(INT, PTR, PTR, PTR)(query), FUNC(UINT, PTR)(lambda me: 2), FUNC(UINT, PTR)(lambda me: 1), FUNC(INT, PTR, *takes)(called))
        self._table = (PTR * 4)(*[C.cast(f, PTR) for f in self._functions])
        self._object = PTR(C.addressof(self._table))
        self.ptr = C.addressof(self._object)


# ------------------------------------------------------------------ WinRT


class IInspectable(IUnknown):
    IID = "af86e2e0-b12d-4c6a-9c5a-d7aa65101e90"
    __slots__ = ()


class Hstring:
    """A string of WinRT for the length of a `with` block."""

    def __init__(self, text: str):
        self.text, self.value = text, PTR()

    def __enter__(self) -> int | None:
        check(OS.WindowsCreateString(self.text, len(self.text.encode("utf-16-le")) // 2, C.byref(self.value)), "WindowsCreateString")
        return self.value.value                     # None for an empty text, which is right

    def __exit__(self, *_: Any) -> None:
        OS.WindowsDeleteString(self.value)


def factory(name: str, interface: type[IUnknown]) -> Any:
    out = PTR()
    with Hstring(name) as h:
        check(OS.RoGetActivationFactory(h, C.byref(guid(interface.IID)), C.byref(out)), name)
    return interface(out.value)


def activate(name: str) -> IInspectable:
    out = PTR()
    with Hstring(name) as h:
        check(OS.RoActivateInstance(h, C.byref(out)), name)
    return IInspectable(out.value)
