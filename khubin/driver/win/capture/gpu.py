"""The graphics card: which one a monitor hangs on, a Direct3D 11 device on it, and the way of a picture from there into numpy."""
from __future__ import annotations

import ctypes as C
import sys
from concurrent.futures import ThreadPoolExecutor
from typing import Any, NamedTuple

import numpy as np

from ..api import POINT, RECT
from .com import I32, P, U32, Com, ComError, Method, given, guid, made
from .layouts import Luid

Rect = tuple[int, int, int, int]            # left, top, right, bottom, as DXGI gives them

DXGI_ERROR_NOT_FOUND = 0x887A0002
DXGI_ERROR_UNSUPPORTED = 0x887A0004
DXGI_ERROR_DEVICE_REMOVED = 0x887A0005
DXGI_ERROR_DEVICE_HUNG = 0x887A0006
DXGI_ERROR_DEVICE_RESET = 0x887A0007
DXGI_ERROR_NOT_CURRENTLY_AVAILABLE = 0x887A0022
DXGI_ERROR_ACCESS_LOST = 0x887A0026
DXGI_ERROR_WAIT_TIMEOUT = 0x887A0027
DXGI_ERROR_SESSION_DISCONNECTED = 0x887A0028
DEVICE_GONE = {DXGI_ERROR_DEVICE_REMOVED, DXGI_ERROR_DEVICE_HUNG, DXGI_ERROR_DEVICE_RESET}

RGBA16F, BGRA8 = 10, 87                     # DXGI_FORMAT_R16G16B16A16_FLOAT, DXGI_FORMAT_B8G8R8A8_UNORM
HDR10 = 12                                  # DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020: the monitor runs in HDR
DRIVER_UNKNOWN, DRIVER_HARDWARE, DRIVER_WARP = 0, 1, 5
BGRA_SUPPORT, SDK_VERSION = 0x20, 7
USAGE_STAGING, CPU_READ, MAP_READ = 3, 0x20000, 1
SOFTWARE_ADAPTER = 2


class AdapterDesc1(C.Structure):
    _fields_ = [("Description", C.c_uint16 * 128), ("VendorId", U32), ("DeviceId", U32), ("SubSysId", U32), ("Revision", U32),
                ("DedicatedVideoMemory", C.c_size_t), ("DedicatedSystemMemory", C.c_size_t), ("SharedSystemMemory", C.c_size_t),
                ("AdapterLuid", Luid), ("Flags", U32)]


class OutputDesc(C.Structure):
    _fields_ = [("DeviceName", C.c_uint16 * 32), ("DesktopCoordinates", RECT), ("AttachedToDesktop", I32), ("Rotation", U32), ("Monitor", P)]


class OutputDesc1(C.Structure):
    _fields_ = [*OutputDesc._fields_, ("BitsPerColor", U32), ("ColorSpace", U32), ("RedPrimary", C.c_float * 2), ("GreenPrimary", C.c_float * 2),
                ("BluePrimary", C.c_float * 2), ("WhitePoint", C.c_float * 2), ("MinLuminance", C.c_float), ("MaxLuminance", C.c_float),
                ("MaxFullFrameLuminance", C.c_float)]


class ModeDesc(C.Structure):
    _fields_ = [("Width", U32), ("Height", U32), ("RefreshNumerator", U32), ("RefreshDenominator", U32), ("Format", U32), ("ScanlineOrdering", U32),
                ("Scaling", U32)]


class DuplicationDesc(C.Structure):
    _fields_ = [("ModeDesc", ModeDesc), ("Rotation", U32), ("DesktopImageInSystemMemory", I32)]


class FrameInfo(C.Structure):
    _fields_ = [("LastPresentTime", C.c_int64), ("LastMouseUpdateTime", C.c_int64), ("AccumulatedFrames", U32), ("RectsCoalesced", I32),
                ("ProtectedContentMaskedOut", I32), ("PointerPosition", POINT), ("PointerVisible", I32), ("TotalMetadataBufferSize", U32),
                ("PointerShapeBufferSize", U32)]


class MoveRect(C.Structure):
    _fields_ = [("SourcePoint", POINT), ("DestinationRect", RECT)]


class TextureDesc(C.Structure):
    _fields_ = [("Width", U32), ("Height", U32), ("MipLevels", U32), ("ArraySize", U32), ("Format", U32), ("SampleCount", U32), ("SampleQuality", U32),
                ("Usage", U32), ("BindFlags", U32), ("CPUAccessFlags", U32), ("MiscFlags", U32)]


