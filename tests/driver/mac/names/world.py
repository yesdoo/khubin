"""A pretended Mac: programs with accessibility trees, windows, and the time that every question costs.

It behaves as the headers of Apple and the C code of PyObjC say, and as real Macs did (15.8.3, 26.7.3, 27.0.1): results come back as (error,
value), places are AXValue objects, what is missing in an answer about several things is an error in place of a value, and asking a hanging
program ends with "cannot complete" after the time that was set as the limit. `stand_ins` are the frameworks as modules.
"""
from __future__ import annotations

import contextlib
import time
from types import ModuleType, SimpleNamespace

LATENCY = 0.0                   # seconds per question
limit = 6.0                     # AXUIElementSetMessagingTimeout
questions = 0
sins: list[str] = []            # things that must never be asked
log: list[tuple] = []
trusted: dict = {"any": True, "all": True}
search: dict = {}               # the last question that searched a page
programs: dict[int, "El"] = {}
windows: list[dict] = []        # as the window server lists them, topmost first
paths: dict[int, str] = {}
languages = ["en-TH", "th-TH"]


class Value:
    """AXValueRef"""
    def __init__(self, kind: int, value: object):
        self.kind, self.value = kind, value


class Null:
    """NSNull"""


class El:
    """An element. What starts with AX is an attribute; `kids` become its children. found: what a search on this page finds. shown: which
    rows can be seen. closed: a menu that must not be asked for its entries."""

    def __init__(self, role: str, kids: list["El"] | None = None, at: tuple | None = None, settable: tuple = (), found: list | None = None,
                 shown: list | None = None, closed: bool = False, popups: tuple = (), **more: object):
        self.role, self.kids, self.up, self.pid, self.at, self.more = role, kids or [], None, 0, at, more
        self.settable, self.found, self.shown, self.closed, self.popups, self.hangs = settable, found, shown, closed, list(popups), False
        for k in self.kids:
            k.up = self

    def __repr__(self) -> str:
        return f"<{self.role} {self.more.get('AXTitle') or self.more.get('AXDescription') or self.more.get('AXValue') or ''}>"

    def add(self, kid: "El") -> "El":
        self.kids.append(kid)
        kid.up = self
        for el in kid.all():
            el.pid = self.pid
        return kid

    def all(self):
        yield self
        for k in self.kids:
            yield from k.all()

    def attribute(self, name: str) -> tuple[int, object]:
        if name == "AXRole":
            return 0, self.role
        if name == "AXChildren":
            if self.closed or self.role in ("AXMenuItem", "AXMenuBarItem", "AXMenuButton", "AXPopUpButton"):
                sins.append(f"asked for the entries of the closed {self!r}")
            return (0, list(self.kids)) if self.kids else (-25212, None)
        if name == "AXWindows" and self.role == "AXApplication":
            return 0, [k for k in self.kids if k.role == "AXWindow"]
        if name in ("AXVisibleRows", "AXVisibleChildren") and self.shown is not None:
            return (0, list(self.shown)) if self.shown else (-25212, None)
        if name == "AXRows" and self.role in ("AXTable", "AXOutline"):
            sins.append(f"asked for all rows of {self!r}")
            return 0, list(self.kids)
        if name == "AXParent":
            return (0, self.up) if self.up else (-25212, None)
        if name in ("AXPosition", "AXSize"):
            return (0, Value(*((1, self.at[:2]) if name == "AXPosition" else (2, self.at[2:])))) if self.at else (-25212, None)
        if name == "AXValue" and self.more.get("AXSubrole") == "AXSecureTextField":
            sins.append(f"read the password in {self!r}")
        if name == "AXNumberOfCharacters" and isinstance(self.more.get("AXValue"), str):
            return 0, len(self.more["AXValue"])
        if name in self.more:
            v = self.more[name]
            return 0, Value(4, v) if name.endswith("Range") else v
        return -25205, None


def program(pid: int, path: str, kids: list[El], popups: tuple = (), **more: object) -> El:
    app = El("AXApplication", kids, popups=popups, **more)
    for el in app.all():
        el.pid = pid
    for extra in more.values():
        if isinstance(extra, El):
            for el in extra.all():
                el.pid = pid
            extra.up = extra.up or app
    programs[pid], paths[pid] = app, path
    return app


def window(number: int, pid: int, rect: tuple, layer: int = 0, alpha: float = 1.0) -> dict:
    """On top of those that are there."""
    windows.insert(0, {"kCGWindowNumber": number, "kCGWindowOwnerPID": pid, "kCGWindowLayer": layer, "kCGWindowAlpha": alpha,
                       "kCGWindowBounds": dict(zip(("X", "Y", "Width", "Height"), rect))})
    return windows[0]


def asked(el: El) -> int:
    """One message. The error it ends with, 0 for none."""
    global questions
    questions += 1
    log.append((el.pid, el.role))
    if not trusted["any"]:
        return -25211
    if (program_ := programs.get(el.pid)) is not None and program_.hangs:
        time.sleep(limit)
        return -25204
    until = time.perf_counter() + LATENCY
    while time.perf_counter() < until:
        pass
    return 0


def reset() -> None:
    global questions, LATENCY, limit
    questions, LATENCY, limit = 0, 0.0, 6.0
    for kept in (sins, log, programs, windows, paths):
        kept.clear()
    trusted.update(any=True, all=True)
    languages[:] = ["en-TH", "th-TH"]


def hit(el: El, x: float, y: float) -> El | None:
    """The innermost element at a point, the last one drawn first."""
    for k in reversed(el.kids):
        if (found := hit(k, x, y)) is not None:
            return found
    r = el.at
    return el if r and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3] else None


