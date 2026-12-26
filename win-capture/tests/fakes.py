"""A Windows for the tests, as far as taking pictures goes: a desktop with windows on it, a graphics card, a monitor, DXGI Desktop
Duplication, Windows.Graphics.Capture and GDI. It behaves as the real ones have been seen to behave, with their bad habits:

- the first frame of a duplication may be only about the mouse, with a black texture;
- the pool of a capture session keeps the oldest frames and throws the newest away;
- a frame made with an older list of windows may still come after a new list was set;
- rows in the memory of the graphics driver are longer than the picture is wide.
"""
from __future__ import annotations

import ctypes as C
import itertools
import sys
import time
import types
import uuid
from dataclasses import dataclass
from typing import Any

import numpy as np

from wincap import com, gpu, monitors, screen, win32
from wincap.com import I32, P, Com, Method

BLACK = 0xFF000000


def _methods(cls: type) -> dict[str, Method]:
    return {n: m for c in reversed(cls.__mro__) for n, m in vars(c).items() if isinstance(m, Method)}


class FakeCom:
    """A real COM object as far as anyone outside can tell: a pointer to a pointer to a table of functions."""
    kinds: tuple[type[Com], ...] = ()
    alive: list["FakeCom"] = []

    def __init__(self) -> None:
        self.refs, self._keep = 1, []
        methods = {n: m for k in self.kinds for n, m in _methods(k).items()}
        self._table = (P * (max(m.place for m in methods.values()) + 1))()
        for name, m in methods.items():
            f = com.PROTOTYPE(m.gives, P, *m.takes)(self._entry(name, m))
            self._keep.append(f)
            self._table[m.place] = C.cast(f, P).value
        self._object = (P * 1)(C.addressof(self._table))
        self.pointer = C.addressof(self._object)
        FakeCom.alive.append(self)

    def _entry(self, name: str, m: Method) -> Any:
        def call(this: int, *args: Any) -> Any:
            assert self.refs > 0, f"{type(self).__name__}.{name} after its last reference was given back"
            result = getattr(self, name)(*args)
            return None if m.gives is None else C.c_int32(result or 0).value if m.gives is I32 else result
        return call

    def AddRef(self) -> int:
        self.refs += 1
        return self.refs

    def Release(self) -> int:
        self.refs -= 1
        return self.refs

    def QueryInterface(self, iid: int, out: int) -> int:
        wanted = str(uuid.UUID(bytes_le=C.string_at(iid, 16))).upper()
        if wanted in {k.iid for kind in self.kinds for k in kind.__mro__ if issubclass(k, Com)}:
            self.refs += 1
            put(out, P, self.pointer)
            return 0
        put(out, P, None)
        return com.E_NOINTERFACE


def put(address: int, kind: Any, value: Any) -> None:
    kind.from_address(address).value = value


def give(out: int, it: FakeCom) -> int:
    """A new object leaves a function with the reference it was born with."""
    put(out, P, it.pointer)
    return 0


@dataclass
class Window:
    handle: int
    rect: tuple[int, int, int, int]             # left, top, right, bottom
    colour: int
    affinity: int = 0                           # what the pictures go by
    visible: bool = True
    owner: int = 0
    asked: int = 0                              # what Windows was asked for, and says when it is asked. The pictures follow later


