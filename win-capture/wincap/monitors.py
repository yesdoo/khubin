"""The monitors, and whether the screen is ours to look at. All sizes are real pixels, provided that `prepare` came before anything else."""
from __future__ import annotations

import ctypes as C
from typing import NamedTuple

from .com import P, U32
from .win32 import MONITORENUMPROC, POINT, RECT, InfoHeader, Mode, MonitorInfo, Path, SourceName, W, WhiteLevel, text

SM_REMOTESESSION = 0x1000
PER_MONITOR_AWARE_V2 = -4
NEAREST, PRIMARY = 2, 1
UOI_NAME, DESKTOP_READOBJECTS = 2, 1
ONLY_ACTIVE_PATHS, GET_SOURCE_NAME, GET_SDR_WHITE_LEVEL = 2, 1, 11
USUAL_WHITE = 2.5               # 200 candela, near what Windows sets when HDR is switched on


class Monitor(NamedTuple):
    handle: int
    left: int                   # its place among the monitors; those left of the primary one or above it have negative numbers
    top: int
    width: int
    height: int
    scale: float                # screen px per css px
    primary: bool
    device: str                 # \\.\DISPLAY1


def prepare() -> bool:
    """To be called once, before the first window and the first picture. Without it Windows lies about every size to spare old programs.
    False when it goes on lying: the manifest of our .exe has asked for something else, and what it says cannot be changed any more."""
    W.SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)       # fails when the manifest says it already, which is as good
    # COM ends with the last thread that has used it, and takes the libraries along that take the pictures, while threads of theirs are
    # still running. This keeps it for as long as we live.
    W.CoIncrementMTAUsage(C.byref(P()))
    return bool(W.AreDpiAwarenessContextsEqual(W.GetThreadDpiAwarenessContext(), PER_MONITOR_AWARE_V2))


def describe(handle: int) -> Monitor | None:
    """None when the monitor has been unplugged."""
    info = MonitorInfo(cbSize=C.sizeof(MonitorInfo))
    if not W.GetMonitorInfoW(handle, C.byref(info)):
        return None
    x, y, r = U32(96), U32(96), info.rcMonitor
    W.GetDpiForMonitor(handle, 0, C.byref(x), C.byref(y))
    return Monitor(handle, r.left, r.top, r.right - r.left, r.bottom - r.top, x.value / 96, bool(info.dwFlags & 1), text(info.szDevice))


def monitors() -> list[Monitor]:
    """The primary one first."""
    handles: list[int] = []

    @MONITORENUMPROC
    def each(handle: int, dc: int, rect: int, data: int) -> int:
        handles.append(handle)
        return 1
    W.EnumDisplayMonitors(None, None, each, 0)
    return sorted((m for h in handles if (m := describe(h))), key=lambda m: (not m.primary, m.left, m.top))


def monitor_at(x: int, y: int) -> int:
    return W.MonitorFromPoint(POINT(x, y), NEAREST) or 0


def is_remote() -> bool:
    """Is this a session of Windows' own Remote Desktop? (AnyDesk and the like do not count: they look at the ordinary session.)"""
    return bool(W.GetSystemMetrics(SM_REMOTESESSION))


def desktop_is_ours() -> bool:
    """False while the lock screen, Ctrl+Alt+Del or the question for the administrator is up. These are on a desktop of their own that
    no program of the person may open, and no picture can be had of anything as long as it stays."""
    desktop = W.OpenInputDesktop(0, 0, DESKTOP_READOBJECTS)
    if not desktop:
        return False
    try:
        name, needed = (C.c_uint16 * 64)(), U32()
        return not W.GetUserObjectInformationW(desktop, UOI_NAME, C.byref(name), C.sizeof(name), C.byref(needed)) or text(name).lower() == "default"
    finally:
        W.CloseDesktop(desktop)


def white_level(device: str) -> float:
    """How much brighter than 80 candela plain white is on this monitor while HDR is on: "SDR content brightness" in the settings."""
    paths_n, modes_n = U32(), U32()
    if W.GetDisplayConfigBufferSizes(ONLY_ACTIVE_PATHS, C.byref(paths_n), C.byref(modes_n)):
        return USUAL_WHITE
    paths, modes = (Path * paths_n.value)(), (Mode * modes_n.value)()
    if W.QueryDisplayConfig(ONLY_ACTIVE_PATHS, C.byref(paths_n), paths, C.byref(modes_n), modes, None):
        return USUAL_WHITE
    for path in paths[:paths_n.value]:
        name = SourceName(InfoHeader(GET_SOURCE_NAME, C.sizeof(SourceName), path.sourceInfo.adapterId, path.sourceInfo.id))
        if W.DisplayConfigGetDeviceInfo(C.byref(name)) or text(name.viewGdiDeviceName).lower() != device.lower():
            continue
        white = WhiteLevel(InfoHeader(GET_SDR_WHITE_LEVEL, C.sizeof(WhiteLevel), path.targetInfo.adapterId, path.targetInfo.id))
        if W.DisplayConfigGetDeviceInfo(C.byref(white)) or white.SDRWhiteLevel < 1000:
            return USUAL_WHITE
        return white.SDRWhiteLevel / 1000
    return USUAL_WHITE


def rect_of(window: int) -> RECT | None:
    r = RECT()
    return r if W.GetWindowRect(window, C.byref(r)) else None