class Mapped(C.Structure):
    _fields_ = [("pData", P), ("RowPitch", U32), ("DepthPitch", U32)]


class Box(C.Structure):
    _fields_ = [("left", U32), ("top", U32), ("front", U32), ("right", U32), ("bottom", U32), ("back", U32)]


# ------------------------------------------------------------------ DXGI


class IDXGIResource(Com):
    iid = "035F3AB4-482E-4E50-B41F-8A7F8BD8960B"


class IDXGIDevice(Com):
    iid = "54EC77FA-1377-44E6-8C32-88FD5F44C84C"


class IDXGIOutputDuplication(Com):
    iid = "191CFAC3-A341-470D-B26E-A864F428319C"
    GetDesc = Method(7, P, gives=None)
    AcquireNextFrame = Method(8, U32, P, P, may=(0, DXGI_ERROR_WAIT_TIMEOUT))
    GetFrameDirtyRects = Method(9, U32, P, P)
    GetFrameMoveRects = Method(10, U32, P, P)
    ReleaseFrame = Method(14)


class IDXGIOutput(Com):
    iid = "AE02EEDB-C735-4690-8D52-5A8DC20213AA"
    GetDesc = Method(7, P)


class IDXGIOutput1(IDXGIOutput):
    iid = "00CDDEA8-939B-4B83-A340-A685226666CC"
    DuplicateOutput = Method(22, P, P)


class IDXGIOutput5(IDXGIOutput1):
    iid = "80A07424-AB52-42EB-833C-0C42FD282D98"
    DuplicateOutput1 = Method(26, P, U32, U32, P, P)


class IDXGIOutput6(IDXGIOutput5):
    iid = "068346E8-AAEC-4B84-ADD7-137F513F77A1"
    GetDesc1 = Method(27, P)


class IDXGIAdapter1(Com):
    iid = "29038F61-3839-4626-91FD-086879011A05"
    # In a session without a screen (a service, ssh) it says "not available" for every number, for ever: any failure ends the list.
    EnumOutputs = Method(7, U32, P, may=(0, DXGI_ERROR_NOT_FOUND, DXGI_ERROR_NOT_CURRENTLY_AVAILABLE))
    GetDesc1 = Method(10, P)


class IDXGIFactory1(Com):
    iid = "770AAE78-F26F-4DBA-A829-253C83D1B387"
    EnumAdapters1 = Method(12, U32, P, may=(0, DXGI_ERROR_NOT_FOUND))
    IsCurrent = Method(13, may=(0, 1))


# ------------------------------------------------------------------ Direct3D 11


class ID3D11Texture2D(Com):
    iid = "6F15AAF2-D208-4E89-9AB4-489535D34F9C"
    GetDesc = Method(10, P, gives=None)


class ID3D11DeviceContext(Com):
    iid = "C0BFA96C-E089-44FB-8EAF-26F8796190DA"
    Map = Method(14, P, U32, U32, U32, P)
    Unmap = Method(15, P, U32, gives=None)
    CopySubresourceRegion = Method(46, P, U32, U32, U32, U32, P, U32, P, gives=None)
    CopyResource = Method(47, P, P, gives=None)


class ID3D11Device(Com):
    iid = "DB6F6DDB-AC77-4E88-8253-819DF9BBF140"
    CreateTexture2D = Method(5, P, P, P)
    GetDeviceRemovedReason = Method(39, may=(0, *DEVICE_GONE))


class ID3D11Multithread(Com):
    iid = "9B7E4E00-342C-4106-A19F-4F2704F689F0"
    SetMultithreadProtected = Method(5, I32, gives=I32, may=(0, 1))


def _function(library: str, name: str, *takes: Any) -> Any:
    # Only from System32 (0x800): never a library of that name which lies beside us.
    f = getattr(C.WinDLL(library, winmode=0x800) if sys.platform == "win32" else C.CDLL(library), name)
    f.argtypes, f.restype = list(takes), I32
    return f


