"""What Windows says about monitors and pictures, as it lies in memory."""
from __future__ import annotations

import ctypes as C

from ..api import RECT
from .com import I32, P, U32, U64


class Luid(C.Structure):                # the number of a graphics card
    _fields_ = [("LowPart", U32), ("HighPart", I32)]


class MonitorInfo(C.Structure):         # MONITORINFOEXW
    _fields_ = [("cbSize", U32), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", U32), ("szDevice", C.c_uint16 * 32)]


class BitmapInfo(C.Structure):          # BITMAPINFO without a palette
    _fields_ = [("biSize", U32), ("biWidth", I32), ("biHeight", I32), ("biPlanes", C.c_uint16), ("biBitCount", C.c_uint16), ("biCompression", U32),
                ("biSizeImage", U32), ("biXPelsPerMeter", I32), ("biYPelsPerMeter", I32), ("biClrUsed", U32), ("biClrImportant", U32), ("bmiColors", U32)]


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
