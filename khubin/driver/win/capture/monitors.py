"""The monitors. All sizes are real pixels, provided that process.begin() came before anything else."""
from __future__ import annotations

import ctypes as C
from typing import NamedTuple

from ..api import MONITORENUMPROC, POINT, UINT, shcore, user32
from .layouts import InfoHeader, Mode, MonitorInfo, Path, SourceName, WhiteLevel, text

SM_REMOTESESSION = 0x1000
NEAREST = 2
ONLY_ACTIVE_PATHS, GET_SOURCE_NAME, GET_SDR_WHITE_LEVEL = 2, 1, 11
USUAL_WHITE = 2.5               # 200 candela, near what Windows sets when HDR is switched on


class Display(NamedTuple):
    handle: int
    left: int                   # its place among the monitors; those left of the main one or above it have negative numbers
    top: int
    width: int
    height: int
    scale: float                # px per css px
    main: bool
    device: str                 # \\.\DISPLAY1


def describe(handle: int) -> Display | None:
    """None when the monitor has been unplugged."""
    info = MonitorInfo(cbSize=C.sizeof(MonitorInfo))
    if not handle or not user32.GetMonitorInfoW(handle, C.byref(info)):
        return None
    x, y, r = UINT(96), UINT(96), info.rcMonitor
    shcore.GetDpiForMonitor(handle, 0, C.byref(x), C.byref(y))
    return Display(handle, r.left, r.top, r.right - r.left, r.bottom - r.top, x.value / 96, bool(info.dwFlags & 1), text(info.szDevice))


def displays() -> list[Display]:
    """The main one first."""
    handles: list[int] = []

    @MONITORENUMPROC
    def each(handle: int, dc: int, rect: int, data: int) -> int:
        handles.append(handle)
        return 1
    user32.EnumDisplayMonitors(None, None, each, 0)
    return sorted((m for h in handles if (m := describe(h))), key=lambda m: (not m.main, m.left, m.top))


def display_at(x: int, y: int) -> int:
    """The nearest one."""
    return user32.MonitorFromPoint(POINT(x, y), NEAREST) or 0


def is_remote() -> bool:
    """Is this a session of Windows' own Remote Desktop? (AnyDesk and the like do not count: they look at the ordinary session.)"""
    return bool(user32.GetSystemMetrics(SM_REMOTESESSION))


def white_level(device: str) -> float:
    """How much brighter than 80 candela plain white is on this monitor while HDR is on: "SDR content brightness" in the settings."""
    paths_n, modes_n = UINT(), UINT()
    if user32.GetDisplayConfigBufferSizes(ONLY_ACTIVE_PATHS, C.byref(paths_n), C.byref(modes_n)):
        return USUAL_WHITE
    paths, modes = (Path * paths_n.value)(), (Mode * modes_n.value)()
    if user32.QueryDisplayConfig(ONLY_ACTIVE_PATHS, C.byref(paths_n), paths, C.byref(modes_n), modes, None):
        return USUAL_WHITE
    for path in paths[:paths_n.value]:
        name = SourceName(InfoHeader(GET_SOURCE_NAME, C.sizeof(SourceName), path.sourceInfo.adapterId, path.sourceInfo.id))
        if user32.DisplayConfigGetDeviceInfo(C.byref(name)) or text(name.viewGdiDeviceName).lower() != device.lower():
            continue
        white = WhiteLevel(InfoHeader(GET_SDR_WHITE_LEVEL, C.sizeof(WhiteLevel), path.targetInfo.adapterId, path.targetInfo.id))
        if user32.DisplayConfigGetDeviceInfo(C.byref(white)) or white.SDRWhiteLevel < 1000:
            return USUAL_WHITE
        return white.SDRWhiteLevel / 1000
    return USUAL_WHITE
