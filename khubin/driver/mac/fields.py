"""Has what we have typed arrived in the field that was clicked? Its program is asked by accessibility: that takes 1 to 5 ms before the text, and afterwards
as long as the program needs to show it, mostly less than 30 ms (Safari, Chrome, TextEdit and System Settings on macOS 15.8).

It is only asked about a field in which the mouse is. Editors that draw their text themselves, as in Visual Studio Code or Google Docs, have the keyboard in a
hidden one somewhere else, and that never says what was written. A field that has once shown nothing is not believed the next time, until it does show something.

A page that is still busy hands on a click late, and the keys would go to whatever had the keyboard before. So the first letter waits for the field.
"""
from __future__ import annotations

import time
import unicodedata
from typing import Any, Callable, NamedTuple

import objc

from ..stop import Refused, Stop
from . import a11y_api as ax
from . import quartz

KINDS = {"AXTextField", "AXTextArea", "AXComboBox", "AXIncrementor"}        # the last: a number on a page in Chrome
WAKES = 1.5                     # seconds that a clicked field may take to get the keyboard
ARRIVES = 1.5                   # seconds until the text must stand there
LOOK = 0.01                     # between two looks
SMALLEST = 20, 8                # points; the hidden ones have 1 or 2
CLIMB = 3                       # Safari finds a part of the field below the mouse


class Field(NamedTuple):
    el: Any
    start: int                  # where the caret is, in units of 16 bits
    marked: int                 # and how much is marked behind it: that is written over
    count: int


class Before:
    """What had the keyboard before the first letter."""

    def __init__(self, pid: int):
        self.pid, self.program = pid, ax.app(pid)
        self.field: Field | None = None
        self.instead: Any = None        # what has the keyboard, the page as a whole for instance, although a field was clicked


_silent: set[Any] = set()       # fields that have shown nothing of what was written


def _read(el: Any) -> Field | None:
    s = ax.several(el, ("AXRole", "AXSubrole", "AXSelectedTextRange", "AXNumberOfCharacters", "AXPosition", "AXSize"))
    if s.get("AXRole") not in KINDS or s.get("AXSubrole") == "AXSecureTextField" or not {"AXSelectedTextRange", "AXNumberOfCharacters", "AXPosition", "AXSize"} <= {*s}:
        return None
    (x, y), (w, h), (start, marked), count = s["AXPosition"], s["AXSize"], s["AXSelectedTextRange"], int(s["AXNumberOfCharacters"])
    px, py = quartz.pointer()
    if not (x <= px < x + w and y <= py < y + h) or w < SMALLEST[0] or h < SMALLEST[1] or start + marked > count:
        return None
    return Field(el, start, marked, count)


def _mouse_in_field(program: Any) -> bool:
    el = ax.at(program, *quartz.pointer())
    for _ in range(CLIMB):
        if el is None:
            break
        if ax.get(el, "AXRole") in KINDS:
            return ax.settable(el, "AXValue")
        el = ax.get(el, "AXParent")
    return False


def ready(pid: int, clicked: bool, stop: Stop, generation: int) -> Before | None:
    """Waits until the field that was clicked has the keyboard. None: nobody can tell anything here. clicked: not when a key has been pressed since, such
    as tab, for then something else may well have the keyboard."""
    until = time.monotonic() + WAKES
    while True:
        before = None
        with objc.autorelease_pool():
            try:
                before = Before(pid)
                el = ax.get(before.program, "AXFocusedUIElement")
                role = ax.get(el, "AXRole") if el is not None else None
                if role in KINDS or not clicked or not _mouse_in_field(before.program):
                    before.field = _read(el) if role in KINDS else None
                    return before
                before.instead = el
            except ax.NotAllowed:
                return None
            except ax.NoAnswer:                         # it is busy, and works off the click before the keys
                before = None
        if time.monotonic() > until:
            return before
        stop.wait(LOOK, generation)


def look(text: str, before: Before, stop: Stop, generation: int) -> None:
    """Raises "garbled" when the text does not stand there. What it says goes to the AI."""
    if "\n" in text or not text.strip() or before.field is None and before.instead is None:
        return                                          # after a new line it may have been sent, and the field is empty again
    field = before.field.el if before.field else None
    until, there, most = time.monotonic() + (0 if field in _silent else ARRIVES), None, 0
    while True:
        with objc.autorelease_pool():
            try:
                there = _written(text, before)
                if len(there or "") > most:             # a long text is on its way
                    until, most = time.monotonic() + ARRIVES, len(there)
                if there is None or there and stands(text.split("\t")[0], there):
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
    if field is not None:
        _silent.add(field)
    raise Refused("garbled", "the text does not stand in the field, or not yet: look before you go on or type it again")


def _written(text: str, before: Before) -> str | None:
    """What has come into the field since. None: nobody can tell."""
    el = ax.get(before.program, "AXFocusedUIElement")
    if was := before.field:
        if el != was.el and "\t" not in text:
            return None                                 # such as a code, with a field for every digit
        now = _read(was.el)
        return now and ax.letters(was.el, was.start, now.count - was.count + was.marked)
    now = _read(el) if el is not None else None
    if now:                                             # it has come late
        return ax.letters(el, 0, now.count)
    return "" if el is not None and el == before.instead else None


def stands(text: str, there: str) -> bool:
    """All its letters and digits in their order. What is between them may differ: a program makes 081-234-5678 of a number, and puts other quotation marks."""
    def letters(of: str) -> list[str]:
        return [c for c in unicodedata.normalize("NFKC", of).casefold() if unicodedata.category(c)[0] in "LMN"]
    rest = iter(letters(there))
    return all(c in rest for c in letters(text))
