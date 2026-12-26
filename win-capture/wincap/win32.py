"""The plain functions of Windows that taking pictures needs, with their exact signatures (compared with the headers in tests/test_layouts.py).

ctypes takes every argument for a 32 bit number when it is not told otherwise, and handles have 64 bits. So nothing is called here that
does not stand in this table."""
from __future__ import annotations

import ctypes as C
import sys
from typing import Any

from .com import PROTOTYPE, I32, P, U32, U64


class RECT(C.Structure):
    _fields_ = [("left", I32), ("top", I32), ("right", I32), ("bottom", I32)]


class POINT(C.Structure):
    _fields_ = [("x", I32), ("y", I32)]


class Luid(C.Structure):                # the number of a graphics card
    _fields_ = [("LowPart", U32), ("HighPart", I32)]


WNDPROC = PROTOTYPE(C.c_ssize_t, P, U32, C.c_size_t, C.c_ssize_t)
MONITORENUMPROC = PROTOTYPE(I32, P, P, P, C.c_ssize_t)
WNDENUMPROC = PROTOTYPE(I32, P, C.c_ssize_t)

TABLE: dict[str, dict[str, tuple[Any, ...]]] = {        # library: function: (gives, takes...)
    "user32": {
        "SetProcessDpiAwarenessContext": (I32, P),
        "GetThreadDpiAwarenessContext": (P,),
        "AreDpiAwarenessContextsEqual": (I32, P, P),
        "EnumDisplayMonitors": (I32, P, P, MONITORENUMPROC, C.c_ssize_t),
        "GetMonitorInfoW": (I32, P, P),
        "MonitorFromPoint": (P, POINT, U32),
        "MonitorFromWindow": (P, P, U32),
        "GetSystemMetrics": (I32, I32),
        "GetDC": (P, P),
        "ReleaseDC": (I32, P, P),
        "OpenInputDesktop": (P, U32, I32, U32),
        "CloseDesktop": (I32, P),
        "GetUserObjectInformationW": (I32, P, I32, P, U32, P),
        "EnumWindows": (I32, WNDENUMPROC, C.c_ssize_t),
        "IsWindow": (I32, P),
        "IsWindowVisible": (I32, P),
        "GetWindow": (P, P, U32),
        "GetWindowRect": (I32, P, P),
        "GetWindowThreadProcessId": (U32, P, P),
        "SetWindowDisplayAffinity": (I32, P, U32),
        "GetWindowDisplayAffinity": (I32, P, P),
        "RegisterClassExW": (C.c_uint16, P),
        "CreateWindowExW": (P, U32, C.c_wchar_p, C.c_wchar_p, U32, I32, I32, I32, I32, P, P, P, P),
        "DefWindowProcW": (C.c_ssize_t, P, U32, C.c_size_t, C.c_ssize_t),
        "DestroyWindow": (I32, P),
        "GetMessageW": (I32, P, P, U32, U32),
        "TranslateMessage": (I32, P),
        "DispatchMessageW": (C.c_ssize_t, P),
        "PostMessageW": (I32, P, U32, C.c_size_t, C.c_ssize_t),
        "PostQuitMessage": (None, I32),
        "SendMessageTimeoutW": (C.c_ssize_t, P, U32, C.c_size_t, C.c_ssize_t, U32, U32, P),
        "SetTimer": (C.c_size_t, P, C.c_size_t, U32, P),
        "KillTimer": (I32, P, C.c_size_t),
        "GetDisplayConfigBufferSizes": (I32, U32, P, P),
        "QueryDisplayConfig": (I32, U32, P, P, P, P, P),
        "DisplayConfigGetDeviceInfo": (I32, P),
        "PrintWindow": (I32, P, P, U32),
    },
    "gdi32": {
        "CreateCompatibleDC": (P, P),
        "DeleteDC": (I32, P),
        "CreateDIBSection": (P, P, P, U32, P, P, U32),
        "SelectObject": (P, P, P),
        "DeleteObject": (I32, P),
        "BitBlt": (I32, P, I32, I32, I32, I32, P, I32, I32, U32),
        "GdiFlush": (I32,),
    },
    "shcore": {"GetDpiForMonitor": (I32, P, I32, P, P)},
    "dwmapi": {"DwmFlush": (I32,), "DwmGetWindowAttribute": (I32, P, U32, P, U32)},
    "kernel32": {"GetCurrentProcessId": (U32,), "GetModuleHandleW": (P, C.c_wchar_p), "QueryPerformanceCounter": (I32, P),
                 "QueryPerformanceFrequency": (I32, P)},
    "ole32": {"CoIncrementMTAUsage": (I32, P)},
}


