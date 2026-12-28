"""The microphones of a Mac: Core Audio knows which there are, an Audio Queue records from one of them.

Both are reached through ctypes; only the question whether we may listen at all goes through PyObjC. The queue turns whatever
the microphone gives into 16 kHz mono by itself, takes a device by its lasting id, and calls us from an ordinary thread of its
own, where Python does no harm. (AVAudioEngine hands out pieces of 100 ms at least, and wants its sound in the device's rate.)

macOS never says that it keeps the microphone from us: it hands out silence. So the permission is asked for beforehand.
"""
from __future__ import annotations

import ctypes
import struct
import threading
import time
from ctypes import CFUNCTYPE, POINTER, Structure, byref, c_bool, c_double, c_int32, c_long, c_uint32, c_void_p
from typing import Callable

from .mic import RATE, Mic, NoMic, in_time

STALLED = 4.0               # seconds without any data: the device is gone although nobody said so
FIRST = 10.0                # and before the first: a Bluetooth headset has to change over from music to speech
PIECE = 0.03                # seconds in one buffer
BUFFERS = 6                 # so many are with the system: this process may be kept from running for 0.18 s. It adds no delay
LOOK = 0.25                 # how often to see whether the microphone is still there

_FRAMEWORKS = "/System/Library/Frameworks/{0}.framework/{0}"


def _library(name: str) -> ctypes.CDLL:
    return ctypes.CDLL(_FRAMEWORKS.format(name))


_audio, _queue, _cf = _library("CoreAudio"), _library("AudioToolbox"), _library("CoreFoundation")


def _code(text: str) -> int:
    """'uid ' and the like: that is how Apple's headers write their numbers."""
    return int.from_bytes(text.encode("ascii"), "big")


class _Address(Structure):                          # AudioObjectPropertyAddress
    _fields_ = [("selector", c_uint32), ("scope", c_uint32), ("element", c_uint32)]


class _Format(Structure):                           # AudioStreamBasicDescription
    _fields_ = [("rate", c_double), ("format", c_uint32), ("flags", c_uint32), ("bytes_per_packet", c_uint32), ("frames_per_packet", c_uint32),
                ("bytes_per_frame", c_uint32), ("channels", c_uint32), ("bits", c_uint32), ("reserved", c_uint32)]


class _Buffer(Structure):                           # AudioQueueBuffer; what comes after `size` is of no use to us
    _fields_ = [("capacity", c_uint32), ("data", c_void_p), ("size", c_uint32), ("user", c_void_p)]


_FILLED = CFUNCTYPE(None, c_void_p, c_void_p, POINTER(_Buffer), c_void_p, c_uint32, c_void_p)       # AudioQueueInputCallback

for _lib, _name, *_takes in (
        (_audio, "AudioObjectGetPropertyDataSize", c_uint32, POINTER(_Address), c_uint32, c_void_p, POINTER(c_uint32)),
        (_audio, "AudioObjectGetPropertyData", c_uint32, POINTER(_Address), c_uint32, c_void_p, POINTER(c_uint32), c_void_p),
        (_audio, "AudioObjectSetPropertyData", c_uint32, POINTER(_Address), c_uint32, c_void_p, c_uint32, c_void_p),
        (_queue, "AudioQueueNewInput", POINTER(_Format), _FILLED, c_void_p, c_void_p, c_void_p, c_uint32, POINTER(c_void_p)),
        (_queue, "AudioQueueSetProperty", c_void_p, c_uint32, c_void_p, c_uint32),
        (_queue, "AudioQueueAllocateBuffer", c_void_p, c_uint32, POINTER(POINTER(_Buffer))),
        (_queue, "AudioQueueEnqueueBuffer", c_void_p, POINTER(_Buffer), c_uint32, c_void_p),
        (_queue, "AudioQueueStart", c_void_p, c_void_p),
        (_queue, "AudioQueueStop", c_void_p, c_bool),
        (_queue, "AudioQueueDispose", c_void_p, c_bool)):
    getattr(_lib, _name).argtypes, getattr(_lib, _name).restype = _takes, c_int32
_cf.CFStringCreateWithCString.argtypes, _cf.CFStringCreateWithCString.restype = (c_void_p, ctypes.c_char_p, c_uint32), c_void_p
_cf.CFStringGetLength.argtypes, _cf.CFStringGetLength.restype = (c_void_p,), c_long
_cf.CFStringGetCString.argtypes, _cf.CFStringGetCString.restype = (c_void_p, ctypes.c_char_p, c_long, c_uint32), c_bool
_cf.CFRelease.argtypes, _cf.CFRelease.restype = (c_void_p,), None

