"""Has what we have typed arrived in the field that was clicked? Its program is asked by accessibility: that takes 1 to 5 ms before the text, and afterwards
as long as the program needs to show it, mostly less than 30 ms (Safari, Chrome, TextEdit and System Settings on macOS 15.8).

It is only asked about a field that we have just clicked and where the mouse still is: a browser that is starting must get its address at once. Editors that
draw their text themselves, such as Ace, have the keyboard in a hidden one somewhere else, and that need not say what was written. A field that has once shown
nothing is not believed the next time, until it does show something.

A page that is still busy hands on a click late, and the keys would go to whatever had the keyboard before. So the first letter waits for the field.
"""
from __future__ import annotations

import time
import unicodedata
from typing import Any, NamedTuple

import objc

from ..stop import Refused, Stop
from ..system import inside
from . import a11y_api as ax
from . import quartz

KINDS = {"AXTextField", "AXTextArea", "AXComboBox", "AXIncrementor"}        # the last: a number on a page in Chrome
WAKES = 1.5                     # seconds that a clicked field may take to get the keyboard
ARRIVES = 1.5                   # seconds until the text must stand there
LOOK = 0.01                     # between two looks
SMALLEST = 20, 8                # points; the hidden ones have 1 or 2
SAFARIS = "WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD"
CLIMB = 3                       # Safari finds a part of the field below the mouse


class Field(NamedTuple):
    el: Any
    start: int                  # where the caret is, in units of 16 bits
    marked: int                 # and how much is marked behind it: that is written over
    count: int


class Before(NamedTuple):
    """What had the keyboard before the first letter."""
    program: Any
    field: Field


_silent: set[Any] = set()       # fields that have shown nothing of what was written


def _box(el: Any) -> tuple[float, float, float, float] | None:
    s = ax.several(el, ("AXPosition", "AXSize"))
    return (*s["AXPosition"], *s["AXSize"]) if len(s) == 2 else None


def _read(el: Any) -> Field | None:
    s = ax.several(el, ("AXRole", "AXSubrole", "AXSelectedTextRange", "AXNumberOfCharacters", "AXPosition", "AXSize"))
    if s.get("AXRole") not in KINDS or s.get("AXSubrole") == "AXSecureTextField" or not {"AXSelectedTextRange", "AXNumberOfCharacters", "AXPosition", "AXSize"} <= {*s}:
        return None
    box, (start, marked), count = (*s["AXPosition"], *s["AXSize"]), s["AXSelectedTextRange"], int(s["AXNumberOfCharacters"])
    if not inside(box, *quartz.pointer()) or box[2] < SMALLEST[0] or box[3] < SMALLEST[1] or start + marked > count:
        return None
    return Field(el, start, marked, count)


def _clicked(program: Any, has_keys: Any) -> bool:
    """Is the mouse in a field to write in, and something else has the keyboard?"""
    el = ax.at(program, *quartz.pointer())
    for _ in range(CLIMB):
        if el is None or el == has_keys:
            return False
        if ax.get(el, "AXRole") in KINDS:
            break
        el = ax.get(el, "AXParent")
    else:
        return False
    if not ax.settable(el, "AXValue"):
        return False
    if has_keys is None or ax.get(has_keys, "AXRole") == "AXWebArea":
        return True
    a, b = _box(el), _box(has_keys)                     # one may be a part of the other: Chrome calls the inside of some editors a group
    return bool(a and b) and not (a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3])


def ready(pid: int, stop: Stop, generation: int) -> Before | None:
    """Only right after a click of ours. Waits until the field that was clicked has the keyboard, and refuses when it does not get it: the text would go into
    another one. None: nobody can tell whether it arrives."""
    until = time.monotonic() + WAKES
    while True:
        elsewhere = False
        with objc.autorelease_pool():
            try:
                program = ax.app(pid)
                el = ax.get(program, "AXFocusedUIElement")
                field = _read(el) if el is not None else None
                if field or not _clicked(program, el):
                    return field and Before(program, field)
                elsewhere = el is not None              # some programs do not say what has the keyboard
            except ax.NotAllowed:
                return None
            except ax.NoAnswer:                         # it is busy, and works off the click before the keys
                pass
        if time.monotonic() > until:
            break
        stop.wait(LOOK, generation)
    if elsewhere:
        raise Refused("garbled", "nothing was typed or pressed, because the field that was clicked has not got the keyboard: "
                                 "look what is in the way, then click it again or go there with tab")
    return None


def address_ends(pid: int) -> bool:
    """Is the caret in Safari's address bar, with nothing behind it but what Safari has proposed?"""
    with objc.autorelease_pool():
        try:
            el = ax.get(ax.app(pid), "AXFocusedUIElement")
            s = ax.several(el, ("AXIdentifier", "AXSelectedTextRange", "AXNumberOfCharacters")) if el is not None else {}
        except (ax.NoAnswer, ax.NotAllowed):
            return False
    return s.get("AXIdentifier") == SAFARIS and sum(s.get("AXSelectedTextRange") or (-1,)) == s.get("AXNumberOfCharacters")


def look(text: str, before: Before, stop: Stop, generation: int) -> None:
    """Raises "garbled" when the text does not stand there. What it says goes to the AI."""
    if "\n" in text or not text.strip():
        return                                          # after a new line it may have been sent, and the field is empty again
    text, *more = text.split("\t")
    if not text:
        return
    field = before.field.el
    until, there, most = time.monotonic() + (0 if field in _silent else ARRIVES), None, 0
    while True:
        with objc.autorelease_pool():
            try:
                there = _written(text, before, bool(more))
                if len(there or "") > most:             # a long text is on its way
                    until, most = time.monotonic() + ARRIVES, len(there)
                if there is None or there and stands(text, there):
                    _silent.discard(field)
                    return
            except ax.NotAllowed:
                return
            except ax.NoAnswer:                         # it is busy
                there = None
        if time.monotonic() > until:
            break
        stop.wait(LOOK, generation)
    if there is None or field in _silent:
        return
    if there:
        raise Refused("garbled", f"the program has made something else of the text: {there[:60]!r} stands there instead of {text[:60]!r}. "
                                 "Look, and correct it before you go on")
    _silent.add(field)
    raise Refused("garbled", "the text does not stand in the field, or not yet: look before you go on or type it again")


def _written(text: str, before: Before, left: bool) -> str | None:
    """What has come into the field since. None: nobody can tell. left: with a tab."""
    was = before.field
    if not left and ax.get(before.program, "AXFocusedUIElement") != was.el:
        return None                                     # such as a code, with a field for every digit
    if (now := _read(was.el)) is None:
        return None
    new = ax.letters(was.el, was.start, now.count - was.count + was.marked)
    if not stands(text, new):                           # a cmd+a just before may not have been seen yet: then this is what the caret stands behind
        first = max(0, now.start - 2 * len(text) - 8)
        behind = ax.letters(was.el, first, now.start - first)
        if stands(text, behind):
            return behind
    return new


def stands(text: str, there: str) -> bool:
    """All its letters and digits in their order. What is between them may differ: a program makes 081-234-5678 of a number, and puts other quotation marks."""
    def letters(of: str) -> list[str]:
        return [c for c in unicodedata.normalize("NFKC", of).casefold() if unicodedata.category(c)[0] in "LMN"]
    rest = iter(letters(there))
    return all(c in rest for c in letters(text))
