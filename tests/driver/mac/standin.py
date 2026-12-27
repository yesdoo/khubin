"""A little window server in the place of Apple's frameworks, so that what khubin/driver/mac decides about events and windows can be tried on every system. It
knows what was seen on real Macs: whoever posts an event stands on it, a stroke that begins with a new line loses the rest, a hidden keyboard hides keys from
taps, a new event has the flags of the one before. It proves nothing about macOS itself: tests/real/mac does."""
from __future__ import annotations

import contextlib
import importlib
import sys
import types
from unittest import mock

import numpy as np

ME, SOMEBODY = 4711, 99
DOWNS, UPS, DRAGS, KEYS = {1: 0, 3: 1, 25: 2}, {2: 0, 4: 1, 26: 2}, {6: 0, 7: 1, 27: 2}, (10, 11, 12)
MODIFIER = {0x37: 1 << 20, 0x36: 1 << 20, 0x38: 1 << 17, 0x3C: 1 << 17, 0x3A: 1 << 19, 0x3D: 1 << 19, 0x3B: 1 << 18, 0x3E: 1 << 18}
CONSTANTS = dict(
    kCGHIDEventTap=0, kCGSessionEventTap=1, kCGHeadInsertEventTap=0, kCGEventTapOptionListenOnly=1, kCGEventTapDisabledByTimeout=0xFFFFFFFE, kCGEventTapDisabledByUserInput=0xFFFFFFFF,
    kCGEventLeftMouseDown=1, kCGEventLeftMouseUp=2, kCGEventRightMouseDown=3, kCGEventRightMouseUp=4, kCGEventMouseMoved=5, kCGEventLeftMouseDragged=6, kCGEventRightMouseDragged=7,
    kCGEventKeyDown=10, kCGEventKeyUp=11, kCGEventFlagsChanged=12, kCGEventScrollWheel=22, kCGEventOtherMouseDown=25, kCGEventOtherMouseUp=26, kCGEventOtherMouseDragged=27,
    kCGEventFlagMaskShift=1 << 17, kCGEventFlagMaskControl=1 << 18, kCGEventFlagMaskAlternate=1 << 19, kCGEventFlagMaskCommand=1 << 20, kCGEventFlagMaskNumericPad=1 << 21,
    kCGEventFlagMaskHelp=1 << 22, kCGEventFlagMaskSecondaryFn=1 << 23, kCGEventSourceStateCombinedSessionState=0, kCGEventSourceStateHIDSystemState=1,
    kCGMouseEventNumber=0, kCGMouseEventClickState=1, kCGMouseEventButtonNumber=3, kCGMouseEventDeltaX=4, kCGMouseEventDeltaY=5, kCGKeyboardEventAutorepeat=8,
    kCGKeyboardEventKeycode=9, kCGScrollWheelEventDeltaAxis1=11, kCGScrollWheelEventDeltaAxis2=12, kCGEventSourceUnixProcessID=41, kCGScrollWheelEventPointDeltaAxis1=96,
    kCGScrollWheelEventPointDeltaAxis2=97, kCGScrollWheelEventMomentumPhase=123, kCGScrollEventUnitPixel=0, kCGEventSuppressionStateSuppressionInterval=0,
    kCGEventSuppressionStateRemoteMouseDrag=1, kCGEventFilterMaskPermitAllEvents=7, kCFRunLoopCommonModes="common", kCGWindowListOptionOnScreenOnly=1,
    kCGWindowListExcludeDesktopElements=16, kCGWindowListOptionAll=0, kCGNullWindowID=0)


class Event:
    def __init__(self, kind, at, flags=0, **fields):
        self.kind, self.at, self.flags, self.text = kind, tuple(map(float, at)), flags, None
        self.fields = {CONSTANTS[k]: v for k, v in fields.items()}

    def __repr__(self): return f"<{self.kind} {self.at} {self.flags:#x} {self.fields} {self.text!r}>"
    def __getitem__(self, name): return self.fields.get(CONSTANTS[name], 0)


