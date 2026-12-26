"""Functions that only the first run needs. They go into the same table, so that tests/test_layouts.py compares them too."""
from __future__ import annotations

import ctypes as C
from typing import Any

from wincap.com import I32, PROTOTYPE, P, U32
from wincap.win32 import POINT, RECT, TABLE


class Guid(C.Structure):
    _fields_ = [("Data1", U32), ("Data2", C.c_uint16), ("Data3", C.c_uint16), ("Data4", C.c_uint8 * 8)]


class MagImageHeader(C.Structure):
    _fields_ = [("width", U32), ("height", U32), ("format", Guid), ("stride", U32), ("offset", U32), ("cbSize", C.c_size_t)]


class DevMode(C.Structure):             # DEVMODEW as monitors use it
    _fields_ = [("dmDeviceName", C.c_uint16 * 32), ("dmSpecVersion", C.c_uint16), ("dmDriverVersion", C.c_uint16), ("dmSize", C.c_uint16),
                ("dmDriverExtra", C.c_uint16), ("dmFields", U32), ("dmPosition", POINT), ("dmDisplayOrientation", U32), ("dmDisplayFixedOutput", U32),
                ("dmColor", C.c_int16), ("dmDuplex", C.c_int16), ("dmYResolution", C.c_int16), ("dmTTOption", C.c_int16), ("dmCollate", C.c_int16),
                ("dmFormName", C.c_uint16 * 32), ("dmLogPixels", C.c_uint16), ("dmBitsPerPel", U32), ("dmPelsWidth", U32), ("dmPelsHeight", U32),
                ("dmDisplayFlags", U32), ("dmDisplayFrequency", U32), ("rest", U32 * 8)]


class PaintStruct(C.Structure):
    _fields_ = [("hdc", P), ("fErase", I32), ("rcPaint", RECT), ("fRestore", I32), ("fIncUpdate", I32), ("rgbReserved", C.c_uint8 * 32)]


class Blend(C.Structure):
    _fields_ = [("BlendOp", C.c_uint8), ("BlendFlags", C.c_uint8), ("SourceConstantAlpha", C.c_uint8), ("AlphaFormat", C.c_uint8)]


MAGCALLBACK = PROTOTYPE(I32, P, P, MagImageHeader, P, MagImageHeader, RECT, RECT, P)

DM_ORIENTATION, DM_WIDTH, DM_HEIGHT = 0x80, 0x80000, 0x100000
CDS_FULLSCREEN = 4                      # for the moment only: nothing is written into the settings
CURRENT_MODE = 0xFFFFFFFF

MORE: dict[str, dict[str, tuple[Any, ...]]] = {
    "user32": {
        "SetLayeredWindowAttributes": (I32, P, U32, C.c_uint8, U32),
        "UpdateLayeredWindow": (I32, P, P, P, P, P, P, U32, P, U32),
        "ShowWindow": (I32, P, I32),
        "SetWindowLongPtrW": (C.c_ssize_t, P, I32, C.c_ssize_t),
        "GetWindowLongPtrW": (C.c_ssize_t, P, I32),
        "InvalidateRect": (I32, P, P, I32),
        "BeginPaint": (P, P, P),
        "EndPaint": (I32, P, P),
        "FillRect": (I32, P, P, P),
        "EnumDisplaySettingsExW": (I32, C.c_wchar_p, U32, P, U32),
        "ChangeDisplaySettingsExW": (I32, C.c_wchar_p, P, P, U32, P),
        "LockWorkStation": (I32,),
    },
    "gdi32": {"CreateSolidBrush": (P, U32)},
    "kernel32": {"ProcessIdToSessionId": (I32, U32, P)},
    "magnification": {
        "MagInitialize": (I32,), "MagUninitialize": (I32,), "MagSetWindowSource": (I32, P, RECT), "MagSetWindowFilterList": (I32, P, U32, I32, P),
        "MagSetImageScalingCallback": (I32, P, MAGCALLBACK),
    },
}
for library, functions in MORE.items():
    TABLE.setdefault(library, {}).update(functions)
