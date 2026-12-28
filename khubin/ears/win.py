"""The microphones of a Windows PC, through WASAPI, which is what every other way of recording on Windows ends up at.

Only ctypes: no DLL of somebody else, which Windows would have to trust. Windows itself turns whatever a microphone gives into
16 kHz mono. The objects of the system belong to the thread that made them: `microphones` gives back all of its own before it
returns, and every recording has a thread of its own, which sleeps until Windows says that there is sound.
"""
from __future__ import annotations

import ctypes
import struct
import threading
import time
import uuid
from contextlib import contextmanager
from ctypes import POINTER, byref, c_int, c_int64, c_long, c_ubyte, c_uint32, c_uint64, c_void_p, c_wchar_p
from typing import Callable, Iterator

from .mic import RATE, Mic, NoMic, in_time

STALLED = 4.0               # seconds without any data: the device is gone although nobody said so
FIRST = 10.0                # and before the first: a Bluetooth headset has to change over from music to speech
BUFFER = 200 * 10_000       # 200 ms in units of 100 ns: so long may this process be kept from running. It adds no delay

# Numbers of the errors that mean something to a person (audioclient.h, winerror.h)
_DENIED = 0x80070005                                        # the privacy settings of Windows keep the microphone from us
_WHY = {0x88890004: "the microphone was unplugged, or Windows has set it up anew", 0x88890026: "the microphone was unplugged",
        0x8889000A: "another program uses the microphone for itself alone", 0x8889000F: "the microphone cannot be opened",
        0x88890010: "the Windows audio service does not run", 0x80070490: "the microphone is not there"}
_NOT_FOUND = 0x80070490

_ALL, _RECORDING, _VOICE_COMMANDS, _PLUGGED_IN = 23, 1, 0, 1    # CLSCTX_ALL, eCapture, eConsole, DEVICE_STATE_ACTIVE
_SHARED = 0
_EVENT, _CONVERT, _WELL = 0x00040000, 0x80000000, 0x08000000    # AUDCLNT_STREAMFLAGS_: EVENTCALLBACK, AUTOCONVERTPCM, SRC_DEFAULT_QUALITY
_SILENT = 2                                                     # AUDCLNT_BUFFERFLAGS_SILENT
_TEXT = 31                                                      # VT_LPWSTR
_FORMAT = struct.pack("<HHIIHHH", 1, 1, RATE, RATE * 2, 2, 16, 0)   # WAVEFORMATEX: PCM, one channel, 16 bits


class _Failed(NoMic):
    def __init__(self, what: str, code: int):
        self.code = code & 0xFFFFFFFF
        super().__init__(_WHY.get(self.code) or f"{what}: {ctypes.FormatError(code).strip()} (0x{self.code:08X})")