class Server:
    def __init__(self):
        self.posted: list[Event] = []           # by the driver
        self.pointer, self.flags, self.buttons, self.counted = (500.0, 400.0), 0, set(), {}
        self.taps, self.secure, self.control = [], False, True
        self.windows: list[dict] = []
        self.front = self.keys = 0              # the program in front; the one that has the keys, when that is another

    def comes(self, e: Event, pid: int) -> None:
        """Into the session."""
        e.fields[CONSTANTS["kCGEventSourceUnixProcessID"]] = pid
        if e.kind not in (*KEYS, 22):
            self.pointer = e.at
        if e.kind in DOWNS:
            self.buttons.add(DOWNS[e.kind])
        elif e.kind in UPS:
            self.buttons.discard(UPS[e.kind])
        self.flags = e.flags
        if not pid:
            self.counted[e.kind] = self.counted.get(e.kind, 0) + 1
        for tap in list(self.taps):
            if tap["on"] and tap["mask"] >> e.kind & 1 and not (self.secure and e.kind in (10, 11)):
                tap["came"](None, e.kind, e, None)

    # ---- the person

    def person(self, kind, at=None, flags=0, pid=0, **fields):
        self.comes(Event(kind, at or self.pointer, flags, **fields), pid)

    def person_key(self, code, flags=0, pid=0):
        for kind in (10, 11):
            self.person(kind, flags=flags, pid=pid, kCGKeyboardEventKeycode=code)

    def text(self) -> str:
        """What a program makes of our keys."""
        return "".join({0x24: "\n", 0x30: "\t"}.get(e["kCGKeyboardEventKeycode"], "?") if e.text is None else e.text for e in self.posted if e.kind == 10)


S = Server()


def _quartz() -> types.ModuleType:
    q = types.ModuleType("Quartz")
    vars(q).update(CONSTANTS)

    def f(function):
        setattr(q, function.__name__, function)
        return function

    @f
    def CGEventCreate(source): return Event(0, S.pointer)
    @f
    def CGEventGetLocation(e): return types.SimpleNamespace(x=e.at[0], y=e.at[1])
    @f
    def CGEventSetLocation(e, at): e.at = tuple(at)
    @f
    def CGEventGetTimestamp(e): return getattr(e, "stamp", 0)
    @f
    def CGEventGetFlags(e): return e.flags
    @f
    def CGEventSetFlags(e, flags): e.flags = flags
    @f
    def CGEventGetIntegerValueField(e, field): return e.fields.get(field, 0)
    @f
    def CGEventSetIntegerValueField(e, field, value): e.fields[field] = value
    @f
    def CGEventSourceCreate(state): return {"state": state}
    @f
    def CGEventSourceSetLocalEventsSuppressionInterval(source, seconds): pass
    @f
    def CGEventSourceSetLocalEventsFilterDuringSuppressionState(source, mask, state): pass
    @f
    def CGEventCreateMouseEvent(source, kind, at, button): return Event(kind, at, S.flags, kCGMouseEventButtonNumber=button)
    @f
    def CGEventCreateScrollWheelEvent(source, units, count, *wheels):
        return Event(22, S.pointer, S.flags, kCGScrollWheelEventPointDeltaAxis1=wheels[0], kCGScrollWheelEventPointDeltaAxis2=wheels[1])
    @f
    def CGEventCreateKeyboardEvent(source, code, down):
        return Event(12 if code in MODIFIER else 10 if down else 11, S.pointer, S.flags, kCGKeyboardEventKeycode=code)
    @f
    def CGEventKeyboardSetUnicodeString(e, count, text):
        assert count == len(text.encode("utf-16-le")) // 2 <= 20, "older systems cut off what comes after the 20th unit"
        e.text = text[0] if text[0] in "\n\t" else text
    @f
    def CGEventPost(where, e):
        S.posted.append(e)
        S.comes(e, ME)
    @f
    def CGEventSourceCounterForEventType(state, kind): return S.counted.get(kind, 0)
    @f
    def CGEventSourceFlagsState(state): return S.flags
    @f
    def CGEventSourceButtonState(state, button): return button in S.buttons
    @f
    def CGEventTapCreate(where, place, options, mask, came, data):
        assert options == q.kCGEventTapOptionListenOnly
        S.taps.append(tap := {"on": True, "mask": mask, "came": came})
        return tap
    @f
    def CGEventTapEnable(tap, on): tap["on"] = on
    @f
    def CGEventTapIsEnabled(tap): return tap["on"]
    @f
    def CFMachPortInvalidate(tap): S.taps = [t for t in S.taps if t is not tap]
    @f
    def CGWindowListCopyWindowInfo(options, window): return [w for w in S.windows if options == 0 or w.get("shown", True)]
    for nothing in ("CFMachPortCreateRunLoopSource", "CFRunLoopAddSource", "CFRunLoopGetMain", "CFRunLoopRemoveSource"):
        setattr(q, nothing, lambda *a: None)
    return q


