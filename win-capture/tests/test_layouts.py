"""Compares every size, offset, place in a table, signature, id and constant in this package with the headers of Windows, for x64 and ARM64.
Works on any system: the package `ziglang` brings a compiler for Windows together with its headers. Nothing is run, only compiled."""
from __future__ import annotations

import ctypes as C
import re
import subprocess
import sys
from pathlib import Path

import magnifier
import more_win32
import pytest
import stage

from wincap import com, curtain, gdi, gpu, monitors, screen, session, win32
from wincap.com import Com, Method

zig = pytest.importorskip("ziglang")
INCLUDE = Path(zig.__file__).parent / "lib/libc/include/any-windows-any"
HEAD = """
#define CINTERFACE
#define COBJMACROS
#define _WIN32_WINNT 0x0A00
#define NTDDI_VERSION 0x0A00000C
#include <windows.h>
#include <objbase.h>
#include <d3d11_4.h>
#include <dxgi1_6.h>
#include <dwmapi.h>
#include <shellscalingapi.h>
#include <magnification.h>
#include <stddef.h>
// These headers have the types of the magnifier but not its functions: as they stand at learn.microsoft.com/windows/win32/api/magnification
typedef BOOL (CALLBACK *MagImageScalingCallback)(HWND, void*, MAGIMAGEHEADER, void*, MAGIMAGEHEADER, RECT, RECT, HRGN);
extern "C" { BOOL WINAPI MagInitialize(); BOOL WINAPI MagUninitialize(); BOOL WINAPI MagSetWindowSource(HWND, RECT);
BOOL WINAPI MagSetWindowFilterList(HWND, DWORD, int, HWND*); BOOL WINAPI MagSetImageScalingCallback(HWND, MagImageScalingCallback); }
template<class T> constexpr int size_of = sizeof(T);
template<> constexpr int size_of<void> = 0;
template<class T> constexpr int size_of<T&> = sizeof(void*);        // a REFIID
template<class F> struct Sig;
template<class R, class... A> struct Sig<R (*)(A...)> {
    template<int G, int... T> static constexpr bool same() {
        if constexpr (sizeof...(T) != sizeof...(A)) return false;
        else return G == size_of<R> && ((T == size_of<A>) && ... && true);
    }
};
"""
STRUCTS = {     # ours: (the one in the headers, names that are different there)
    gpu.Luid: ("LUID", {}), gpu.RECT: ("RECT", {}), gpu.POINT: ("POINT", {}), gpu.AdapterDesc1: ("DXGI_ADAPTER_DESC1", {}),
    gpu.OutputDesc: ("DXGI_OUTPUT_DESC", {}), gpu.OutputDesc1: ("DXGI_OUTPUT_DESC1", {}),
    gpu.ModeDesc: ("DXGI_MODE_DESC", {"RefreshNumerator": "RefreshRate.Numerator", "RefreshDenominator": "RefreshRate.Denominator"}),
    gpu.DuplicationDesc: ("DXGI_OUTDUPL_DESC", {}),
    gpu.FrameInfo: ("DXGI_OUTDUPL_FRAME_INFO", {"PointerPosition": "PointerPosition.Position", "PointerVisible": "PointerPosition.Visible"}),
    gpu.MoveRect: ("DXGI_OUTDUPL_MOVE_RECT", {}),
    gpu.TextureDesc: ("D3D11_TEXTURE2D_DESC", {"SampleCount": "SampleDesc.Count", "SampleQuality": "SampleDesc.Quality"}),
    gpu.Mapped: ("D3D11_MAPPED_SUBRESOURCE", {}), gpu.Box: ("D3D11_BOX", {}),
    win32.MonitorInfo: ("MONITORINFOEXW", {}), win32.Msg: ("MSG", {}), win32.WindowClass: ("WNDCLASSEXW", {}),
    win32.BitmapInfo: ("BITMAPINFO", {n: "bmiHeader." + n for n, _ in win32.BitmapInfo._fields_ if n != "bmiColors"}),
    win32.PathSource: ("DISPLAYCONFIG_PATH_SOURCE_INFO", {}),
    win32.PathTarget: ("DISPLAYCONFIG_PATH_TARGET_INFO", {"refreshNumerator": "refreshRate.Numerator", "refreshDenominator": "refreshRate.Denominator"}),
    win32.Path: ("DISPLAYCONFIG_PATH_INFO", {}), win32.Mode: ("DISPLAYCONFIG_MODE_INFO", {"rest": "targetMode"}),
    win32.InfoHeader: ("DISPLAYCONFIG_DEVICE_INFO_HEADER", {}), win32.SourceName: ("DISPLAYCONFIG_SOURCE_DEVICE_NAME", {}),
    win32.WhiteLevel: ("DISPLAYCONFIG_SDR_WHITE_LEVEL", {}),
    more_win32.Guid: ("GUID", {}), more_win32.MagImageHeader: ("MAGIMAGEHEADER", {}), more_win32.DevMode: ("DEVMODEW", {"rest": "dmICMMethod"}),
    more_win32.PaintStruct: ("PAINTSTRUCT", {}), more_win32.Blend: ("BLENDFUNCTION", {}),
}
CONSTANTS = {
    **{n: getattr(gpu, n) for n in dir(gpu) if n.startswith("DXGI_ERROR")}, "E_ACCESSDENIED": com.E_ACCESSDENIED, "E_NOINTERFACE": com.E_NOINTERFACE,
    "DXGI_FORMAT_R16G16B16A16_FLOAT": gpu.RGBA16F, "DXGI_FORMAT_B8G8R8A8_UNORM": gpu.BGRA8, "DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020": gpu.HDR10,
    "D3D_DRIVER_TYPE_UNKNOWN": gpu.DRIVER_UNKNOWN, "D3D_DRIVER_TYPE_HARDWARE": gpu.DRIVER_HARDWARE, "D3D_DRIVER_TYPE_WARP": gpu.DRIVER_WARP,
    "D3D11_CREATE_DEVICE_BGRA_SUPPORT": gpu.BGRA_SUPPORT, "D3D11_SDK_VERSION": gpu.SDK_VERSION, "D3D11_USAGE_STAGING": gpu.USAGE_STAGING,
    "D3D11_CPU_ACCESS_READ": gpu.CPU_READ, "D3D11_MAP_READ": gpu.MAP_READ, "DXGI_ADAPTER_FLAG_SOFTWARE": gpu.SOFTWARE_ADAPTER,
    "DXGI_MODE_ROTATION_IDENTITY": 1, "DXGI_MODE_ROTATION_ROTATE90": 2, "DXGI_MODE_ROTATION_ROTATE270": 4,
    "SM_REMOTESESSION": monitors.SM_REMOTESESSION, "UOI_NAME": monitors.UOI_NAME, "DESKTOP_READOBJECTS": monitors.DESKTOP_READOBJECTS,
    "MONITOR_DEFAULTTONEAREST": monitors.NEAREST, "MONITOR_DEFAULTTOPRIMARY": monitors.PRIMARY, "QDC_ONLY_ACTIVE_PATHS": monitors.ONLY_ACTIVE_PATHS,
    "DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME": monitors.GET_SOURCE_NAME, "DISPLAYCONFIG_DEVICE_INFO_GET_SDR_WHITE_LEVEL": monitors.GET_SDR_WHITE_LEVEL,
    "SRCCOPY": gdi.SRCCOPY, "CAPTUREBLT": gdi.CAPTUREBLT,
    "WDA_NONE": curtain.WDA_NONE, "WDA_EXCLUDEFROMCAPTURE": curtain.WDA_EXCLUDEFROMCAPTURE, "WM_TIMER": curtain.WM_TIMER, "WM_APP + 1": curtain.WM_DRAW,
    "(SMTO_BLOCK | SMTO_ABORTIFHUNG)": curtain.ABORT_IF_HUNG_AND_BLOCK, "GW_OWNER": screen.GW_OWNER,
    "DM_DISPLAYORIENTATION": more_win32.DM_ORIENTATION, "DM_PELSWIDTH": more_win32.DM_WIDTH, "DM_PELSHEIGHT": more_win32.DM_HEIGHT,
    "CDS_FULLSCREEN": more_win32.CDS_FULLSCREEN, "ENUM_CURRENT_SETTINGS": more_win32.CURRENT_MODE, "PW_RENDERFULLCONTENT": 2,
    "WS_POPUP": stage.POPUP, "WS_EX_TOPMOST": stage.TOPMOST, "WS_EX_TOOLWINDOW": stage.TOOL, "WS_EX_NOACTIVATE": stage.NOACTIVATE,
    "WS_EX_LAYERED": stage.LAYERED, "WS_EX_NOREDIRECTIONBITMAP": stage.NOREDIRECTION, "WS_EX_TRANSPARENT": stage.TRANSPARENT, "GWL_EXSTYLE": stage.GWL_EXSTYLE,
    "LWA_ALPHA": stage.LWA_ALPHA, "ULW_ALPHA": stage.ULW_ALPHA, "SW_HIDE": stage.SW_HIDE, "SW_SHOWNOACTIVATE": stage.SW_SHOWNOACTIVATE,
    "WM_PAINT": stage.WM_PAINT, "WM_CLOSE": stage.WM_CLOSE, "(WS_CHILD | WS_VISIBLE)": magnifier.CHILD_VISIBLE, "MW_FILTERMODE_EXCLUDE": magnifier.EXCLUDE,
}


