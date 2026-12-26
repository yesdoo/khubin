"""The accessibility calls of macOS as plain Python functions. This is the only file that knows how PyObjC spells them.

    ax.patience(0.1)
    chrome = ax.app(4711)
    ax.several(chrome, ["AXRole", "AXTitle"])       -> {"AXRole": "AXApplication", "AXTitle": "Google Chrome"}
    ax.at(chrome, 900, 1080)                        -> an element, or None

What an element does not have is left out or None; that is ordinary. Two things are not, and end the reading of a program:
NoAnswer, because it hangs, is still starting or has ended, and NotAllowed, because the person has not given the permission.
Places are points of the screen from the upper left corner, as in windows.py. Every call is a message to the other program, so
the number of calls is what costs time: ask for several things at once.

The names of attributes are written out as text here. They are the values of the constants in AXAttributeConstants.h; the
question that searches a page (AXUIElementsForSearchPredicate) is only in AppKit's NSAccessibilityConstants.h, since macOS 26.
"""
from __future__ import annotations

import math
from functools import lru_cache
from typing import Any, Iterable, Sequence

import HIServices as HI
import objc
from Foundation import NSArray, NSDictionary, NSNull, NSNumber, NSString

El = Any                        # an AXUIElement; equal ones stand for the same thing, and they can be keys of a dict
OK, CANNOT_COMPLETE, UNSUPPORTED, API_DISABLED = 0, -25204, -25205, -25211        # AXError.h
POINT, SIZE, RECT, RANGE = 1, 2, 3, 4           # AXValueType; 5 is an error in place of a value


class NoAnswer(Exception):
    """The program does not answer. Asking it more only costs time."""


class NotAllowed(Exception):
    """macOS does not let us look into this program."""


def patience(seconds: float) -> None:
    """How long any call of this process waits for an answer. Without this it is six seconds."""
    HI.AXUIElementSetMessagingTimeout(everything(), max(0.01, seconds))


@lru_cache(1)
def everything() -> El:
    """The element that stands for the whole system."""
    return HI.AXUIElementCreateSystemWide()


def app(pid: int) -> El:
    return HI.AXUIElementCreateApplication(pid)


def pid_of(el: El) -> int:
    err, pid = HI.AXUIElementGetPid(el, None)
    return pid if err == OK else 0


# ------------------------------------------------------------------ asking


def _checked(err: int) -> bool:
    if err == CANNOT_COMPLETE:
        raise NoAnswer
    if err == API_DISABLED:
        raise NotAllowed
    return err == OK


def get(el: El, name: str) -> Any:
    err, value = HI.AXUIElementCopyAttributeValue(el, name, None)
    return plain(value) if _checked(err) else None


@lru_cache(64)
def _native(names: tuple[str, ...]) -> Any:
    """The same list made of macOS's own strings. Python's would be translated letter by letter at every one of our calls."""
    return NSArray.arrayWithArray_([NSString.stringWithString_(n) for n in names])


def several(el: El, names: Sequence[str]) -> dict[str, Any]:
    """In one message. Empty when the element is gone."""
    err, values = HI.AXUIElementCopyMultipleAttributeValues(el, _native(tuple(names)), 0, None)
    if not _checked(err) or values is None:
        return {}
    return {name: v for name, value in zip(names, values) if (v := plain(value)) is not None}


def some(el: El, name: str, first: int, most: int) -> list[Any] | None:
    """A part of a list, such as the children 0 to 149. A long table would take seconds to hand out all of its rows. None when
    the element does not know such a list; an empty one is also reported as an error, but as another one."""
    err, values = HI.AXUIElementCopyAttributeValues(el, name, first, most, None)
    if err == UNSUPPORTED:
        return None
    return [v for value in values or () if (v := plain(value)) is not None] if _checked(err) else []


def settable(el: El, name: str) -> bool:
    err, yes = HI.AXUIElementIsAttributeSettable(el, name, None)
    return _checked(err) and bool(yes)


def ask(el: El, name: str, about: Any) -> Any:
    """An attribute that is a question with a parameter."""
    err, value = HI.AXUIElementCopyParameterizedAttributeValue(el, name, about, None)
    return plain(value) if _checked(err) else None


def letters(el: El, start: int, length: int) -> str:
    """A part of a text, so that a terminal need not send everything that has ever run through it. It has to lie within the text, so ask
    for AXNumberOfCharacters first: beyond the end Ghostty gives nothing, and Chrome's address bar (159) runs into an exception."""
    about = HI.AXValueCreate(RANGE, (max(0, start), length))
    return str(ask(el, "AXStringForRange", about) or "") if length > 0 else ""