class Pictures:
    """ScreenCaptureKit and the display: `shows` is what is on the screen, and changing it sends a picture to every open stream."""

    def __init__(self):
        self.size, self.streams, self.opened, self.refuses, self.silent = (100, 60), [], 0, None, False
        self.shows = np.zeros((60, 100), np.uint32)

    def paint(self, colour: int) -> None:
        self.shows = np.full(self.size[::-1], colour, np.uint32)
        for s in self.streams:
            s.sends()


P = Pictures()


class Any_:
    """An object of Apple's that takes every setting."""
    def __init__(self): self.set = {}
    def __getattr__(self, name): return lambda *a: self.set.__setitem__(name, a)


class Stream:
    def __init__(self): self.on = False

    def initWithFilter_configuration_delegate_(self, shown, settings, out):
        self.shown, self.settings, self.out = shown, settings.set, out
        return self

    def addStreamOutput_type_sampleHandlerQueue_error_(self, out, kind, queue, error): return True, None

    def startCaptureWithCompletionHandler_(self, answered):
        P.opened += 1
        if P.refuses:
            answered(P.refuses)
            return
        answered(None)
        P.streams.append(self)
        self.sends()

    def stopCaptureWithCompletionHandler_(self, answered):
        P.streams = [s for s in P.streams if s is not self]
        answered(None)

    def removeStreamOutput_type_error_(self, *a): pass

    def updateContentFilter_completionHandler_(self, shown, answered):
        self.shown = shown
        answered(None)
        self.sends()

    def sends(self) -> None:
        if not P.silent:
            self.out.stream_didOutputSampleBuffer_ofType_(self, sample(self.settings), 0)


def sample(settings: dict) -> dict:
    """In rows that are longer than the picture, as macOS makes them."""
    w, h = settings["setWidth_"][0], settings["setHeight_"][0]
    rows = np.zeros((h, w + 12), np.uint32)
    rows[:, :w] = P.shows[:h, :w]
    return {"rows": rows, "w": w, "h": h}


class Error:
    def __init__(self, code): self._code = code
    def domain(self): return "SC"
    def code(self): return self._code
    def localizedDescription(self): return "because"


class Filter:
    def initWithDisplay_excludingApplications_exceptingWindows_(self, display, programs, windows):
        self.without = {p.processID() for p in programs}
        return self


def _capture(q) -> dict[str, types.ModuleType]:
    """What camera.py wants besides."""
    alloc = lambda cls: type(cls.__name__, (), {"alloc": staticmethod(lambda: types.SimpleNamespace(init=cls, **{
        n: (lambda *a, n=n: getattr(cls(), n)(*a)) for n in vars(cls) if n.startswith("initWith")}))})
    sck, media, dispatch, foundation = (types.ModuleType(n) for n in ("ScreenCaptureKit", "CoreMedia", "dispatch", "Foundation"))
    app = lambda pid: types.SimpleNamespace(processID=lambda: pid)
    content = lambda: types.SimpleNamespace(displays=lambda: [types.SimpleNamespace(displayID=lambda: 1)], windows=lambda: [],
                                            applications=lambda: [app(p) for p in {w["kCGWindowOwnerPID"] for w in S.windows}])
    vars(sck).update(SCStreamErrorDomain="SC", SCStreamOutputTypeScreen=0, SCCaptureResolutionBest=1, SCStream=alloc(Stream), SCContentFilter=alloc(Filter), SCStreamConfiguration=alloc(Any_),
                     SCShareableContent=types.SimpleNamespace(getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_=lambda a, b, call: call(content(), None)),
                     SCScreenshotManager=types.SimpleNamespace(captureSampleBufferWithFilter_configuration_completionHandler_=lambda f, c, call: call(sample(c.set), None)))
    vars(media).update(CMSampleBufferGetImageBuffer=lambda s: s, CMTimeMake=lambda a, b: (a, b))
    dispatch.dispatch_queue_create = lambda *a: None

    class NSObject:
        alloc = classmethod(lambda cls: cls())
        def init(self): return self
        def __init_subclass__(cls, protocols=()): pass
    vars(foundation).update(NSArray=types.SimpleNamespace(arrayWithArray_=list), NSObject=NSObject)
    vars(q).update(kCVPixelBufferLock_ReadOnly=1, kCVPixelFormatType_32BGRA=2, kCGColorSpaceSRGB="s", CVPixelBufferLockBaseAddress=lambda b, f: 0, CVPixelBufferUnlockBaseAddress=lambda b, f: 0,
                   CVPixelBufferGetWidth=lambda b: b["w"], CVPixelBufferGetHeight=lambda b: b["h"], CVPixelBufferGetBytesPerRow=lambda b: b["rows"].shape[1] * 4,
                   CVPixelBufferGetBaseAddress=lambda b: types.SimpleNamespace(as_buffer=lambda n: memoryview(b["rows"]).cast("B")[:n]),
                   CGMainDisplayID=lambda: 1, CGGetActiveDisplayList=lambda *a: (0, (1,), 1), CGDisplayIsAsleep=lambda d: False, CGDisplayCopyDisplayMode=lambda d: 1,
                   CGDisplayModeGetPixelWidth=lambda m: P.size[0],
                   CGDisplayBounds=lambda d: types.SimpleNamespace(origin=types.SimpleNamespace(x=0, y=0), size=types.SimpleNamespace(width=P.size[0], height=P.size[1])))
    return {m.__name__: m for m in (sck, media, dispatch, foundation)}