class Desktop:
    """What is there to see. Later windows lie above earlier ones."""

    def __init__(self, width: int, height: int, *, turned: int = 0, hdr: float = 0.0, handle: int = 0x10001, left: int = 0, top: int = 0):
        self.width, self.height, self.turned, self.hdr, self.handle, self.left, self.top = width, height, turned, hdr, handle, left, top
        rng = np.random.default_rng(1)
        self.programs = (rng.integers(0, 1 << 24, (height, width), np.uint32) | 0xFF000000).astype(np.uint32)
        self.windows: dict[int, Window] = {}
        self.dirty: list[Any] = []              # everybody who wants to know of changes
        self.locked = False
        self.affinity_blackens = False
        self.presented = 0
        self.before_a_picture: Any = lambda: None

    def compose(self, left_out: Any = (), capture: bool = True, blackens: bool = False) -> np.ndarray:
        out = self.programs.copy()
        for w in self.windows.values():
            if not w.visible or w.handle in left_out:
                continue
            l, t, r, b = w.rect
            if capture and w.affinity:
                if self.affinity_blackens or blackens:
                    out[t:b, l:r] = BLACK
                continue
            out[t:b, l:r] = w.colour
        return out

    def paint(self, rect: tuple[int, int, int, int], colour: int) -> None:
        l, t, r, b = rect
        self.programs[t:b, l:r] = colour
        self.changed([rect])

    def changed(self, rects: list[tuple[int, int, int, int]] | None) -> None:
        self.presented += 1
        for d in self.dirty:
            d.notice(rects or [(0, 0, self.width, self.height)])


def scanout(picture: np.ndarray, turned: int, white: float) -> np.ndarray:
    """An upright picture as the graphics card has it: lying on its side, and as light when HDR is on."""
    lying = np.rot90(picture, turned)
    if not white:
        return np.ascontiguousarray(lying & 0xFFFFFF | np.uint32(np.random.randint(256)) << 24)      # nobody says what is in the top byte
    level = np.stack([(lying >> s & 255) / 255 for s in (16, 8, 0)] + [np.ones(lying.shape)], axis=2)
    light = np.where(level <= 0.04045, level / 12.92, ((level + 0.055) / 1.055) ** 2.4) * white
    light[..., 3] = 1
    return light.astype(np.float16).view(np.uint16)


class FakeTexture(FakeCom):
    kinds = (gpu.ID3D11Texture2D,)

    def __init__(self, pixels: np.ndarray, usage: int = 0):
        super().__init__()
        self.pixels, self.usage = pixels, usage

    def GetDesc(self, out: int) -> None:
        d = gpu.TextureDesc.from_address(out)
        d.Height, d.Width = self.pixels.shape[:2]
        d.MipLevels = d.ArraySize = d.SampleCount = 1
        d.Format, d.Usage, d.BindFlags, d.MiscFlags = gpu.BGRA8 if self.pixels.ndim == 2 else gpu.RGBA16F, self.usage, 0x28, 2


class FakeResource(FakeCom):
    kinds = (gpu.IDXGIResource,)

    def __init__(self, texture: FakeTexture):
        super().__init__()
        self.texture = texture

    def QueryInterface(self, iid: int, out: int) -> int:
        return self.texture.QueryInterface(iid, out)


class FakeContext(FakeCom):
    kinds = (gpu.ID3D11DeviceContext,)
    PADDING = 256

    def __init__(self, textures: dict[int, FakeTexture]):
        super().__init__()
        self.textures, self.copied, self._memory = textures, 0, {}

    def _of(self, pointer: int) -> np.ndarray:
        return next(t for t in FakeCom.alive if isinstance(t, FakeTexture) and t.pointer == pointer).pixels

    def CopyResource(self, to: int, source: int) -> None:
        self._of(to)[:] = self._of(source)
        self.copied += self._of(source).shape[0] * self._of(source).shape[1]

    def CopySubresourceRegion(self, to: int, index: int, x: int, y: int, z: int, source: int, source_index: int, box: int) -> None:
        b = gpu.Box.from_address(box)
        assert (b.front, b.back, x, y, z) == (0, 1, b.left, b.top, 0)
        self._of(to)[y:y + b.bottom - b.top, x:x + b.right - b.left] = self._of(source)[b.top:b.bottom, b.left:b.right]
        self.copied += (b.bottom - b.top) * (b.right - b.left)

    def Map(self, texture: int, index: int, how: int, flags: int, out: int) -> int:
        pixels = self._of(texture)
        rows = pixels.reshape(pixels.shape[0], -1).view(np.uint8)
        padded = np.full((rows.shape[0], rows.shape[1] + self.PADDING), 0xAB, np.uint8)
        padded[:, :rows.shape[1]] = rows
        self._memory[texture] = padded
        m = gpu.Mapped.from_address(out)
        m.pData, m.RowPitch, m.DepthPitch = padded.ctypes.data, padded.shape[1], padded.size
        return 0

    def Unmap(self, texture: int, index: int) -> None:
        self._memory.pop(texture)[:] = 0xCD         # whoever still looks there sees rubbish

    def QueryInterface(self, iid: int, out: int) -> int:
        if str(uuid.UUID(bytes_le=C.string_at(iid, 16))).upper() == gpu.ID3D11Multithread.iid:
            return give(out, FakeGuard())
        return super().QueryInterface(iid, out)


