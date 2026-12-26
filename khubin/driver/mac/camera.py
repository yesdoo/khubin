"""Pictures of the screen, by ScreenCaptureKit: the older functions are marked obsolete and give nothing any more on macOS 26 and 27.

One stream is open while somebody needs the screen. The window server sends a picture when something has changed. While nothing changes none comes, so
the latest one is the screen as it is now; but only as long as nobody asks for fewer pictures than the display shows, see _settings. It lies in memory that
the window server itself has drawn into: here it is only mapped, never copied.

Our own windows are left out by naming the program that they belong to: another process that our core has started, see whose.siblings. A picture for the
phone is a second stream that leaves nothing out.

While a stream is open macOS shows a sign in the menu bar. So it closes some seconds after the last question, unless somebody is at work.

macOS asks the person twice: whether we may record the screen, and with the first picture whether we may go around its own window picker. While a question is
open no picture comes, and every new stream could put one more on the screen: then nothing is started anew.

The system calls us on threads of its own; no event loop is needed. An error that left such a call would end the process.
"""
from __future__ import annotations

import sys
import threading
import time
import traceback
from contextlib import suppress
from typing import Any, Callable

import numpy as np
import objc

import CoreMedia                # before the first picture: without it PyObjC does not know what a CMSampleBuffer is
import dispatch
import Quartz as Q
import ScreenCaptureKit as SCK
from Foundation import NSArray, NSObject

from ..system import Monitor, NotAllowed
from . import monitors, quartz, rights, whose, windows

SURFACES = 6                    # pictures that may be in use at the same time, by us and by the window server (3 to 8)
FIRST = 2.0                     # seconds until the first picture; after that macOS is most likely asking the person
GIVEN_UP = 60.0                 # when it never comes; after that a new stream is worth another try
ANSWER = 6.0                    # seconds for an answer of the system to anything else
LATE = 0.05                     # seconds until what a program has drawn is in a picture
AT_ONCE = 0.02                  # seconds in which a click asks for several places one after the other, and need not wait each time
FORGETS = 1.0                   # seconds
LINGERS = 4.0                   # seconds that a stream stays open without a question, while nobody is at work
LOOKS = 0.25                    # seconds between two looks whether the display and our own windows are still the same
SILENT = 20.0                   # seconds without a word of a stream after which it is compared with a single picture: some fall silent for good
SHADE = 40                      # of 255 in one colour: a single picture mixes what is translucent a little differently, by 10 to 40 in a few pixels
FEW = 60                        # pixels: a blinking caret is no sign that the stream is dead
HICCUP = 1.0                    # seconds; nobody reads a question and answers it as quickly, so such a no is one of macOS's own
WHY = {-3801: "permission", -3817: "stopped"}           # SCStreamErrorUserDeclined, SCStreamErrorUserStopped


class NoPicture(OSError):
    """why: permission; asking (macOS asks the person at this moment); stopped (by the person, in the menu bar: only new work opens it again);
    asleep; late; closed; failed."""

    def __init__(self, why: str, message: str = ""):
        super().__init__(f"{why}: {message}" if message else why)
        self.why, self.message = why, message

    def again(self) -> NoPicture:
        """An error that is raised twice remembers everybody who has seen it, and holds on to their pictures."""
        return NoPicture(self.why, self.message)


def _trouble(error: Any) -> NoPicture:
    if error is None:
        return NoPicture("failed", "the system gives no reason")
    code = int(error.code()) if error.domain() == SCK.SCStreamErrorDomain else 0
    return NoPicture(WHY.get(code, "failed"), f"{error.domain()} {error.code()}, {error.localizedDescription()}")


def _log(text: str) -> None:
    print(f"screen: {text}", file=sys.stderr, flush=True)


def _ask(call: Callable, *args: Any, answers: int, seconds: float = ANSWER) -> list:
    """Call something that answers through a completion handler, and wait for that."""
    done, got = threading.Event(), []

    def one(error):
        got.append(error)
        done.set()

    def two(result, error):
        got.extend((result, error))
        done.set()

    call(*args, one if answers == 1 else two)           # PyObjC counts the arguments of a handler
    if not done.wait(seconds):
        raise NoPicture("late", f"no answer within {seconds:g} s")
    return got


# ------------------------------------------------------------------ one picture


