"""What the window server can do and AppKit does not offer: a window that takes the mouse only in some places.

The call is private. CoreGraphics has exported it at least from macOS 13 to 27 under the same name. It is looked up by name, so on a system without
it `shape` returns False, and window.py does without.
"""
from __future__ import annotations

import ctypes as C
from typing import Iterable

from ..system import log

CORE_GRAPHICS = "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
VOID, INT = C.c_void_p, C.c_int32


class CGRect(C.Structure):
    _fields_ = [("x", C.c_double), ("y", C.c_double), ("w", C.c_double), ("h", C.c_double)]


def _load() -> C.CDLL | None:
    try:
        lib = C.CDLL(CORE_GRAPHICS)
        for name, args in (("CGSMainConnectionID", []), ("CGSNewRegionWithRectList", [C.POINTER(CGRect), INT, C.POINTER(VOID)]),
                           ("CGSReleaseRegion", [VOID]), ("CGSSetWindowEventShape", [INT, INT, VOID])):
            f = getattr(lib, name)
            f.restype, f.argtypes = INT, args
        return lib
    except (OSError, AttributeError) as e:
        log(f"the window server's own calls are not there: {e}")
        return None


_lib = _load()


def shape(window: int, rects: Iterable[tuple[float, float, float, float]]) -> bool:
    """Only these parts of our own window (x, y, w, h in points from its top left corner) see the mouse; everywhere else a click goes to
    the program below. None at all lets everything through. False when this cannot be done here."""
    if _lib is None or window <= 0:
        return False
    items = [CGRect(*r) for r in rects]
    region = VOID()
    if _lib.CGSNewRegionWithRectList((CGRect * max(1, len(items)))(*items), len(items), C.byref(region)) or not region:
        return False
    try:
        return _lib.CGSSetWindowEventShape(_lib.CGSMainConnectionID(), window, region) == 0
    finally:
        _lib.CGSReleaseRegion(region)       # the window server has its own copy