# ------------------------------------------------------------------ the calls of a11y_api.py, with the shapes that PyObjC 13.1 gives them


_everything = El("AXSystemWide")


def _set_limit(el, seconds):
    global limit
    assert seconds > 0
    if el is _everything:
        limit = seconds
    return 0


def _get(el, name, none):
    assert none is None and isinstance(name, str)
    if err := asked(el):
        return err, None
    return el.attribute(name)


def _several(el, names, options, none):
    assert none is None and options == 0
    if err := asked(el):
        return err, None
    return 0, [v if not err else Value(5, err) for err, v in map(el.attribute, names)]


def _some(el, name, first, most, none):
    if err := asked(el):
        return err, None
    err, v = el.attribute(name)
    if err or not v:
        return err or -25212, None
    if name == "AXRows" and sins and "all rows" in sins[-1]:
        sins.pop()                          # a part of them is fine
    return 0, v[first:first + most]


def _ask(el, name, about, none):
    if err := asked(el):
        return err, None
    if name == "AXStringForRange" and isinstance(text := el.more.get("AXValue"), str):
        if el.more.get("AXSubrole") == "AXSecureTextField":
            sins.append(f"read the password in {el!r}")
        start, length = about.value
        if start < 0 or start + length > len(text):
            sins.append(f"asked for letters {start} to {start + length} of a text with {len(text)}")
            return -25200, None             # Chrome's address bar throws an exception over this
        return 0, text[start:start + length]
    if name == "AXUIElementsForSearchPredicate" and el.found is not None:
        assert about["AXDirection"] == "AXDirectionNext" and about["AXResultsLimit"] > 0 and about["AXSearchKey"]
        search.clear(), search.update(about)
        order = {id(e): n for n, e in enumerate(el.all())}          # as Firefox does it: what comes after the start in the page
        begin = order.get(id(about.get("AXStartElement")), 0)
        return 0, [f for f in el.found if order.get(id(f), 1) > begin][:about["AXResultsLimit"]]
    return -25213, None                     # kAXErrorParameterizedAttributeUnsupported


def _at(within, x, y, none):
    if err := asked(within):
        return err, None
    if within is not _everything and within.role != "AXApplication":
        sins.append(f"asked {within!r} for what is at a point: only a program or the whole system may be asked that")
        return -25201, None                 # kAXErrorIllegalArgument
    for program_ in programs.values() if within is _everything else [within]:
        found = next((f for p in program_.popups if (f := hit(p, x, y))), None) or hit(program_, x, y)
        bar = program_.more.get("AXMenuBar")
        if found := found or bar and hit(bar, x, y):
            return 0, found
    return -25212, None


def _act(el, action):
    if err := asked(el):
        return err
    log.append(("act", el, action))
    return 0


def _trusted(options=None):
    return trusted["all" if options else "any"]


class _Array(list):
    arrayWithArray_ = classmethod(lambda cls, items: cls(items))


class _Dictionary(dict):
    dictionaryWithDictionary_ = classmethod(lambda cls, d: cls(d))


def _rect(x, y, w, h):
    return SimpleNamespace(origin=SimpleNamespace(x=x, y=y), size=SimpleNamespace(width=w, height=h))


def _module(name: str, **what: object) -> ModuleType:
    m = ModuleType(name)
    vars(m).update(what)
    return m


stand_ins = {
    "HIServices": _module("HIServices", AXValueRef=Value, AXIsProcessTrusted=_trusted, AXIsProcessTrustedWithOptions=_trusted,
                          kAXTrustedCheckOptionTargetBundleIdentifier="one", kAXTrustedCheckTargetAllApplications="all",
                          AXUIElementCreateSystemWide=lambda: _everything, AXUIElementCreateApplication=lambda pid: programs.get(pid) or El("AXApplication"),
                          AXUIElementGetPid=lambda el, none: (0, el.pid), AXUIElementSetMessagingTimeout=_set_limit,
                          AXUIElementCopyAttributeValue=_get, AXUIElementCopyMultipleAttributeValues=_several, AXUIElementCopyAttributeValues=_some,
                          AXUIElementIsAttributeSettable=lambda el, name, none: (asked(el), int(name in el.settable)),
                          AXUIElementCopyParameterizedAttributeValue=_ask, AXUIElementCopyElementAtPosition=_at, AXUIElementPerformAction=_act,
                          AXValueCreate=Value, AXValueGetType=lambda v: v.kind, AXValueGetValue=lambda v, kind, none: (True, v.value)),
    "Foundation": _module("Foundation", NSNull=Null, NSBundle=None, NSArray=_Array, NSDictionary=_Dictionary, NSString=SimpleNamespace(stringWithString_=str),
                          NSNumber=SimpleNamespace(numberWithInt_=int), NSLocale=SimpleNamespace(preferredLanguages=lambda: languages)),
    "Quartz": _module("Quartz", kCGWindowListOptionOnScreenOnly=1, kCGWindowListExcludeDesktopElements=16, kCGNullWindowID=0,
                      CGWindowListCopyWindowInfo=lambda options, relative: [dict(w) for w in windows], CGMainDisplayID=lambda: 7,
                      CGGetActiveDisplayList=lambda most, none, also_none: (0, (7, 9), 2),
                      CGDisplayBounds=lambda display: _rect(0, 0, 1512, 982) if display == 7 else _rect(-1920, 0, 1920, 1080)),
    "objc": _module("objc", createFrameworkDirAndGetattr=None, autorelease_pool=contextlib.nullcontext, loadBundle=lambda *a, **k: "bundle",
                    loadBundleFunctions=lambda bundle, into, functions: into.update(
                        _AXUIElementGetWindow=lambda el, none: (0, el.more["number"]) if "number" in el.more else (-25201, 0)))}