def interfaces() -> list[type[Com]]:
    return [c for c in vars(gpu).values() if isinstance(c, type) and issubclass(c, Com) and c is not Com]


def size(t) -> int:
    return 0 if t is None else C.sizeof(t)


def claims() -> list[str]:
    out = []
    for ours, (theirs, names) in STRUCTS.items():
        out.append(f"sizeof({theirs}) == {C.sizeof(ours)}")
        out += [f"offsetof({theirs}, {names.get(n, n)}) == {getattr(ours, n).offset}" for n, *_ in ours._fields_]
    for c in interfaces():
        table = {"IDXGIDevice": "IDXGIDevice", "IDXGIResource": "IDXGIResource"}.get(c.__name__, c.__name__)
        for name, m in ((n, m) for k in c.__mro__ for n, m in vars(k).items() if isinstance(m, Method)):
            out.append(f"offsetof({table}Vtbl, {name}) == {m.place} * sizeof(void*)")
            sizes = ", ".join(str(size(t)) for t in (m.gives, com.P, *m.takes))
            out.append(f"Sig<decltype({table}Vtbl::{name})>::same<{sizes}>()")
    for functions in win32.TABLE.values():
        out += [f"Sig<decltype(&{name})>::same<{', '.join(str(size(t)) for t in types)}>()" for name, types in functions.items()]
    for theirs, ours in (("WNDPROC", win32.WNDPROC), ("MONITORENUMPROC", win32.MONITORENUMPROC), ("WNDENUMPROC", win32.WNDENUMPROC),
                         ("MagImageScalingCallback", more_win32.MAGCALLBACK)):
        out.append(f"Sig<{theirs}>::same<{', '.join(str(size(t)) for t in (ours._restype_, *ours._argtypes_))}>()")
    out.append("Sig<decltype(&D3D11CreateDevice)>::same<4, 8, 4, 8, 4, 8, 4, 4, 8, 8, 8>()")
    out.append("Sig<decltype(&CreateDXGIFactory1)>::same<4, 8, 8>()")
    return out + [f"(UINT32)({name}) == {v & 0xFFFFFFFF}u" for name, v in CONSTANTS.items()]