class FakeGuard(FakeCom):
    kinds = (gpu.ID3D11Multithread,)

    def SetMultithreadProtected(self, on: int) -> int:
        assert on == 1
        return 0


class FakeDevice(FakeCom):
    kinds = (gpu.ID3D11Device, )

    def __init__(self) -> None:
        super().__init__()
        self.context = FakeContext({})

    def CreateTexture2D(self, desc: int, data: int | None, out: int) -> int:
        d = gpu.TextureDesc.from_address(desc)
        assert d.Usage == gpu.USAGE_STAGING and d.BindFlags == 0 and d.CPUAccessFlags == gpu.CPU_READ and d.MiscFlags == 0
        shape = (d.Height, d.Width) if d.Format == gpu.BGRA8 else (d.Height, d.Width, 4)
        return give(out, FakeTexture(np.zeros(shape, np.uint32 if d.Format == gpu.BGRA8 else np.uint16), d.Usage))

    def QueryInterface(self, iid: int, out: int) -> int:
        if str(uuid.UUID(bytes_le=C.string_at(iid, 16))).upper() == gpu.IDXGIDevice.iid:
            self.refs += 1
            put(out, P, self.pointer)
            return 0
        return super().QueryInterface(iid, out)

    def GetDeviceRemovedReason(self) -> int:
        return 0


class FakeDuplication(FakeCom):
    kinds = (gpu.IDXGIOutputDuplication,)
    now: list["FakeDuplication"] = []

    def __init__(self, desktop: Desktop, first: str = "mouse"):
        super().__init__()
        self.desktop, self.lost, self.held = desktop, False, None
        self.rects: list[tuple[int, int, int, int]] = []
        self.frames, self.mouse_first, self.everything = 1, first == "mouse", True
        desktop.dirty.append(self)
        FakeDuplication.now.append(self)

    def notice(self, rects: list[tuple[int, int, int, int]]) -> None:
        self.frames += 1
        self.rects += rects

    def GetDesc(self, out: int) -> None:
        d = gpu.DuplicationDesc.from_address(out)
        d.ModeDesc.Width, d.ModeDesc.Height, d.Rotation = self.desktop.width, self.desktop.height, self.desktop.turned + 1

    def AcquireNextFrame(self, wait: int, info: int, out: int) -> int:
        assert self.held is None, "the last frame has not been given back"
        self.desktop.before_a_picture()
        i = gpu.FrameInfo.from_address(info)
        C.memset(info, 0, C.sizeof(i))
        put(out, P, None)
        if self.lost or self.desktop.locked:
            return gpu.DXGI_ERROR_ACCESS_LOST
        d = self.desktop
        if self.mouse_first:
            self.mouse_first, i.LastMouseUpdateTime = False, 5
            picture = np.zeros_like(d.programs)                     # black, as on a real Windows 10
        elif not self.frames:
            return gpu.DXGI_ERROR_WAIT_TIMEOUT
        else:
            i.LastPresentTime, i.AccumulatedFrames = 7, self.frames
            self.shown = [] if self.everything else self.rects
            i.TotalMetadataBufferSize = 16 * len(self.shown)
            self.frames, self.rects, self.everything = 0, [], False
            picture = d.compose()
        self.held = FakeTexture(scanout(picture, d.turned, d.hdr))
        self.held.refs = 0                                          # it belongs to the resource
        return give(out, FakeResource(self.held))

    def GetFrameMoveRects(self, size: int, out: int, used: int) -> int:
        put(used, C.c_uint32, 0)
        return 0

    def GetFrameDirtyRects(self, size: int, out: int, used: int) -> int:
        d = self.desktop
        lying = [(l, t, r, b) if not d.turned else
                 ((t, d.width - r, b, d.width - l), (d.width - r, d.height - b, d.width - l, d.height - t), (d.height - b, l, d.height - t, r))[d.turned - 1]
                 for l, t, r, b in self.shown]
        assert size >= 16 * len(lying)
        for i, q in enumerate(lying):
            gpu.RECT.from_address(out + 16 * i).__init__(*q)
        put(used, C.c_uint32, 16 * len(lying))
        return 0

    def ReleaseFrame(self) -> int:
        assert self.held is not None
        self.held = None
        return 0

    def Release(self) -> int:
        if super().Release() == 0:
            self.desktop.dirty.remove(self)
            FakeDuplication.now.remove(self)
        return self.refs