class _Api:
    """The two functions with which it all begins. Looked up when needed, so that this file can be imported anywhere."""

    def factory(self) -> IDXGIFactory1:
        out = P()
        if code := _function("dxgi.dll", "CreateDXGIFactory1", P, P)(guid(IDXGIFactory1.iid), C.byref(out)):
            raise ComError("CreateDXGIFactory1", code)
        return IDXGIFactory1(out.value)

    def device(self, adapter: IDXGIAdapter1 | None, driver: int) -> tuple[ID3D11Device, ID3D11DeviceContext]:
        create, device, context = _function("d3d11.dll", "D3D11CreateDevice", P, U32, P, U32, P, U32, U32, P, P, P), P(), P()
        code = create(adapter.pointer if adapter else None, driver, None, BGRA_SUPPORT, None, 0, SDK_VERSION, C.byref(device), None, C.byref(context))
        if code:
            raise ComError("D3D11CreateDevice", code)
        return ID3D11Device(device.value), ID3D11DeviceContext(context.value)


API = _Api()


class Place(NamedTuple):
    """Where a monitor hangs. As soon as the factory is no longer "current", something about it is different: HDR, for instance."""
    factory: IDXGIFactory1
    adapter: IDXGIAdapter1
    output: IDXGIOutput
    desc: OutputDesc


def outputs() -> list[Place]:
    """All monitors of all graphics cards. From a new factory each time: an old one does not notice a monitor that came later."""
    factory, found, a = API.factory(), [], 0
    while adapter := given(factory.EnumAdapters1, IDXGIAdapter1, a):
        o = 0
        while output := given(adapter.EnumOutputs, IDXGIOutput, o):
            desc = OutputDesc()
            output.GetDesc(C.byref(desc))
            found.append(Place(factory, adapter, output, desc))
            o += 1
        a += 1
    return found


def place_of(monitor: int) -> Place | None:
    return next((p for p in outputs() if (p.desc.Monitor or 0) == monitor), None)


def is_hdr(output: IDXGIOutput) -> bool:
    six = output.query(IDXGIOutput6)        # Windows 10 1703
    if not six:
        return False
    desc = OutputDesc1()
    six.GetDesc1(C.byref(desc))
    return desc.ColorSpace == HDR10


class Device:
    """A Direct3D device on the graphics card of one monitor. Frames made on one card cannot be read by another; Windows would copy each of
    them from card to card, which keeps a laptop with two of them busy all the time."""

    def __init__(self, place: Place | None):
        if place:
            self.device, self.context = API.device(place.adapter, DRIVER_UNKNOWN)       # the only kind allowed together with an adapter
        else:
            try:
                self.device, self.context = API.device(None, DRIVER_HARDWARE)
            except ComError:
                self.device, self.context = API.device(None, DRIVER_WARP)               # no graphics card at all: it is computed
        # Windows.Graphics.Capture uses the device from threads of its own.
        if guard := self.context.query(ID3D11Multithread):
            guard.SetMultithreadProtected(1)

    def close(self) -> None:
        self.context.release()
        self.device.release()


_bands = ThreadPoolExecutor(4, thread_name_prefix="picture")     # numpy lets go of Python's lock while it copies