@pytest.mark.parametrize("processor", ["x86_64", "aarch64"])
def test_all_that_the_headers_say(processor, tmp_path):
    lines = claims()
    assert len(lines) > 300
    source = tmp_path / "check.cpp"
    source.write_text(HEAD + "".join(f'static_assert({c}, "{i}");\n' for i, c in enumerate(lines)))
    done = subprocess.run([sys.executable, "-m", "ziglang", "c++", "-target", f"{processor}-windows-gnu", "-std=c++20", "-ferror-limit=0", "-Wno-everything",
                           "-c", str(source), "-o", str(tmp_path / "check.obj")], capture_output=True, text=True)
    assert done.returncode == 0, "\n".join(x for x in done.stderr.splitlines() if "error" in x or "note" in x)[:6000]


def test_ids_of_interfaces():
    text = "".join((INCLUDE / f).read_text(errors="replace") for f in ("dxgi.h", "dxgi1_2.h", "dxgi1_3.h", "dxgi1_4.h", "dxgi1_5.h", "dxgi1_6.h", "d3d11.h", "d3d11_4.h"))
    ids = {name: i.upper() for i, name in re.findall(r'MIDL_INTERFACE\("([0-9A-Fa-f-]{36})"\)\s*(\w+)\s*:', text)}
    for c in interfaces():
        assert ids[c.__name__] == c.iid, c.__name__


def test_handles_that_are_really_numbers():
    text = (INCLUDE / "winuser.h").read_text(errors="replace") + (INCLUDE / "windef.h").read_text(errors="replace")
    for name, value in (("HWND_MESSAGE", curtain.HWND_MESSAGE), ("DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2", monitors.PER_MONITOR_AWARE_V2)):
        assert int(re.search(rf"#define {name}\s+\(\(\w+\)\s*\(?(-\d+)\)?\)", text)[1]) == value