@contextlib.contextmanager
def macos():
    """The modules of khubin/driver/mac, read anew on top of the stand-ins."""
    objc = types.ModuleType("objc")
    objc.createFrameworkDirAndGetattr = None
    objc.autorelease_pool, objc.NULL, objc.protocolNamed = contextlib.nullcontext, object(), lambda name: name
    appkit = types.ModuleType("AppKit")
    appkit.NSObject = object
    tools = types.ModuleType("PyObjCTools")
    tools.AppHelper = types.SimpleNamespace(callAfter=lambda f: f())
    whose = types.ModuleType("khubin.driver.mac.whose")
    vars(whose).update(DOCK="dock", FINDER="finder", WINDOW_MANAGER="manager", NO_PROGRAMS={"dock"}, ONLY_FOR_THE_PERSON={"asks"}, drawn_for=lambda pid: pid, siblings=lambda pids: {p for p in pids if p >= 90},
                       program=lambda pid: types.SimpleNamespace(id=APPS[pid], name=APPS[pid].title(), folder=f"/{APPS[pid]}.app"))
    skylight = types.ModuleType("khubin.driver.mac.skylight")
    vars(skylight).update(front_pid=lambda: S.front, key_pid=lambda: S.keys or S.front, window_at=lambda x, y, below=0: None)
    ax = types.ModuleType("khubin.driver.mac.ax")
    ax.app, ax.get = lambda pid: pid, lambda app, name: None
    api = types.ModuleType("khubin.driver.mac.a11y_api")
    vars(api).update(NoAnswer=type("NoAnswer", (Exception,), {}), NotAllowed=type("NotAllowed", (Exception,), {}), app=lambda pid: pid, get=lambda el, name: None, at=lambda within, x, y: None)
    apart = {n: m for n, m in sys.modules.items() if not n.startswith("khubin.driver.mac")}
    new = {"Quartz": (q := _quartz()), **_capture(q), "objc": objc, "AppKit": appkit, "PyObjCTools": tools, whose.__name__: whose, skylight.__name__: skylight, ax.__name__: ax,
           api.__name__: api}
    with mock.patch.dict(sys.modules, {**apart, **new}, clear=True):
        import khubin.driver
        before = vars(khubin.driver).pop("mac", None)
        package = importlib.import_module("khubin.driver.mac")
        vars(package).update(whose=whose, skylight=skylight, ax=ax, a11y_api=api)
        m = {n: importlib.import_module(f"khubin.driver.mac.{n}") for n in ("quartz", "carbon", "keymap", "hand", "fields", "keyboard", "hotkey", "watch", "windows", "screen", "camera")}
        m["quartz"].nap = lambda seconds: None
        m["carbon"].secure_input = lambda: S.secure
        try:
            yield types.SimpleNamespace(**m, whose=whose, skylight=skylight, ax=ax)
        finally:
            if before is not None:
                khubin.driver.mac = before


APPS = {1: "dock", 2: "finder", 10: "mail", 11: "notes", 12: "asks", 90: "khubin", 91: "khubin"}