class Reader:
    """Brings a picture from the graphics card into numpy: only those places that have changed, upright, and in ordinary colours. Not for
    several threads at once."""

    def __init__(self, device: Device):
        self._d = device
        self._staging: ID3D11Texture2D | None = None
        self._form = (0, 0, 0)
        self._tables: tuple[float, list[np.ndarray]] | None = None

    def read(self, texture: ID3D11Texture2D, changed: list[Rect] | None, into: np.ndarray, turned: int = 0, white: float = 1.0) -> list[Rect] | None:
        """changed: places in the texture, None for everything. turned: quarter turns to the right that make it upright. white: how
        bright plain white is on an HDR desktop, which hands out light instead of colours. Returns the places in `into`."""
        desc = TextureDesc()
        texture.GetDesc(C.byref(desc))
        w, h = desc.Width, desc.Height
        if ((h, w) if turned % 2 == 0 else (w, h)) != into.shape:
            raise ValueError(f"a frame of {w}x{h} for a picture of {into.shape[1]}x{into.shape[0]}")
        if desc.Format not in (BGRA8, RGBA16F):
            raise ComError(f"a frame in format {desc.Format}", DXGI_ERROR_UNSUPPORTED)
        if self._staging is None or (w, h, desc.Format) != self._form:
            desc.Usage, desc.BindFlags, desc.CPUAccessFlags, desc.MiscFlags = USAGE_STAGING, 0, CPU_READ, 0
            self._staging, self._form = made(self._d.device.CreateTexture2D, ID3D11Texture2D, C.byref(desc), None), (w, h, desc.Format)
            changed = None                                                              # there is nothing yet that could be patched
        rects = _clean(changed, w, h)
        context, staging = self._d.context, self._staging
        if rects is None:
            context.CopyResource(staging.pointer, texture.pointer)
        for l, t, r, b in rects or ():
            context.CopySubresourceRegion(staging.pointer, 0, l, t, 0, texture.pointer, 0, C.byref(Box(l, t, 0, r, b, 1)))
        mapped = Mapped()
        context.Map(staging.pointer, 0, MAP_READ, 0, C.byref(mapped))
        try:
            source, target = _pixels(mapped, w, h, desc.Format), np.rot90(into, turned)  # turned back, so that places are the same in both
            for l, t, r, b in rects or [(0, 0, w, h)]:
                self._copy(source[t:b, l:r], target[t:b, l:r], desc.Format, white)
        finally:
            context.Unmap(staging.pointer, 0)
        return None if rects is None else [_turned(q, turned, w, h) for q in rects]

    def _copy(self, source: np.ndarray, target: np.ndarray, form: int, white: float) -> None:
        if form == RGBA16F and (self._tables is None or self._tables[0] != white):
            self._tables = white, _tables(white)

        def band(rows: slice) -> None:
            if form == BGRA8:
                np.bitwise_or(source[rows], 0xFF000000, out=target[rows])       # the top byte means nothing, and must not count as a change
            elif self._tables:
                red, green, blue = self._tables[1]
                target[rows] = red[source[rows, :, 0]] | green[source[rows, :, 1]] | blue[source[rows, :, 2]]
        n = source.shape[0]
        # Small pieces fit into the processor's own memory: a 4K picture of an HDR screen takes 15 ms like this, and 210 ms in one go.
        step = 135 if source.shape[1] * n > 200_000 else n
        list(_bands.map(band, [slice(i, i + step) for i in range(0, n, step)])) if step < n else band(slice(0, n))

    def close(self) -> None:
        if self._staging:
            self._staging.release()
        self._staging, self._form = None, (0, 0, 0)


def _pixels(mapped: Mapped, w: int, h: int, form: int) -> np.ndarray:
    """The memory of the graphics driver, seen as an array. The last row may end right after its last pixel: no byte more is claimed."""
    size = 4 if form == BGRA8 else 8
    memory = (C.c_char * (mapped.RowPitch * (h - 1) + w * size)).from_address(mapped.pData)
    if form == BGRA8:
        return np.ndarray((h, w), np.uint32, memory, strides=(mapped.RowPitch, 4))
    return np.ndarray((h, w, 4), np.uint16, memory, strides=(mapped.RowPitch, 8, 2))


def _tables(white: float) -> list[np.ndarray]:
    """For every possible half float what it is as a part of 0xFFRRGGBB. An HDR desktop is linear light in which 1.0 is 80 candela; plain
    white is as much brighter as the person has set "SDR content brightness". What is brighter than that becomes white."""
    with np.errstate(invalid="ignore"):                     # some of them are no numbers, about which ARM64 complains
        light = np.arange(65536, dtype=np.uint16).view(np.float16).astype(np.float32)
    light = np.clip(np.nan_to_num(light, nan=0.0, posinf=1e9, neginf=0.0) / white, 0.0, 1.0)
    colour = np.where(light <= 0.0031308, 12.92 * light, 1.055 * np.power(light, 1 / 2.4) - 0.055)
    level = (colour * 255 + 0.5).astype(np.uint32)
    return [level << 16 | 0xFF000000, level << 8, level]


def _clean(rects: list[Rect] | None, w: int, h: int) -> list[Rect] | None:
    """Without what is empty or lies outside. When nearly everything has changed, one copy of all is quicker than many."""
    if rects is None:
        return None
    inside = [q for l, t, r, b in rects if (q := (max(0, l), max(0, t), min(w, r), min(h, b)))[0] < q[2] and q[1] < q[3]]
    return None if len(inside) > 64 or sum((r - l) * (b - t) for l, t, r, b in inside) > 0.6 * w * h else inside


def _turned(rect: Rect, turned: int, w: int, h: int) -> Rect:
    """Where a place of the frame (w x h) lies in the upright picture."""
    l, t, r, b = rect
    return ((l, t, r, b), (h - b, l, h - t, r), (w - r, h - b, w - l, h - t), (t, w - r, b, w - l))[turned % 4]