class _Mapped:
    """The memory of one picture. numpy holds on to this object for as long as any view of the picture exists; after the last of them the
    window server gets it back."""

    def __init__(self, sample: Any, buffer: Any):
        self._sample = sample                           # who holds the whole message holds its memory for certain
        if Q.CVPixelBufferLockBaseAddress(buffer, Q.kCVPixelBufferLock_ReadOnly):
            raise NoPicture("failed", "the picture cannot be read")
        self._buffer = buffer                           # from here on __del__ unlocks it, whatever happens
        w, h, row = Q.CVPixelBufferGetWidth(buffer), Q.CVPixelBufferGetHeight(buffer), Q.CVPixelBufferGetBytesPerRow(buffer)
        base = Q.CVPixelBufferGetBaseAddress(buffer)
        if base is None or base is objc.NULL or not w or not h or row < 4 * w:
            raise NoPicture("failed", "the picture is empty")
        address = np.frombuffer(base.as_buffer(h * row), np.uint8).__array_interface__["data"][0]
        # Rows may be padded. BGRA in memory is 0xAARRGGBB as a number.
        self.__array_interface__ = {"version": 3, "shape": (h, w), "typestr": "<u4", "strides": (row, 4), "data": (address, True)}

    def __del__(self, unlock=Q.CVPixelBufferUnlockBaseAddress, flag=Q.kCVPixelBufferLock_ReadOnly):
        if (buffer := self.__dict__.pop("_buffer", None)) is not None:
            unlock(buffer, flag)


def _mapped(sample: Any) -> np.ndarray | None:
    buffer = CoreMedia.CMSampleBufferGetImageBuffer(sample)
    return None if buffer is None else np.asarray(_Mapped(sample, buffer))


def _apart(a: np.ndarray, b: np.ndarray) -> int:
    """How many pixels look clearly different, and not only a shade."""
    x, y, most = a[a != b], b[a != b], 0
    for shift in (16, 8, 0):
        most = np.maximum(most, np.abs((x >> shift & 255).astype(np.int16) - (y >> shift & 255).astype(np.int16)))
    return int(np.count_nonzero(most > SHADE))


def _settings(w: int, h: int) -> Any:
    c = SCK.SCStreamConfiguration.alloc().init()
    c.setWidth_(w)
    c.setHeight_(h)
    c.setCaptureResolution_(SCK.SCCaptureResolutionBest)
    c.setPixelFormat_(Q.kCVPixelFormatType_32BGRA)
    c.setColorSpaceName_(Q.kCGColorSpaceSRGB)           # nobody holds on to this string: it has to be Apple's constant
    c.setShowsCursor_(False)
    c.setQueueDepth_(SURFACES)
    # As often as the display draws. With any limit the window server leaves out what changes too soon after the last picture, and when nothing
    # changes after that, the latest picture stays an old one.
    c.setMinimumFrameInterval_(CoreMedia.CMTimeMake(0, 1))
    return c


# ------------------------------------------------------------------ the stream


class KhubinPictures(NSObject, protocols=[objc.protocolNamed("SCStreamOutput"), objc.protocolNamed("SCStreamDelegate")]):
    """Receives what a stream sends."""

    def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
        with _nothing_gets_out(), objc.autorelease_pool():
            if kind == SCK.SCStreamOutputTypeScreen and self.receiver:
                self.receiver.arrived(sample)

    def stream_didStopWithError_(self, stream, error):
        with _nothing_gets_out():
            if self.receiver:
                self.receiver.ended(_trouble(error))


class _nothing_gets_out(suppress):
    def __init__(self) -> None:
        super().__init__(BaseException)

    def __exit__(self, kind, error, trace):
        if error is not None:
            with suppress(BaseException):               # whoever reads the log may be gone
                traceback.print_exception(error)
        return super().__exit__(kind, error, trace)


