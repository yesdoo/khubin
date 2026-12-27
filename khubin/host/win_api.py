"""Functions of Windows through ctypes, for host/win*.py and ui/win: declared in a few letters, looked up when somebody calls them.

Without a declaration ctypes cuts handles and pointers to 32 bits, which works on the computer of the developer and fails elsewhere. This module
can be imported on every system; there is nothing to call on another one.
"""
from __future__ import annotations

import ctypes as C
from typing import Any

# On 64 bit there is only one way to call, so that a callback of ours can be tried on every system.
FUNCTION = getattr(C, "WINFUNCTYPE", C.CFUNCTYPE)


class POINT(C.Structure):
    _fields_ = [("x", C.c_int32), ("y", C.c_int32)]


WNDPROC = FUNCTION(C.c_ssize_t, C.c_void_p, C.c_uint32, C.c_size_t, C.c_ssize_t)


class WNDCLASSEXW(C.Structure):
    _fields_ = [("cbSize", C.c_uint32), ("style", C.c_uint32), ("lpfnWndProc", WNDPROC), ("cbClsExtra", C.c_int32), ("cbWndExtra", C.c_int32),
                ("hInstance", C.c_void_p), ("hIcon", C.c_void_p), ("hCursor", C.c_void_p), ("hbrBackground", C.c_void_p),
                ("lpszMenuName", C.c_wchar_p), ("lpszClassName", C.c_wchar_p), ("hIconSm", C.c_void_p)]


class MSG(C.Structure):
    _fields_ = [("hwnd", C.c_void_p), ("message", C.c_uint32), ("wParam", C.c_size_t), ("lParam", C.c_ssize_t), ("time", C.c_uint32), ("pt", POINT)]


# h a handle, p a pointer, s a text (UTF-16), u and i 32 bits without and with a sign, b yes or no, y a byte, n 16 bits, w and l as wide as a
# pointer (WPARAM, LPARAM), P a POINT by value, - nothing
LETTERS: dict[str, Any] = {"h": C.c_void_p, "p": C.c_void_p, "s": C.c_wchar_p, "u": C.c_uint32, "i": C.c_int32, "b": C.c_int32, "y": C.c_ubyte,
                           "n": C.c_int16, "w": C.c_size_t, "l": C.c_ssize_t, "P": POINT, "-": None}


class Api:
    """signatures: lines like "user32 GetWindowRect b hp": the DLL, the function, what it gives and what it takes."""

    def __init__(self, signatures: str):
        self._lines = {line.split()[1]: line.split() for line in signatures.strip().splitlines()}
        self._dlls: dict[str, Any] = {}

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_") or name not in self._lines:
            raise AttributeError(f"{name} is not in our table")
        dll, _, gives, *takes = self._lines[name]
        if dll not in self._dlls:
            self._dlls[dll] = C.WinDLL(dll, use_last_error=True)
        f = getattr(self._dlls[dll], name)
        f.restype, f.argtypes = LETTERS[gives], [LETTERS[k] for k in "".join(takes)]
        setattr(self, name, f)
        return f


def error(what: str = "") -> OSError:
    """What went wrong in the last call, as Python says it."""
    e = C.WinError(C.get_last_error())
    if what:
        e.strerror = f"{what}: {e.strerror}"
    return e
