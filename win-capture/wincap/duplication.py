"""Pictures through DXGI Desktop Duplication (Windows 8 and later): what the graphics card shows, and where it has changed.

While the screen is still it costs nothing: there is simply no new frame. A process can have it once for each monitor, and four processes
of a session can have it at the same time, so all threads of the driver share one (screen.py) and it is closed when nobody needs it.
"""
from __future__ import annotations

import ctypes as C
import time

from .com import E_ACCESSDENIED, U32, ComError, made
from .gpu import (BGRA8, DXGI_ERROR_ACCESS_LOST, DXGI_ERROR_NOT_CURRENTLY_AVAILABLE, DXGI_ERROR_SESSION_DISCONNECTED, DXGI_ERROR_UNSUPPORTED,
                  DXGI_ERROR_WAIT_TIMEOUT, RECT, RGBA16F, Device, DuplicationDesc, FrameInfo, ID3D11Texture2D, IDXGIOutput, IDXGIOutput1,
                  IDXGIOutput5, IDXGIOutputDuplication, IDXGIResource, MoveRect, Reader, Rect, is_hdr, place_of)
from .mirror import Locked, Lost, Mirror, Refused
from .monitors import Monitor, desktop_is_ours, white_level

FIRST_PICTURE = 0.5             # seconds. Without a graphics card, 0.3 s have been seen
E_INVALIDARG = 0x80070057


class Duplication:
    name = "duplication"
    leaves_out = False          # which windows are in the picture is not ours to say here

    def __init__(self, monitor: Monitor):
        self.monitor = monitor
        self._first = True
        self._device: Device | None = None
        try:
            place = place_of(monitor.handle)
            if place is None:
                raise Refused("no graphics card says that this monitor is its own")
            self.factory = place.factory
            self._device = Device(place)
            self._white = white_level(monitor.device) if is_hdr(place.output) else 1.0
            self._duplication = self._begin(place.output, self._device)
            self._reader = Reader(self._device)
            desc = DuplicationDesc()
            self._duplication.GetDesc(C.byref(desc))
            self._turned = max(0, desc.Rotation - 1)                        # 1: not turned, 2 to 4: by 90, 180, 270 degrees to the right
        except ComError as e:
            self.close()
            raise self._meaning(e) from e
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _begin(output: IDXGIOutput, device: Device) -> IDXGIOutputDuplication:
        # On an HDR desktop the old call cuts off everything brighter than 80 candela, and plain white is about 200 there.
        if five := output.query(IDXGIOutput5):                              # Windows 10 1703
            forms = (U32 * 2)(RGBA16F, BGRA8)                              # what the desktop really is comes as it is; in OBS's order
            try:
                return made(five.DuplicateOutput1, IDXGIOutputDuplication, device.device.pointer, 0, len(forms), forms)
            except ComError as e:
                if e.code not in (E_INVALIDARG, DXGI_ERROR_UNSUPPORTED):
                    raise
        if not (one := output.query(IDXGIOutput1)):
            raise Refused("this monitor cannot be duplicated")
        return made(one.DuplicateOutput, IDXGIOutputDuplication, device.device.pointer)

    @staticmethod
    def _meaning(e: ComError) -> Exception:
        if e.code in (E_ACCESSDENIED, DXGI_ERROR_ACCESS_LOST, DXGI_ERROR_SESSION_DISCONNECTED):
            return Lost(str(e)) if desktop_is_ours() else Locked(str(e))    # it also says "denied" for a moment while the resolution changes
        if e.code in (DXGI_ERROR_UNSUPPORTED, DXGI_ERROR_NOT_CURRENTLY_AVAILABLE, E_INVALIDARG):
            # On the wrong one of two graphics cards; four other programs have it already; or we have it ourselves.
            return Refused(str(e))
        return Lost(str(e))

    def update(self, mirror: Mirror) -> bool:
        """Take over what is new. True when there was anything. Does not wait, but for the very first picture."""
        until = time.perf_counter() + FIRST_PICTURE
        try:
            while True:
                info, out = FrameInfo(), C.c_void_p()
                if self._duplication.AcquireNextFrame(8 if self._first else 0, C.byref(info), C.byref(out)) == DXGI_ERROR_WAIT_TIMEOUT:
                    if not self._first:
                        return False
                    if time.perf_counter() > until:
                        raise Lost("no first picture came")
                    continue
                resource = IDXGIResource(out.value)                         # there is one in any case, and it has to be given back
                try:
                    # Only the mouse has moved. The texture that comes with this may be black before the first real picture.
                    if not info.LastPresentTime and not info.AccumulatedFrames:
                        continue
                    if not (texture := resource.query(ID3D11Texture2D)):
                        raise Lost("a frame without a picture")
                    where = None if self._first else self._changed(info)
                    done = self._reader.read(texture, where, mirror.pixels, self._turned, self._white)
                    self._first = False
                    mirror.changed(done, time.perf_counter())
                    return True
                finally:
                    resource.release()
                    self._duplication.ReleaseFrame()
        except ComError as e:
            raise self._meaning(e) from e
        except ValueError as e:                                             # a frame of another size: the resolution is just changing
            raise Lost(str(e)) from e

    def now(self, mirror: Mirror) -> None:
        """The screen as it is at this moment: nothing newer than the last frame is to be had."""
        self.update(mirror)

    def _changed(self, info: FrameInfo) -> list[Rect] | None:
        """Where, in pixels of the frame. None when Windows does not say, which is to be taken for everywhere."""
        size = info.TotalMetadataBufferSize
        if not size:
            return None
        moves, places, used = (MoveRect * (size // C.sizeof(MoveRect) + 1))(), (RECT * (size // C.sizeof(RECT) + 1))(), U32()
        try:
            self._duplication.GetFrameMoveRects(C.sizeof(moves), moves, C.byref(used))
            moved = moves[:used.value // C.sizeof(MoveRect)]
            self._duplication.GetFrameDirtyRects(C.sizeof(places), places, C.byref(used))
            dirty = places[:used.value // C.sizeof(RECT)]
        except ComError as e:
            if e.code == DXGI_ERROR_ACCESS_LOST:
                raise
            return None
        return [(r.left, r.top, r.right, r.bottom) for r in (*(m.DestinationRect for m in moved), *dirty)] or None

    def close(self) -> None:
        for thing in ("_reader", "_duplication", "_device"):
            if (it := getattr(self, thing, None)) is not None:
                it.release() if thing == "_duplication" else it.close()
                setattr(self, thing, None)