def _id(text: str) -> ctypes.Array:
    return (c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


_ENUMERATOR = _id("BCDE0395-E52F-467C-8E3D-C4579291692E")       # MMDeviceEnumerator
_I_ENUMERATOR = _id("A95664D2-9614-4F35-A746-DE8DB63617E6")     # IMMDeviceEnumerator
_I_CLIENT = _id("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")         # IAudioClient
_I_CAPTURE = _id("C8ADBD64-E71E-48A0-A4DE-185C395CD317")        # IAudioCaptureClient
_FRIENDLY_NAME = (c_ubyte * 20).from_buffer_copy(uuid.UUID("a45c254e-df1c-4efd-8020-67d146a850e0").bytes_le + struct.pack("<I", 14))


def _function(place: int, name: str, *takes: type) -> Callable[..., int]:
    """A function of the system's objects: where it stands in their table (mmdeviceapi.h, audioclient.h, propsys.h)."""
    call = ctypes.WINFUNCTYPE(c_long, *takes)(place, name)

    def run(this: c_void_p, *args: object) -> int:
        if (code := call(this, *args)) < 0:
            raise NoMic("Windows keeps the microphone from desktop programs", denied=True) if code & 0xFFFFFFFF == _DENIED else _Failed(name, code)
        return code

    return run


_OUT = POINTER(c_void_p)
_release = ctypes.WINFUNCTYPE(c_long)(2, "Release")
_all_devices = _function(3, "EnumAudioEndpoints", c_int, c_uint32, _OUT)                        # IMMDeviceEnumerator
_default_device = _function(4, "GetDefaultAudioEndpoint", c_int, c_int, _OUT)
_device = _function(5, "GetDevice", c_wchar_p, _OUT)
_count = _function(3, "GetCount", POINTER(c_uint32))                                            # IMMDeviceCollection
_item = _function(4, "Item", c_uint32, _OUT)
_activate = _function(3, "Activate", c_void_p, c_uint32, c_void_p, _OUT)                        # IMMDevice
_properties = _function(4, "OpenPropertyStore", c_uint32, _OUT)
_device_id = _function(5, "GetId", _OUT)
_value = _function(5, "GetValue", c_void_p, c_void_p)                                           # IPropertyStore
_initialize = _function(3, "Initialize", c_int, c_uint32, c_int64, c_int64, c_void_p, c_void_p)     # IAudioClient
_start = _function(10, "Start")
_stop = _function(11, "Stop")
_set_event = _function(13, "SetEventHandle", c_void_p)
_service = _function(14, "GetService", c_void_p, _OUT)
_get_buffer = _function(3, "GetBuffer", _OUT, POINTER(c_uint32), POINTER(c_uint32), POINTER(c_uint64), POINTER(c_uint64))  # IAudioCaptureClient
_release_buffer = _function(4, "ReleaseBuffer", c_uint32)
_next_packet = _function(5, "GetNextPacketSize", POINTER(c_uint32))

_ole = ctypes.WinDLL("ole32")
_ole.CoInitializeEx.argtypes = (c_void_p, c_uint32)
_ole.CoCreateInstance.argtypes = (c_void_p, c_void_p, c_uint32, c_void_p, _OUT)
_ole.CoTaskMemFree.argtypes, _ole.CoTaskMemFree.restype = (c_void_p,), None
_ole.PropVariantClear.argtypes = (c_void_p,)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel.CreateEventW.argtypes, _kernel.CreateEventW.restype = (c_void_p, c_int, c_int, c_wchar_p), c_void_p
_kernel.SetEvent.argtypes = _kernel.CloseHandle.argtypes = (c_void_p,)
_kernel.WaitForSingleObject.argtypes = (c_void_p, c_uint32)


@contextmanager
def _system() -> Iterator[c_void_p]:
    """Windows' list of sound devices, for the thread that asks. That thread may use the system's objects until this ends."""
    entered = _ole.CoInitializeEx(None, 0)                      # below 0: the thread is set up already, in another way; that will do
    try:
        with _object() as devices:
            if (code := _ole.CoCreateInstance(_ENUMERATOR, None, _ALL, _I_ENUMERATOR, byref(devices))) < 0:
                raise _Failed("MMDeviceEnumerator", code)
            yield devices
    finally:
        if entered >= 0:
            _ole.CoUninitialize()


@contextmanager
def _object() -> Iterator[c_void_p]:
    """Room for one object of the system, which is given back in the end."""
    thing = c_void_p()
    try:
        yield thing
    finally:
        if thing:
            _release(thing)


def _describe(device: c_void_p) -> Mic:
    place = c_void_p()
    _device_id(device, byref(place))
    try:
        id_ = ctypes.wstring_at(place)
    finally:
        _ole.CoTaskMemFree(place)
    with _object() as store:
        _properties(device, 0, byref(store))
        value = (c_ubyte * 24)()                                # PROPVARIANT: what it is, and from the 8th byte on where the text is
        _value(store, _FRIENDLY_NAME, value)
        try:
            kind, where = struct.unpack_from("<H6xQ", value)
            name = ctypes.wstring_at(where) if kind == _TEXT and where else ""
        finally:
            _ole.PropVariantClear(value)
    return Mic(id_, name.strip() or id_)


def microphones() -> tuple[list[Mic], str]:
    """Every microphone that is plugged in and switched on, and the id of the one Windows uses for voice commands ("": there is none).

    Works without the person's permission to listen. The ids stay the same after a restart and when a microphone is plugged in
    again. What the computer plays is not among them, but some drivers offer it as a "microphone" with a name like Stereo Mix."""
    return in_time(_list)


def _list() -> tuple[list[Mic], str]:
    with _system() as devices:
        found = []
        with _object() as all_:
            _all_devices(devices, _RECORDING, _PLUGGED_IN, byref(all_))
            n = c_uint32()
            _count(all_, byref(n))
            for i in range(n.value):
                with _object() as device:
                    try:
                        _item(all_, i, byref(device))
                        found.append(_describe(device))
                    except _Failed:
                        continue                                # it was pulled out this very moment
        default = ""
        with _object() as device:
            try:
                _default_device(devices, _RECORDING, _VOICE_COMMANDS, byref(device))
                default = _describe(device).id
            except _Failed as e:
                if e.code != _NOT_FOUND:
                    raise
    return found, default if any(m.id == default for m in found) else ""


class Recorder:
    """Records until it is closed. `heard` gets every piece of sound, `lost` one call when the sound ends by itself:
    whether there had been any, why, and whether it is because the person (or their company) does not allow it. Both are
    called from the recorder's own thread, and so are all troubles: a microphone that cannot be opened is a `lost` too."""

    def __init__(self, mic: Mic, heard: Callable[[bytes], None], lost: Callable[[bool, str, bool], None]):
        self.mic, self._heard, self._lost = mic, heard, lost
        self._closed = False
        self._lock = threading.Lock()                           # for the event: it must not be used once it is gone
        self._sound = _kernel.CreateEventW(None, False, False, None)
        self._thread = threading.Thread(target=self._run, name="recorder", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        self._any, why, denied = False, "", False
        try:
            with _system() as devices, _object() as device, _object() as client, _object() as capture:
                _device(devices, self.mic.id, byref(device))
                _activate(device, _I_CLIENT, _ALL, None, byref(client))
                _initialize(client, _SHARED, _EVENT | _CONVERT | _WELL, BUFFER, 0, _FORMAT, None)
                _set_event(client, self._sound)
                _service(client, _I_CAPTURE, byref(capture))
                _start(client)
                try:
                    why = self._listen(capture)
                finally:
                    _stop(client)
        except NoMic as e:
            why, denied = str(e), e.denied
        except Exception as e:                                  # a mistake of ours; the person hears of it as of any other trouble
            why = f"recording failed: {e!r}"
        finally:
            with self._lock:
                _kernel.CloseHandle(self._sound)
                self._sound = None
        if not self._closed:
            self._lost(self._any, why, denied)

    def _listen(self, capture: c_void_p) -> str:
        """Until it is closed, or nothing comes any more; the text says so then."""
        place, frames, flags, last = c_void_p(), c_uint32(), c_uint32(), time.monotonic()
        while not self._closed:
            _kernel.WaitForSingleObject(self._sound, 250)
            pieces = []
            while _next_packet(capture, byref(frames)) == 0 and frames.value:
                _get_buffer(capture, byref(place), byref(frames), byref(flags), None, None)
                size = frames.value * 2
                pieces.append(bytes(size) if flags.value & _SILENT else ctypes.string_at(place, size))
                _release_buffer(capture, frames.value)
            if pieces and not self._closed:
                self._any, last = True, time.monotonic()
                self._heard(b"".join(pieces))
            elif time.monotonic() - last > (wait := STALLED if self._any else FIRST):
                return f"no sound for {wait:g} s"
        return ""

    def close(self) -> None:
        """Nothing is heard any more once this has returned."""
        self._closed = True
        with self._lock:
            if self._sound:
                _kernel.SetEvent(self._sound)
        if threading.current_thread() is not self._thread:
            self._thread.join(2)