class _Libraries:
    def __getattr__(self, name: str) -> Any:            # only once for each: it is kept afterwards
        library, takes = next((l, t[name]) for l, t in TABLE.items() if name in t)
        function = getattr(self._load(library), name)
        function.restype, function.argtypes = takes[0], list(takes[1:])
        setattr(self, name, function)
        return function

    @staticmethod
    def _load(library: str) -> Any:
        if sys.platform != "win32":
            raise OSError(f"{library} is there only on Windows")
        return C.WinDLL(library + ".dll", use_last_error=True, winmode=0x800)


W: Any = _Libraries()


def last_error() -> int:
    return C.get_last_error() if sys.platform == "win32" else 0


class MonitorInfo(C.Structure):         # MONITORINFOEXW
    _fields_ = [("cbSize", U32), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", U32), ("szDevice", C.c_uint16 * 32)]


class BitmapInfo(C.Structure):          # BITMAPINFO without a palette
    _fields_ = [("biSize", U32), ("biWidth", I32), ("biHeight", I32), ("biPlanes", C.c_uint16), ("biBitCount", C.c_uint16), ("biCompression", U32),
                ("biSizeImage", U32), ("biXPelsPerMeter", I32), ("biYPelsPerMeter", I32), ("biClrUsed", U32), ("biClrImportant", U32), ("bmiColors", U32)]


class Msg(C.Structure):
    _fields_ = [("hwnd", P), ("message", U32), ("wParam", C.c_size_t), ("lParam", C.c_ssize_t), ("time", U32), ("pt", POINT)]


class WindowClass(C.Structure):         # WNDCLASSEXW
    _fields_ = [("cbSize", U32), ("style", U32), ("lpfnWndProc", WNDPROC), ("cbClsExtra", I32), ("cbWndExtra", I32), ("hInstance", P), ("hIcon", P),
                ("hCursor", P), ("hbrBackground", P), ("lpszMenuName", C.c_wchar_p), ("lpszClassName", C.c_wchar_p), ("hIconSm", P)]


class PathSource(C.Structure):
    _fields_ = [("adapterId", Luid), ("id", U32), ("modeInfoIdx", U32), ("statusFlags", U32)]


class PathTarget(C.Structure):
    _fields_ = [("adapterId", Luid), ("id", U32), ("modeInfoIdx", U32), ("outputTechnology", U32), ("rotation", U32), ("scaling", U32),
                ("refreshNumerator", U32), ("refreshDenominator", U32), ("scanLineOrdering", U32), ("targetAvailable", I32), ("statusFlags", U32)]


class Path(C.Structure):                # DISPLAYCONFIG_PATH_INFO
    _fields_ = [("sourceInfo", PathSource), ("targetInfo", PathTarget), ("flags", U32)]


class Mode(C.Structure):                # DISPLAYCONFIG_MODE_INFO, of which nothing is read
    _fields_ = [("infoType", U32), ("id", U32), ("adapterId", Luid), ("rest", U64 * 6)]


class InfoHeader(C.Structure):          # DISPLAYCONFIG_DEVICE_INFO_HEADER
    _fields_ = [("type", U32), ("size", U32), ("adapterId", Luid), ("id", U32)]


class SourceName(C.Structure):          # DISPLAYCONFIG_SOURCE_DEVICE_NAME
    _fields_ = [("header", InfoHeader), ("viewGdiDeviceName", C.c_uint16 * 32)]


class WhiteLevel(C.Structure):          # DISPLAYCONFIG_SDR_WHITE_LEVEL
    _fields_ = [("header", InfoHeader), ("SDRWhiteLevel", U32)]


def text(units: C.Array) -> str:
    return bytes(units).decode("utf-16-le", "replace").split("\0", 1)[0]