class FakeOutput(FakeCom):
    kinds = (gpu.IDXGIOutput6,)

    def __init__(self, desktop: Desktop, windows: "FakeWindows"):
        super().__init__()
        self.desktop, self.windows = desktop, windows

    def GetDesc(self, out: int) -> int:
        d = gpu.OutputDesc.from_address(out)
        d.Monitor, d.Rotation, d.AttachedToDesktop = self.desktop.handle, self.desktop.turned + 1, 1
        return 0

    def GetDesc1(self, out: int) -> int:
        gpu.OutputDesc1.from_address(out).ColorSpace = gpu.HDR10 if self.desktop.hdr else 0
        return 0

    def DuplicateOutput1(self, device: int, flags: int, count: int, forms: int, out: int) -> int:
        assert set((C.c_uint32 * count).from_address(forms)) == {gpu.BGRA8, gpu.RGBA16F}
        return self.DuplicateOutput(device, out)

    def DuplicateOutput(self, device: int, out: int) -> int:
        if self.desktop.locked:
            return com.E_ACCESSDENIED
        if self.windows.duplication_code:
            return self.windows.duplication_code
        if any(d.desktop is self.desktop for d in FakeDuplication.now):
            return 0x80070057                                       # this process has it already
        return give(out, FakeDuplication(self.desktop, self.windows.first))


class FakeAdapter(FakeCom):
    kinds = (gpu.IDXGIAdapter1,)

    def __init__(self, windows: "FakeWindows"):
        super().__init__()
        self.windows = windows

    def EnumOutputs(self, i: int, out: int) -> int:
        if i >= len(self.windows.desktops):
            return gpu.DXGI_ERROR_NOT_FOUND
        return give(out, FakeOutput(self.windows.desktops[i], self.windows))


class FakeFactory(FakeCom):
    kinds = (gpu.IDXGIFactory1,)

    def __init__(self, windows: "FakeWindows"):
        super().__init__()
        self.windows, self.as_of = windows, windows.rearranged

    def EnumAdapters1(self, i: int, out: int) -> int:
        return gpu.DXGI_ERROR_NOT_FOUND if i else give(out, FakeAdapter(self.windows))

    def IsCurrent(self) -> int:
        return int(self.as_of == self.windows.rearranged)


# ------------------------------------------------------------------ Windows.Graphics.Capture, as the winrt packages show it