class _Stream:
    def __init__(self, shown: Any, monitor: Monitor, display: int, without: frozenset[int]):
        self.monitor, self.display, self.without = monitor, display, without        # without: the processes whose windows are left out
        self.n = 0
        self.asked_at, self.heard_at, self.came_at, self.over_at = time.monotonic(), 0.0, 0.0, 0.0
        self.over: NoPicture | None = None
        self.unwanted = False                           # nobody needs it any more: it goes with its first picture
        self._pixels: np.ndarray | None = None
        self._came = threading.Condition()
        self._begun = threading.Event()                 # the system has answered to the start. Nobody may stop it before that
        self._out = KhubinPictures.alloc().init()       # the stream does not hold on to it
        self._out.receiver = self
        self._stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(shown, _settings(*monitors.pixels(monitor)), self._out)
        ok, error = self._stream.addStreamOutput_type_sampleHandlerQueue_error_(
            self._out, SCK.SCStreamOutputTypeScreen, dispatch.dispatch_queue_create(b"khubin.pictures", None), None)
        if not ok:
            raise _trouble(error)

        def answered(error):
            with _nothing_gets_out():
                if error is not None:
                    self.ended(_trouble(error))
                self._begun.set()
        self._stream.startCaptureWithCompletionHandler_(answered)       # not waited for: while macOS asks the person it may take minutes

    @property
    def waiting(self) -> bool:
        return not self.n and not self.over

    def show(self, shown: Any, without: frozenset[int]) -> None:
        """Leave out other programs than before."""
        n = self.n
        [error] = _ask(self._stream.updateContentFilter_completionHandler_, shown, answers=1)
        if error is not None:
            raise _trouble(error)
        self.without = without
        with self._came:                                # what was on its way may still show the old state
            self._came.wait_for(lambda: self.n > n or self.over, 0.3)

    def close(self) -> None:
        if self._out.receiver is None:
            return
        self._out.receiver = None
        if not self.over:
            self._begun.wait(1.5)
            with suppress(NoPicture):                   # nobody answers any more
                _ask(self._stream.stopCaptureWithCompletionHandler_, answers=1, seconds=1.5)
        self._stream.removeStreamOutput_type_error_(self._out, SCK.SCStreamOutputTypeScreen, None)
        self.ended(NoPicture("closed"))

    # ---- called by the system, on its own thread

    def arrived(self, sample: Any) -> None:
        now, pixels = time.monotonic(), _mapped(sample)
        with self._came:
            self.heard_at = now; self.words = getattr(self, "words", 0) + 1
            if pixels is not None and not self.over:    # without one: nothing has changed. That may come as often as the display draws, or never
                self.n += 1
                self._pixels, self.came_at = pixels, now
            self._came.notify_all()
        if self.unwanted and self.n:                    # not here and now: closing waits for an answer
            threading.Thread(target=self.close, name="closes the screen", daemon=True).start()

    def ended(self, why: NoPicture) -> None:
        with self._came:
            if not self.over:
                self.over, self.over_at = why, time.monotonic()
            self._pixels = None
            self._came.notify_all()

    # ---- called by us

    def latest(self) -> np.ndarray:
        with self._came:
            if self._came.wait_for(lambda: self.n or self.over, FIRST):
                if self.over:
                    raise self.over.again()
                return self._pixels
        raise NoPicture("asleep" if _dark() else "asking" if rights.question_is_open() else "late", f"no picture within {FIRST:g} s")

    def silent_for(self) -> float:
        return time.monotonic() - self.heard_at if self.n else 0.0


def _dark() -> bool:
    """Do the displays sleep? Nothing is drawn then, and the last picture is an old one."""
    wrong, _, awake = Q.CGGetActiveDisplayList(16, None, None)
    return (not wrong and not awake) or bool(Q.CGDisplayIsAsleep(Q.CGMainDisplayID()))


# ------------------------------------------------------------------ what the driver uses


