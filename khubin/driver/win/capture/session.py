"""Pictures through Windows.Graphics.Capture, with a list of windows that are left out of these pictures and of no others.

That list is what makes this the best way by far: our bar and our drawings are not in the AI's picture, and yet everybody else goes on
seeing them: AnyDesk, a shared screen in a meeting, a recording. Windows 11 24H2 and 25H2 have it in their files since KB5079391 (March 2026),
switched on since KB5094126 (9 June 2026), and without any switch since KB5127648 (13 October 2026); 26H2 has had it from its first day. Server 2022
and 2025 do not have it. Whether a computer has it is only told by asking for it.

Needs the packages winrt-Windows.Graphics.Capture and friends (requirements.txt). They are small and exist for x64 and ARM64.
"""
from __future__ import annotations

import time
from datetime import timedelta
from typing import Any, Collection

from .com import E_NOINTERFACE, Com, ComError, code_of
from .gpu import DEVICE_GONE, Device, ID3D11Texture2D, IDXGIDevice, Reader, Rect, is_hdr, place_of
from .mirror import Lost, Mirror, Refused
from .monitors import Display, white_level

EVERY = timedelta(milliseconds=20)      # at least between two frames, which makes it every second one of a monitor with 60 Hz
BUFFERS = 3                     # frames that wait for us: whoever looks 30 times a second finds one or two of them
FIRST_PICTURE = 1.5             # seconds. Without a graphics card, 0.3 s have been seen
ANSWER = 1.0                    # seconds for the first frame made with a new list. 3 to 12 ms with a graphics card, 47 to 106 ms on GitHub's Windows 11
ASK_AGAIN = 0.25