def search(page: El, keys: Iterable[str], most: int, start: El | None = None) -> list[El] | None:
    """What a web page has of these kinds, in one message. None when this browser cannot be asked so.

    Chrome and Safari leave out what is scrolled away (AXVisibleOnly). Firefox does not know that word: it gives the first
    `most` of each kind counted from `start`, one kind after the other. The words of the question are written out here as Firefox does;
    Chrome and Safari compare them with AppKit's constants (NSAccessibilitySearchIdentifiersKey is "AXSearchKey"), and VoiceOver's one
    question serves all three."""
    question = {"AXSearchKey": _native(tuple(keys)), "AXDirection": "AXDirectionNext", "AXImmediateDescendantsOnly": False,
                "AXResultsLimit": NSNumber.numberWithInt_(most), "AXVisibleOnly": True}
    if start is not None:
        question["AXStartElement"] = start
    # Made of macOS's own objects, because it is taken apart by its C code and travels to another process.
    err, found = HI.AXUIElementCopyParameterizedAttributeValue(page, "AXUIElementsForSearchPredicate",
                                                               NSDictionary.dictionaryWithDictionary_(question), None)
    return list(found or ()) if _checked(err) else None


def at(within: El, x: float, y: float) -> El | None:
    """The innermost thing at a point of one program (`app`), or of whatever is on top there (`everything`). Nothing else than these two
    may be asked, no window and no page either (AXUIElement.h; Hammerspoon refuses it)."""
    err, el = HI.AXUIElementCopyElementAtPosition(within, x, y, None)
    return el if _checked(err) else None


# ------------------------------------------------------------------ acting


def put(el: El, name: str, value: Any) -> bool:
    return _checked(HI.AXUIElementSetAttributeValue(el, name, value))


def act(el: El, action: str) -> bool:
    """AXPress, AXRaise, ... A program that opens a question while it does this answers only when that is closed, so a call that
    came to no end has probably worked."""
    err = HI.AXUIElementPerformAction(el, action)
    return err == CANNOT_COMPLETE or _checked(err)


# ------------------------------------------------------------------ windows


@lru_cache(1)
def _number_of() -> Any:
    """The one call that tells which window of the window server an element is. Apple does not document it; every window tool
    uses it. None when it is gone some day."""
    found: dict[str, Any] = {}
    bundle = objc.loadBundle("ApplicationServices", {}, bundle_path="/System/Library/Frameworks/ApplicationServices.framework",
                             scan_classes=False)
    objc.loadBundleFunctions(bundle, found, [("_AXUIElementGetWindow", b"i^{__AXUIElement=}o^I")])      # skips what is not there
    return found.get("_AXUIElementGetWindow")


def number(window: El) -> int:
    """The number that windows.py knows a window by, 0 when macOS does not tell."""
    if ask_number := _number_of():
        err, value = ask_number(window, None)
        return int(value) if err == OK else 0
    return 0


def window(program: El, xid: int, rect: Sequence[float] | None = None) -> El | None:
    """The element of a window with this number. `rect` helps when macOS does not tell the numbers any more."""
    first = [w for name in ("AXFocusedWindow", "AXMainWindow") if (w := get(program, name)) is not None]
    for w in first:
        if number(w) == xid:
            return w
    for w in (rest := some(program, "AXWindows", 0, 100) or []):
        if number(w) == xid:
            return w
    if rect:
        for w in (*first, *rest):
            now = several(w, ("AXPosition", "AXSize"))
            if len(now) == 2 and all(abs(a - b) < 3 for a, b in zip((*now["AXPosition"], *now["AXSize"]), rect)):
                return w
    return None


# ------------------------------------------------------------------ values


def plain(v: Any) -> Any:
    """What macOS hands out as Python knows it: places as tuples of numbers, and None for everything that is no value."""
    if isinstance(v, (str, bool, int, float)):
        return v
    if v is None or isinstance(v, NSNull):
        return None
    if isinstance(v, HI.AXValueRef):
        kind = HI.AXValueGetType(v)
        if kind not in (POINT, SIZE, RECT, RANGE):
            return None                         # an error in place of a value
        ok, value = HI.AXValueGetValue(v, kind, None)
        if not ok:
            return None
        numbers = (*value[0], *value[1]) if kind == RECT else tuple(value)
        return numbers if all(math.isfinite(n) for n in numbers) else None
    if isinstance(v, NSArray):
        return [p for x in v if (p := plain(x)) is not None]
    return v
