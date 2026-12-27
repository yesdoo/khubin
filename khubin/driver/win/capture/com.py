"""COM with nothing but ctypes: enough of it for DXGI and Direct3D 11. The same on x64 and on ARM64.

An interface is a class that says at which place of its table each method stands. A wrong place or a wrong size does not fail, it calls
something else. So all of them are compared with Microsoft's own declarations by tests/test_layouts.py, for both processors.
"""
from __future__ import annotations

import ctypes as C
import sys
import uuid
from typing import Any, TypeVar

PROTOTYPE = C.WINFUNCTYPE if sys.platform == "win32" else C.CFUNCTYPE       # ctypes lets go of Python's lock during a call through either
P, I32, U32, U64 = C.c_void_p, C.c_int32, C.c_uint32, C.c_uint64            # sizes of their own: `long` has 8 bytes where the tests run

S_OK = 0
E_NOINTERFACE = 0x80004002
E_ACCESSDENIED = 0x80070005

T = TypeVar("T", bound="Com")


class ComError(OSError):
    def __init__(self, what: str, code: int):
        self.code = code & 0xFFFFFFFF
        super().__init__(f"{what}: 0x{self.code:08X}")


class Method:
    """One place in the table of an interface. The call gives back the HRESULT when it is one of `may`, and raises any other."""

    def __init__(self, place: int, *takes: Any, gives: Any = I32, may: tuple[int, ...] = (S_OK,)):
        self.place, self.takes, self.gives, self.may = place, takes, gives, may
        self._prototype = PROTOTYPE(gives, P, *takes)
        self.name = ""

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = f"{owner.__name__}.{name}"

    def __get__(self, com: "Com | None", owner: type | None = None) -> Any:
        if com is None:
            return self

        def call(*args: Any) -> Any:
            if not com.pointer:
                raise ComError(f"{self.name}, which has been released", 0x80004003)
            table = C.cast(com.pointer, C.POINTER(C.POINTER(P)))[0]
            result = self._prototype(table[self.place])(com.pointer, *args)
            if self.gives is not I32:
                return result
            if (code := result & 0xFFFFFFFF) not in self.may:
                raise ComError(self.name, code)
            return code
        return call


class Com:
    """Holds one reference to an interface and gives it back when it is no longer needed."""
    iid = "00000000-0000-0000-C000-000000000046"
    pointer = 0

    QueryInterface = Method(0, P, P, may=(S_OK, E_NOINTERFACE))
    AddRef = Method(1, gives=U32)
    Release = Method(2, gives=U32)

    def __init__(self, pointer: int | None):
        self.pointer = pointer or 0         # the reference that belongs to it is ours from now on

    def query(self, interface: type[T]) -> T | None:
        """The same object seen as another interface, None when it is not one."""
        out = P()
        self.QueryInterface(guid(interface.iid), C.byref(out))
        return interface(out.value) if out.value else None

    def release(self) -> None:
        if self.pointer:
            try:
                self.Release()
            finally:
                self.pointer = 0

    def __del__(self) -> None:
        if self.pointer and C is not None:  # at the very end of Python the modules are gone already, and Windows cleans up
            self.release()

    def __bool__(self) -> bool:
        return bool(self.pointer)


def code_of(e: OSError) -> int:
    """The HRESULT of a failure, no matter whether it was noticed here or in the winrt packages."""
    return (getattr(e, "code", 0) or getattr(e, "winerror", 0) or e.errno or 0) & 0xFFFFFFFF


def guid(text: str) -> C.Array:
    """What a REFIID points to."""
    return C.create_string_buffer(uuid.UUID(text).bytes_le, 16)


def given(call: Any, interface: type[T], *args: Any) -> T | None:
    """For the many methods whose last argument is where the new object goes. None when the call may fail and has."""
    out = P()
    call(*args, C.byref(out))
    return interface(out.value) if out.value else None


def made(call: Any, interface: type[T], *args: Any) -> T:
    """The same for a call that has to give something."""
    if (it := given(call, interface, *args)) is None:
        raise ComError(f"no {interface.__name__} came", E_NOINTERFACE)
    return it