_UTF8 = 0x08000100
_SYSTEM = 1                                         # kAudioObjectSystemObject
_ANY, _INPUT = _code("glob"), _code("inpt")         # scopes
_DEVICES, _DEFAULT, _STREAMS, _UID, _NAME, _ALIVE, _HOGGED = map(_code, ("dev#", "dIn ", "stm#", "uid ", "lnam", "livn", "oink"))
_RUN_LOOP = _code("rnlp")                           # kAudioHardwarePropertyRunLoop
_CURRENT_DEVICE = _code("aqcd")                     # kAudioQueueProperty_CurrentDevice
_NOT_YET = -66665                                   # kAudioQueueErr_CannotStartYet: the device is being set up anew, try again shortly
_OURS = ("CADefaultDeviceAggregate", "VPAUAggregateAudioDevice")    # devices that macOS makes up for its own use in a program


# Core Audio learns of plugged and unplugged devices on the run loop of the main thread. This process has none, because its
# main thread waits for the core; without the next line the list of microphones would stay as it was in the beginning.
_audio.AudioObjectSetPropertyData(_SYSTEM, byref(_Address(_RUN_LOOP, _ANY, 0)), 0, None, ctypes.sizeof(c_void_p), byref(c_void_p()))


class _Failed(NoMic):
    def __init__(self, what: str, code: int):
        letters = struct.pack(">i", code)                       # most of Core Audio's errors are four letters: "!dev", "who?"
        super().__init__(f"{what}: {letters.decode('ascii') if letters.strip(b'!?').isalnum() else code}")


def _check(what: str, code: int) -> None:
    if code:
        raise _Failed(what, code)


# ---------------------------------------------------------------- which microphones there are

def _read(thing: int, what: int, scope: int, into: ctypes._SimpleCData | ctypes.Array) -> int:
    """Puts a property into `into`; returns its size."""
    size = c_uint32(ctypes.sizeof(into))
    _check(_name_of(what), _audio.AudioObjectGetPropertyData(thing, byref(_Address(what, scope, 0)), 0, None, byref(size), byref(into)))
    return size.value


def _size(thing: int, what: int, scope: int) -> int:
    size = c_uint32()
    _check(_name_of(what), _audio.AudioObjectGetPropertyDataSize(thing, byref(_Address(what, scope, 0)), 0, None, byref(size)))
    return size.value


def _name_of(what: int) -> str:
    return what.to_bytes(4, "big").decode("ascii")


def _number(thing: int, what: int) -> int:
    n = c_uint32()
    _read(thing, what, _ANY, n)
    return n.value


def _text(thing: int, what: int) -> str:
    s = c_void_p()
    _read(thing, what, _ANY, s)
    if not s:
        return ""
    try:
        room = ctypes.create_string_buffer(_cf.CFStringGetLength(s) * 4 + 1)
        return room.value.decode() if _cf.CFStringGetCString(s, room, len(room), _UTF8) else ""
    finally:
        _cf.CFRelease(s)