class Session:
    name = "session"
    leaves_out = True

    def __init__(self, monitor: Display):
        self.monitor = monitor
        self._pool: Any = None
        self._session: Any = None
        self._device: Device | None = None
        self._reader: Reader | None = None
        self._out: tuple[int, ...] | None = None        # the windows on the list now
        self._since = 0                                 # frames with a lower number were made with an older list
        self._whole = True                              # nobody can tell where the next frame differs from the last one we have
        try:
            self._open()
        except (AttributeError, ImportError) as e:              # this Windows does not have that member, or the packages are not there
            self.close()
            raise Refused(f"{type(e).__name__}: {e}") from e
        except OSError as e:                                    # no list on this Windows; anything else may work the next time
            self.close()
            raise (Refused if code_of(e) == E_NOINTERFACE else Lost)(f"{type(e).__name__}: {e}") from e
        except BaseException:
            self.close()
            raise

    def _open(self) -> None:
        from winrt.windows.graphics.capture import (Direct3D11CaptureFramePool, GraphicsCaptureDirtyRegionMode, GraphicsCaptureSession,
                                                    IDisplayGraphicsCaptureSession)
        from winrt.windows.graphics.capture.interop import create_for_monitor
        from winrt.windows.graphics.directx import DirectXPixelFormat
        from winrt.windows.graphics.directx.direct3d11.interop import create_direct3d11_device_from_dxgi_device, get_dxgi_surface_from_object
        from winrt.windows.ui import WindowId

        self._window_id, self._surface_of = WindowId, get_dxgi_surface_from_object
        if not GraphicsCaptureSession.is_supported():
            raise Refused("this edition of Windows cannot do it")
        place = place_of(self.monitor.handle)
        self.factory = place.factory if place else None
        self._device = Device(place)
        self._reader = Reader(self._device)
        self._white = white_level(self.monitor.device) if place and is_hdr(place.output) else 0.0       # 0: ordinary colours, no HDR
        item = create_for_monitor(self.monitor.handle)
        self.size = item.size.width, item.size.height
        form = DirectXPixelFormat.R16_G16_B16_A16_FLOAT if self._white else DirectXPixelFormat.B8_G8_R8_A8_UINT_NORMALIZED
        dxgi = self._device.device.query(IDXGIDevice)
        if dxgi is None:
            raise Refused("the graphics device is no DXGI device")
        self._pool = Direct3D11CaptureFramePool.create_free_threaded(create_direct3d11_device_from_dxgi_device(dxgi.pointer), form, BUFFERS, item.size)
        self._session = self._pool.create_capture_session(item)
        self._list = self._session.as_(IDisplayGraphicsCaptureSession)          # E_NOINTERFACE where the list does not exist
        self._session.is_cursor_capture_enabled = False
        # Windows draws a border around what is being captured (yellow, red since November 2026), unless one says so. For a program that does
        # not come from the Store this needs no question to the person; they can forbid it in the settings, under "Screenshot borders". Then
        # this line succeeds all the same, and the border stays.
        self._session.is_border_required = False
        self._session.dirty_region_mode = GraphicsCaptureDirtyRegionMode.REPORT_ONLY
        self._session.min_update_interval = EVERY       # the answer to a new list does not wait for this
        self._session.start_capture()

    def leave_out(self, windows: Collection[int]) -> None:
        """From now on without these windows, of whatever program. Even the same list again makes Windows draw a whole new picture: that
        is how one gets a picture of which one knows that it was taken after this moment. Windows looks up now what these windows show; a
        window that is hidden at this moment, or none at all, is passed over without a word."""
        try:
            self._close(self._fetch())                          # a full pool has no room for the answer
            self._since = self._list.set_window_exclusion_list([self._window_id(w) for w in windows])
        except OSError as e:
            raise Lost(f"the list of windows was refused: {e}") from e
        self._out, self._whole = tuple(windows), True

    def update(self, mirror: Mirror) -> bool:
        """Take over what is new and made with the present list. Does not wait, but for the very first picture."""
        if self._out is None:
            self.leave_out(())
            self.wait(mirror, FIRST_PICTURE)
            return True
        return self._take(mirror)

    def now(self, mirror: Mirror) -> None:
        """The screen as it is at this moment. A frame may be some 20 ms under way, and on a still screen what lies in the pool is old."""
        self.leave_out(self._out or ())
        self.wait(mirror)

    def wait(self, mirror: Mirror, seconds: float = ANSWER) -> None:
        """Until the first picture made with the present list is there."""
        started = asked = time.perf_counter()
        while not self._take(mirror):
            now = time.perf_counter()
            if now - started > seconds:
                raise Lost("no picture came")
            if now - asked > ASK_AGAIN:
                since = self._since
                self.leave_out(self._out or ())
                self._since, asked = since, now                 # what answers the first question is as good, for the list is the same
            time.sleep(0.001)

    def _fetch(self) -> list[Any]:
        """All that is in the pool, the oldest first. It keeps what nobody has fetched and throws away what comes when it is full."""
        frames = []
        while (frame := self._pool.try_get_next_frame()) is not None:
            frames.append(frame)
        return frames

    @staticmethod
    def _close(frames: list[Any]) -> None:
        for frame in frames:
            frame.close()

    def _take(self, mirror: Mirror) -> bool:
        frames: list[Any] = []
        try:
            frames = self._fetch()
            good = [f for f in frames if f.configuration_iteration >= self._since]
            if not good:
                return False
            newest, full = good[-1], len(frames) >= BUFFERS
            if (newest.content_size.width, newest.content_size.height) != self.size:
                raise Lost("the monitor has another size now")
            places = [] if self._whole or full else [_places(f) for f in good]          # those that we skip have changed something too
            changed = [r for p in places for r in p] if places and all(places) else None
            surface = Com(self._surface_of(newest.surface))                             # a reference of its own, to be given back
            texture = surface.query(ID3D11Texture2D)
            if texture is None or self._reader is None:
                raise Lost("a frame without a picture")
            done = self._reader.read(texture, changed, mirror.pixels, 0, self._white or 1.0)
            self._whole = False
            mirror.changed(done, time.perf_counter())
        except ComError as e:
            raise Lost(f"the graphics driver has started anew: {e}" if e.code in DEVICE_GONE else str(e)) from e
        except (OSError, ValueError) as e:
            raise Lost(str(e)) from e
        finally:
            self._close(frames)
        if full:
            self.leave_out(self._out or ())             # what came last may have been thrown away, and on a still screen nothing follows
        return True

    def close(self) -> None:
        self._list = None
        for thing in ("_session", "_pool", "_reader", "_device"):
            if (it := getattr(self, thing, None)) is not None:
                setattr(self, thing, None)
                try:
                    it.close()
                except OSError:
                    pass                                # it has gone by itself


def _places(frame: Any) -> list[Rect]:
    return [(r.x, r.y, r.x + r.width, r.y + r.height) for r in frame.dirty_regions]