class FakeFrame:
    def __init__(self, picture: np.ndarray, iteration: int, dirty: list, size: tuple[int, int]):
        self.surface, self.configuration_iteration = FakeTexture(picture), iteration
        self.dirty_regions = [types.SimpleNamespace(x=l, y=t, width=r - l, height=b - t) for l, t, r, b in dirty]
        self.content_size, self.closed = types.SimpleNamespace(width=size[0], height=size[1]), False

    def close(self) -> None:
        assert not self.closed
        self.closed = True
        self.surface.Release()


class FakeSession:
    def __init__(self, windows: "FakeWindows", desktop: Desktop, hdr: bool):
        self.windows, self.desktop, self.hdr = windows, desktop, hdr
        self.pool: list[FakeFrame] = []
        self.out, self.iteration, self.started = set(), 0, False
        self.late = 0                               # so many times somebody has to look before the answer to a new list is there
        self.is_border_required = True
        self.lists: list[list[int]] = []
        windows.sessions.append(self)

    def as_(self, kind: Any) -> "FakeSession":
        if not self.windows.has_list:
            raise OSError(-2147467262, "No such interface supported")
        return self

    def start_capture(self) -> None:
        self.started = True
        self.desktop.dirty.append(self)
        self._frame(None)

    def notice(self, rects: list) -> None:
        if not self.windows.under_way:
            self._frame(rects)

    def _frame(self, rects: list | None, size: int = 3) -> None:
        d = self.desktop
        # A session that was not told about HDR gives washed out colours.
        picture = scanout(d.compose(self.out) | (0 if self.hdr or not d.hdr else 0x808080), 0, d.hdr if self.hdr else 0.0)
        frame = FakeFrame(picture, self.iteration, rects or [(0, 0, d.width, d.height)], (d.width, d.height))
        if len(self.pool) >= size:
            frame.close()                       # full: what is new is thrown away
        else:
            self.pool.append(frame)

    def set_window_exclusion_list(self, ids: list) -> int:
        if self.windows.late_frame:             # one that was being made with the old list
            self._frame(None)
        self.out, self.iteration = {i.value for i in ids}, self.iteration + 1
        self.lists.append(sorted(self.out))
        self.late = 3 if self.windows.late_frame else 1
        return self.iteration

    def try_get_next_frame(self) -> FakeFrame | None:
        self.desktop.before_a_picture()
        if self.late:
            self.late -= 1
            if not self.late:
                self._frame([(0, 0, 1, 1)])     # a whole new picture, whatever it says about places; thrown away when the pool is full
        return self.pool.pop(0) if self.pool else None

    def create_capture_session(self, item: Any) -> "FakeSession":
        return self

    def close(self) -> None:
        if self in self.desktop.dirty:
            self.desktop.dirty.remove(self)
        for frame in self.pool:
            frame.close()
        self.pool = []