def _devices() -> dict[str, tuple[int, str]]:
    """lasting id -> (its number until it is unplugged, its name), for everything that can be recorded from."""
    ids = (c_uint32 * (_size(_SYSTEM, _DEVICES, _ANY) // 4 + 8))()              # + 8: one more may come before the next line
    out = {}
    for n in ids[:_read(_SYSTEM, _DEVICES, _ANY, ids) // 4]:
        try:
            if _size(n, _STREAMS, _INPUT) and (uid := _text(n, _UID)) and not any(o in uid for o in _OURS):
                out[uid] = n, _text(n, _NAME).strip() or uid
        except _Failed:
            continue                                                            # it was pulled out this very moment
    return out


def microphones() -> tuple[list[Mic], str]:
    """Every microphone, and the id of the one chosen in the system's settings ("": there is none).

    Raises NoMic(denied=True) when the person has said no: macOS would still name them all, and then hand out silence. The ids stay
    the same after a restart and when a microphone is plugged in again (some USB devices are only recognised in the same socket)."""
    if allowed() is False:
        raise _no()
    return in_time(_list)


def _list() -> tuple[list[Mic], str]:
    found = _devices()
    try:
        default = _number(_SYSTEM, _DEFAULT)
    except _Failed:
        default = 0
    return [Mic(uid, name) for uid, (_, name) in found.items()], next((uid for uid, (n, _) in found.items() if n == default), "")


# ---------------------------------------------------------------- may we listen?

def _no() -> NoMic:
    return NoMic("macOS keeps the microphone from us", denied=True)


def allowed() -> bool | None:
    """What the person has told macOS; None: they have not been asked yet. Does not ask."""
    import AVFoundation

    return {0: None, 3: True}.get(int(AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(AVFoundation.AVMediaTypeAudio)), False)


def ask(answered: Callable[[bool], None]) -> None:
    """Lets macOS ask the person; returns at once. `answered` is called from another thread. macOS asks once in the life of an app."""
    import AVFoundation

    def handler(yes: bool) -> None:                 # has to return None: PyObjC ends the process over anything else
        answered(bool(yes))

    AVFoundation.AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVFoundation.AVMediaTypeAudio, handler)


# ---------------------------------------------------------------- recording

class Recorder:
    """Records until it is closed. `heard` gets every piece of sound, `lost` one call when the sound ends by itself:
    whether there had been any, why, and whether it is because the person (or their company) does not allow it. All troubles
    come that way, also a microphone that cannot be opened. When macOS has to ask the person first, the recording begins by
    itself after their yes, however long that takes."""

    def __init__(self, mic: Mic, heard: Callable[[bytes], None], lost: Callable[[bool, str, bool], None]):
        self.mic, self._heard, self._lost = mic, heard, lost
        self._closed = threading.Event()
        self._news = threading.Event()                          # the person has answered, or it was closed
        self._handing = threading.RLock()                       # held while a piece is handed over: `close` waits for its end
        self._any, self._last = False, 0.0
        self._queue: c_void_p | None = None
        self._filled = _FILLED(self._piece)                     # the system keeps only its address: it must live as long as the queue
        self._thread = threading.Thread(target=self._run, name="recorder", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        why, denied = "", False
        try:
            self._permission()
            if not self._closed.is_set():
                why = self._record()
        except NoMic as e:
            why, denied = str(e), e.denied
        except Exception as e:                                  # a mistake of ours; the person hears of it as of any other trouble
            why = f"recording failed: {e!r}"
        ended = self._closed.is_set()
        self._closed.set()                                      # from here on no piece of sound gets through
        try:
            if not ended:
                self._lost(self._any, why, denied)              # first of all: to end the queue of a device that is gone may take long
        finally:
            if self._queue:
                _queue.AudioQueueStop(self._queue, True)
                _queue.AudioQueueDispose(self._queue, True)

    def _permission(self) -> None:
        yes = allowed()
        if yes is None:
            said = [False]                                      # so it stays when the recording is closed before they answer

            def answered(yes: bool) -> None:
                said[0] = yes
                self._news.set()

            ask(answered)
            self._news.wait()
            yes = said[0]
        if not yes and not self._closed.is_set():
            raise _no()

    def _record(self) -> str:
        """Until it is closed, or the microphone is gone; the text says so then."""
        device = _devices().get(self.mic.id)
        if device is None:
            raise NoMic("the microphone is not there")
        number = device[0]
        if (owner := self._owner(number)) > 0:
            raise NoMic(f"another program (process {owner}) uses the microphone for itself alone")
        queue = self._queue = c_void_p()
        as_ = _Format(RATE, _code("lpcm"), 0x4 | 0x8, 2, 1, 2, 1, 16, 0)        # whole numbers with a sign, packed
        _check("AudioQueueNewInput", _queue.AudioQueueNewInput(byref(as_), self._filled, None, None, None, 0, byref(queue)))
        uid = c_void_p(_cf.CFStringCreateWithCString(None, self.mic.id.encode(), _UTF8))
        try:
            _check("the queue's device", _queue.AudioQueueSetProperty(queue, _CURRENT_DEVICE, byref(uid), ctypes.sizeof(uid)))
        finally:
            _cf.CFRelease(uid)
        for _ in range(BUFFERS):
            b = POINTER(_Buffer)()
            _check("AudioQueueAllocateBuffer", _queue.AudioQueueAllocateBuffer(queue, int(RATE * PIECE) * 2, byref(b)))
            _check("AudioQueueEnqueueBuffer", _queue.AudioQueueEnqueueBuffer(queue, b, 0, None))
        for again in (True, True, True, False):
            code = _queue.AudioQueueStart(queue, None)
            if code != _NOT_YET or not again or self._closed.wait(0.15):
                break
        _check("AudioQueueStart", code)
        self._last = time.monotonic()
        while not self._closed.wait(LOOK):
            try:
                alive = _number(number, _ALIVE)
            except _Failed:                                     # macOS does not know this number any more
                alive = 0
            if not alive:
                return "the microphone was unplugged"
            if time.monotonic() - self._last > (wait := STALLED if self._any else FIRST):
                return f"no sound for {wait:g} s"
        return ""

    @staticmethod
    def _owner(number: int) -> int:
        pid = c_int32(-1)
        try:
            _read(number, _HOGGED, _ANY, pid)
        except _Failed:                                         # many devices do not know the question
            return -1
        return pid.value

    def _piece(self, _user: int, queue: int, buffer: ctypes._Pointer, _start: int, _n: int, _packets: int) -> None:
        """Called from a thread of the queue whenever a buffer is full; and for each buffer that is with the system when it stops."""
        if self._closed.is_set():
            return
        b = buffer.contents
        data = ctypes.string_at(b.data, b.size) if b.size else b""
        _queue.AudioQueueEnqueueBuffer(queue, buffer, 0, None)
        with self._handing:
            if data and not self._closed.is_set():
                self._any, self._last = True, time.monotonic()
                self._heard(data)

    def close(self) -> None:
        """Nothing is heard any more once this has returned."""
        self._closed.set()
        self._news.set()
        if self._handing.acquire(timeout=2):                    # Apple does not promise that ending the queue waits for a call that is on its way
            self._handing.release()
        if threading.current_thread() is not self._thread:
            self._thread.join(2)