class Camera:
    """For all threads of the driver together."""

    def __init__(self, with_us: bool):
        self._with_us = with_us
        self._lock = threading.RLock()                  # opening and closing. Nobody needs it to look at the latest picture
        self._stream: _Stream | None = None
        self._stopped: NoPicture | None = None          # by the person: until there is new work
        self._caught_up = self._came_at = 0.0           # when we have last looked for what the stream has left out, and when its latest picture came
        self._newer: tuple[_Stream, int, np.ndarray] | None = None      # a single picture that shows what the stream has left out after so many of its own
        self._content: Any = None                       # what there was when we last asked: displays, windows, programs
        self._asked_at = self._looked_at = self._checked_at = 0.0
        self._not_before, self._pause, self._hiccups = 0.0, 0.5, 0
        self.monitor = Monitor(0, 0, 0, 0, 0, 1.0)      # the one that is wanted

    # ---- opening and closing

    def forgive(self) -> None:
        """Somebody wants something done: that they had ended it before is forgotten."""
        self._stopped, self._not_before, self._pause, self._hiccups = None, 0.0, 0.5, 0

    def rest(self, leaving: bool = False) -> None:
        """Close the stream when nobody has asked for some seconds. One that waits for its first picture stays: macOS may be asking the person, and a
        new one could put one more question on the screen."""
        with self._lock:
            stream = self._stream
            if stream is None or not leaving and time.monotonic() - self._asked_at < LINGERS:
                return
            stream.unwanted = stream.waiting
            if leaving or not stream.waiting:
                self._stream = None
                stream.close()

    def _ready(self) -> _Stream:
        now, stream = time.monotonic(), self._stream
        if self._stopped and now - self._asked_at > LINGERS:
            self.forgive()                              # whoever asks now wants something new
        self._asked_at = now
        if stream and not stream.over and (now - stream.asked_at < GIVEN_UP or rights.question_is_open() if stream.waiting else self._fits(stream, now)):
            stream.unwanted = False
            return stream
        with self._lock, objc.autorelease_pool():
            if self._stream is not stream:
                return self._ready()                    # another thread was quicker
            if stream:
                self._stream = None
                self._learn(stream)
                stream.close()
            if self._stopped:
                raise self._stopped.again()
            if now < self._not_before:                  # macOS may put a question on the screen with every start
                raise NoPicture("failed", "the last stream has ended, the next try is in a moment")
            if not rights.allowed()["screen"]:
                raise NoPicture("permission")
            if _dark():
                raise NoPicture("asleep")
            display = monitors.display_of(self.monitor)
            shown, without = self._filter(display, fresh=True)
            self._stream = _Stream(shown, monitors.as_it_is(self.monitor), display, without)
            self._checked_at = time.monotonic()
            _rests()
            return self._stream

    def _learn(self, old: _Stream) -> None:
        """What the end of a stream means for the next one."""
        why = old.over.why if old.over else ""
        if old.n:
            self._pause, self._hiccups = 0.5, 0
        if why == "permission" and not old.n and old.over_at - old.asked_at < HICCUP and self._hiccups < 3 and rights.allowed()["screen"]:
            self._hiccups += 1
            self._not_before = time.monotonic() + 0.4
        elif why in ("permission", "stopped"):
            self._stopped = old.over.again()
        elif why != "closed" and not old.n:
            self._not_before, self._pause = time.monotonic() + self._pause, min(30.0, 2 * self._pause)

    def _fits(self, stream: _Stream, now: float) -> bool:
        """Is it still this monitor, with this size, and are our own windows left out? A program of ours that has started since is not."""
        if now - self._looked_at < LOOKS and stream.monitor[:1] == self.monitor[:1]:
            return True
        self._looked_at = now
        if monitors.as_it_is(self.monitor) != stream.monitor or monitors.display_of(self.monitor) != stream.display or _dark():
            return False
        if not self._with_us and (new := whose.siblings(s.pid for s in windows.on_screen()) - stream.without):
            with self._lock, objc.autorelease_pool():
                try:
                    stream.show(*self._filter(stream.display, fresh=True))
                except NoPicture as e:                  # they are in the picture for a while, which is better than none
                    _log(f"our own windows are not left out yet: {e}")
                if new - stream.without:                # not in the list of the system yet
                    self._looked_at = now + 1 - LOOKS
        if stream.silent_for() > SILENT and now - self._checked_at > SILENT:
            self._checked_at = now
            return self._is_alive(stream)
        return True

    def _is_alive(self, stream: _Stream) -> bool:
        """A still screen may be as silent as a dead stream."""
        try:
            single = self._single(self._filter(stream.display)[0], *monitors.pixels(stream.monitor))
            seen = stream.latest()
        except NoPicture:
            return True                                 # nobody can tell
        if single.shape == seen.shape and _apart(single, seen) <= FEW or stream.silent_for() < 1:
            return True
        _log("the stream had fallen silent")
        return False

    # ---- what is in the picture

    def _filter(self, display: int, but: int = 0, fresh: bool = False) -> tuple[Any, frozenset[int]]:
        """All that is on this display except our own programs with all their windows, also those that they open later. but: this window of ours is
        to be seen all the same."""
        if fresh or self._content is None:
            everything = SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_
            content, error = _ask(everything, False, False, answers=2)
            if error is not None:
                raise _trouble(error)
            if content is None or not content.displays():
                raise NoPicture("asleep" if _dark() else "failed", "there is no display")
            self._content = content
        d = next((d for d in self._content.displays() if d.displayID() == display), self._content.displays()[0])
        ours = {} if self._with_us else {a.processID(): a for a in self._content.applications()}
        without = whose.siblings(ours)
        # Real arrays of the system: what PyObjC makes of a Python list cannot be sent to another process by the strict rules of today.
        programs = NSArray.arrayWithArray_([ours[p] for p in without])
        windows_ = NSArray.arrayWithArray_([w for w in self._content.windows() if w.windowID() == but])
        return SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(d, programs, windows_), frozenset(without)

    def _single(self, shown: Any, w: int, h: int) -> np.ndarray:
        """A picture apart from the stream. It makes macOS check our permission three times and open a stream of its own, so: seldom."""
        with objc.autorelease_pool():
            sample, error = _ask(SCK.SCScreenshotManager.captureSampleBufferWithFilter_configuration_completionHandler_, shown, _settings(w, h), answers=2)
            if error is not None:
                raise _trouble(error)
            if sample is None or (pixels := _mapped(sample)) is None:
                raise NoPicture("failed", "a single picture came empty")
            return pixels

    def with_window(self, id: int) -> np.ndarray | None:
        """The screen as it is now with this window of ours."""
        stream = self._ready()
        return self._if_it_works(lambda: self._single(self._filter(stream.display, but=id)[0], *monitors.pixels(stream.monitor)))

    def only(self, id: int, size: tuple[float, float]) -> np.ndarray | None:
        """What is drawn in this window alone, small. The highest 8 bits say how much of a pixel is covered."""
        def make() -> np.ndarray:
            w = next((w for w in self._content.windows() if w.windowID() == id), None) if self._content else None
            if w is None:
                raise NoPicture("failed", "this window is not in the list")
            return self._single(SCK.SCContentFilter.alloc().initWithDesktopIndependentWindow_(w), max(1, round(size[0] / 4)), max(1, round(size[1] / 4)))
        return self._if_it_works(make)

    @staticmethod
    def _if_it_works(make: Callable[[], np.ndarray]) -> np.ndarray | None:
        try:
            return make()
        except NoPicture as e:                          # then the AI does not see what it has drawn; that is no reason to stop
            _log(f"no picture with our drawings: {e}")
            return None

    # ---- pictures

    def picture(self) -> np.ndarray:
        """The screen as it is now, 0xFFRRGGBB, read-only. Takes no time, except for the first one: 0.1 to 0.5 s."""
        # The stream of macOS 15 forgets so often that whoever only looks, like the phone, would see an old picture for long.
        if rights.version() < (26,) and time.monotonic() - max(self._caught_up, self._came_at) > FORGETS:
            self.catch_up()
        return self._latest()

    def _latest(self) -> np.ndarray:
        until = time.monotonic() + ANSWER
        while True:
            stream = None
            try:
                stream = self._ready()
                latest, newer, self._came_at = stream.latest(), self._newer, stream.came_at
                return newer[2] if newer and newer[:2] == (stream, stream.n) else latest
            except NoPicture as e:
                if e.why == "asking" or e.why == "permission" and not stream:           # what a no to a stream means is for _learn to say
                    raise NotAllowed("screen") from None
                if e.why not in ("closed", "failed", "permission") or time.monotonic() > until:
                    raise
            time.sleep(0.05)

    def catch_up(self) -> None:
        """What has been drawn by now is on its way for some milliseconds more."""
        if not self._look_apart():
            quartz.nap(LATE)
        self._caught_up = time.monotonic()

    def _look_apart(self) -> bool:
        """What the stream does not show. Now and then the last of several changes is missing in it until something else moves: 34 of 40 on macOS 15.8, 1 of
        40 on 26.7. A single picture has it, is the same but for the shade of what is translucent, and takes no longer than waiting for the stream would."""
        try:
            seen, stream = self._latest(), self._ready()
            n = stream.n
            single = self._single(self._filter(stream.display)[0], *monitors.pixels(stream.monitor))
        except NoPicture:
            return False
        if single.shape != seen.shape or _apart(single, seen):
            self._newer = stream, n, single
        return True

    def caught_up(self) -> None:
        """The same, unless that has just been done."""
        if time.monotonic() - self._caught_up > AT_ONCE:
            self.catch_up()


_cameras = {with_us: Camera(with_us) for with_us in (False, True)}
_at_work = False
_guard = threading.Lock()
_resting: threading.Thread | None = None


def camera(with_us: bool, monitor: Monitor) -> Camera:
    c = _cameras[with_us]
    c.monitor = monitor
    return c


def _rests() -> None:
    """A thread that closes what nobody needs, for as long as something is open."""
    global _resting

    def run() -> None:
        global _resting
        while True:
            time.sleep(1.0)
            for with_us, c in _cameras.items():
                if with_us or not _at_work:
                    c.rest()
            with _guard:
                if not any(c._stream for c in _cameras.values()):
                    _resting = None
                    return
    with _guard:
        if _resting is None:
            _resting = threading.Thread(target=run, name="screen rests", daemon=True)
            _resting.start()


def at_work(on: bool) -> None:
    """Somebody is at work: open the stream ahead of the first picture."""
    global _at_work
    _at_work = on
    c = _cameras[False]
    if on:
        for each in _cameras.values():
            each.forgive()
        if rights.allowed()["screen"] and c.monitor.w:
            with suppress(NoPicture):
                c._ready()


def leave() -> None:
    """This process ends."""
    for c in _cameras.values():
        c.rest(leaving=True)