class FakeWindows:
    def __init__(self, *desktops: Desktop, has_list: bool = True, first: str = "mouse", duplication_code: int = 0):
        self.desktops, self.has_list, self.first, self.duplication_code = list(desktops), has_list, first, duplication_code
        self.sessions: list[FakeSession] = []
        self.late_frame = self.remote = False
        self.under_way = False                          # frames of a session come only when somebody asks for one
        self.rearranged = 0                             # how many times the monitors, or what they can do, have changed
        self.scale = 1.0
        self._numbers, self._dibs, self._selected = itertools.count(1000), {}, {}
        self.later: list[Any] = []                      # what comes true only after two pictures more, or 20 ms
        for d in desktops:
            d.before_a_picture = self._come_true
        self.curtain: Any = None

    def install(self, monkeypatch: Any) -> "FakeWindows":
        FakeCom.alive, FakeDuplication.now = [], []
        monkeypatch.setattr(gpu.API, "factory", lambda: gpu.IDXGIFactory1(FakeFactory(self).pointer), raising=False)

        def device(adapter: Any, driver: int) -> tuple:
            d = FakeDevice()
            self.device = d
            return gpu.ID3D11Device(d.pointer), gpu.ID3D11DeviceContext(d.context.pointer)
        monkeypatch.setattr(gpu.API, "device", device, raising=False)
        for name in ("GetMonitorInfoW", "GetDpiForMonitor", "GetSystemMetrics", "OpenInputDesktop", "CloseDesktop", "GetUserObjectInformationW", "EnumWindows",
                     "GetWindow", "IsWindowVisible", "DwmFlush", "GetDC", "ReleaseDC", "CreateCompatibleDC", "DeleteDC", "CreateDIBSection", "SelectObject",
                     "DeleteObject", "BitBlt", "GdiFlush", "SendMessageTimeoutW", "GetWindowDisplayAffinity", "SetWindowDisplayAffinity", "SetTimer", "KillTimer",
                     "DwmGetWindowAttribute"):
            monkeypatch.setitem(win32.W.__dict__, name, getattr(self, name))
        monkeypatch.setattr(monitors, "white_level", lambda device: self.desktops[0].hdr or 2.5)
        for module in ("wincap.duplication", "wincap.session"):
            monkeypatch.setattr(sys.modules[module], "white_level", lambda device: self.desktops[0].hdr or 2.5)
        self._install_winrt(monkeypatch)
        monkeypatch.setattr(screen, "_screens", {})
        return self

    def _install_winrt(self, monkeypatch: Any) -> None:
        def module(name: str, **what: Any) -> None:
            m = types.ModuleType(name)
            m.__dict__.update(what)
            m.__path__ = []
            monkeypatch.setitem(sys.modules, name, m)

        def pool(device: Any, form: Any, buffers: int, size: Any) -> FakeSession:
            return FakeSession(self, self.desktops[0], form == "half floats")
        for name in ("winrt", "winrt.windows", "winrt.windows.graphics", "winrt.windows.graphics.directx.direct3d11"):
            module(name)
        module("winrt.windows.graphics.capture", Direct3D11CaptureFramePool=types.SimpleNamespace(create_free_threaded=pool),
               GraphicsCaptureDirtyRegionMode=types.SimpleNamespace(REPORT_ONLY=0), GraphicsCaptureSession=types.SimpleNamespace(is_supported=lambda: True),
               IDisplayGraphicsCaptureSession=object)
        d = self.desktops[0]
        module("winrt.windows.graphics.capture.interop", create_for_monitor=lambda handle: types.SimpleNamespace(
            size=types.SimpleNamespace(width=d.width, height=d.height)))
        module("winrt.windows.graphics.directx", DirectXPixelFormat=types.SimpleNamespace(R16_G16_B16_A16_FLOAT="half floats", B8_G8_R8_A8_UINT_NORMALIZED="bytes"))

        def surface(s: FakeTexture) -> int:
            s.AddRef()
            return s.pointer
        module("winrt.windows.graphics.directx.direct3d11.interop", create_direct3d11_device_from_dxgi_device=lambda p: p, get_dxgi_surface_from_object=surface)
        module("winrt.windows.ui", WindowId=lambda v: types.SimpleNamespace(value=v))

    # ---- the plain functions

    def _desktop(self, handle: int) -> Desktop | None:
        return next((d for d in self.desktops if d.handle == handle), None)

    def GetMonitorInfoW(self, handle: int, out: Any) -> int:
        if (d := self._desktop(handle)) is None:
            return 0
        i = out._obj
        i.rcMonitor.left, i.rcMonitor.top, i.rcMonitor.right, i.rcMonitor.bottom = d.left, d.top, d.left + d.width, d.top + d.height
        i.dwFlags = 1
        return 1

    def GetDpiForMonitor(self, handle: int, kind: int, x: Any, y: Any) -> int:
        x._obj.value = y._obj.value = round(96 * self.scale)
        return 0

    def GetSystemMetrics(self, which: int) -> int:
        return int(self.remote)

    def OpenInputDesktop(self, *a: Any) -> int:
        return 0 if self.desktops[0].locked else 5

    def CloseDesktop(self, d: int) -> int:
        return 1

    def GetUserObjectInformationW(self, desktop: int, what: int, out: Any, size: int, needed: Any) -> int:
        for i, c in enumerate("Default"):
            out._obj[i] = ord(c)
        return 1

    def _windows(self) -> dict[int, Window]:
        return {h: w for d in self.desktops for h, w in d.windows.items()}

    def EnumWindows(self, each: Any, data: int) -> int:
        for h in reversed(self._windows()):
            each(h, data)
        return 1

    def GetWindow(self, window: int, what: int) -> int:
        return self._windows()[window].owner

    def IsWindowVisible(self, window: int) -> int:
        w = self._windows().get(window)
        return int(w is not None and w.visible)

    def DwmGetWindowAttribute(self, window: int, what: int, out: Any, size: int) -> int:
        w = self._windows().get(window)
        if w is None or (what, size) not in ((9, 16), (14, 4)):
            return -2147024890
        if what == 9:
            out._obj.__init__(*w.rect)
        return 0

    def GetWindowDisplayAffinity(self, window: int, out: Any) -> int:
        w = self._windows().get(window)
        if w is None:
            return 0
        out._obj.value = w.asked
        return 1

    def SetWindowDisplayAffinity(self, window: int, affinity: int) -> int:
        w, d = self._windows()[window], self.desktops[0]
        assert w.visible, "a hidden window becomes a blank rectangle"

        def comes_true() -> None:
            w.affinity = affinity
            d.changed([w.rect])
        w.asked = affinity
        self.later.append([2, time.perf_counter() + 0.02, comes_true])
        return 1

    def _come_true(self) -> None:
        for it in list(self.later):
            if it[0] <= 0 or time.perf_counter() > it[1]:
                self.later.remove(it)
                it[2]()

    def DwmFlush(self) -> int:
        for it in self.later:
            it[0] -= 1
        self._come_true()
        return 0

    def SetTimer(self, *a: Any) -> int:
        self.timer = True
        return 1

    def KillTimer(self, *a: Any) -> int:
        self.timer = False
        return 1

    def SendMessageTimeoutW(self, window: int, message: int, w: int, l: int, flags: int, ms: int, out: Any) -> int:
        if not self.curtain:
            return 0
        out._obj.value = self.curtain._message(window, message, w, l)
        return 1

    def GetDC(self, window: Any) -> int:
        return 77

    def ReleaseDC(self, window: Any, dc: int) -> int:
        return 1

    def CreateCompatibleDC(self, dc: int) -> int:
        return next(self._numbers)

    def DeleteDC(self, dc: int) -> int:
        return 1

    def CreateDIBSection(self, dc: int, info: Any, usage: int, bits: Any, section: Any, offset: int) -> int:
        i = info._obj
        assert i.biHeight < 0 and i.biBitCount == 32
        handle = next(self._numbers)
        self._dibs[handle] = np.zeros((-i.biHeight, i.biWidth), np.uint32)
        bits._obj.value = self._dibs[handle].ctypes.data
        return handle

    def SelectObject(self, dc: int, thing: int) -> int:
        before, self._selected[dc] = self._selected.get(dc, 1), thing
        return before

    def DeleteObject(self, thing: int) -> int:
        assert thing not in self._selected.values(), "it is still in use"
        self._dibs[thing][:] = 0
        return 1

    def BitBlt(self, to: int, x: int, y: int, w: int, h: int, source: int, sx: int, sy: int, how: int) -> int:
        d = self.desktops[0]
        d.before_a_picture()
        if d.locked or (w, h) != (d.width, d.height):
            return 0
        assert how in (0x40CC0020, 0xCC0020)
        self._dibs[self._selected[to]][:] = d.compose(blackens=how == 0xCC0020) & 0xFFFFFF     # GDI leaves the top byte empty
        return 1

    def GdiFlush(self) -> int:
        return 1
