"""The second way for text: over the clipboard, whose content is given back afterwards.

Not the first way, because it fails quietly: Ctrl+V is no paste in many terminals and in vi, Teams makes one line of several,
Windows Terminal asks before it takes several lines, and somebody may be about to paste something of their own.

What is on the clipboard is copied as bytes. What cannot be copied so (drawings of the system, objects of a program that is
asked for them only when somebody pastes) makes us leave the clipboard alone.
"""
from __future__ import annotations

import ctypes as C
import time
from contextlib import contextmanager
from typing import Iterator

from .api import CF_UNICODETEXT, GMEM_MOVEABLE, kernel32, user32

TRIES, PAUSE = 20, 0.01         # another program may have it open at this moment
MOST = 32 * 1024 * 1024         # bytes; more takes too long
SLOW = 0.3                      # seconds. A program that has only promised its content makes it when we ask
READ_BY_THEN = 0.4              # seconds after Ctrl+V; nobody tells when a program has read the clipboard
SECRET = "ExcludeClipboardContentFromMonitorProcessing"         # keeps it out of the history (Win+V) and off the person's other devices
MADE_BY_WINDOWS = {1, 7, 16, 17}        # CF_TEXT, CF_OEMTEXT, CF_LOCALE, CF_DIBV5: come back by themselves with CF_UNICODETEXT and CF_DIB
NO_BYTES = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}        # CF_BITMAP, CF_METAFILEPICT, CF_PALETTE, CF_ENHMETAFILE, CF_OWNERDISPLAY, CF_DSP...
DIB = 8                                                 # a CF_BITMAP is made again from this


class Unwilling(Exception):
    """The clipboard cannot be borrowed now. Type the text instead."""


def _open(window: int) -> None:
    for _ in range(TRIES):
        if user32.OpenClipboard(window):
            return
        time.sleep(PAUSE)
    raise Unwilling("another program keeps the clipboard open")


def _formats() -> list[int]:
    found, f = [], 0
    while f := user32.EnumClipboardFormats(f):
        found.append(f)
    return found


def _name(f: int) -> str:
    text = C.create_unicode_buffer(100)
    return text.value if f >= 0xC000 and user32.GetClipboardFormatNameW(f, text, len(text)) else ""


def _save(window: int) -> list[tuple[int, bytes]]:
    _open(window)
    try:
        begun, size, kept, there = time.monotonic(), 0, [], _formats()
        for f in there:
            if f in MADE_BY_WINDOWS and (CF_UNICODETEXT in there or DIB in there) or f == 2 and DIB in there or _name(f) in ("DataObject", "Ole Private Data"):
                continue
            if f in NO_BYTES or 0x200 <= f <= 0x3FF:
                raise Unwilling(f"format {f} cannot be copied")
            handle = user32.GetClipboardData(f)
            data = kernel32.GlobalLock(handle) if handle else None
            if not data:
                kept.append((f, b""))                           # some say all they have to say by being there
                continue
            try:
                size += (n := kernel32.GlobalSize(handle))
                if size > MOST or time.monotonic() - begun > SLOW:
                    raise Unwilling("there is too much on it")
                kept.append((f, C.string_at(data, n)))
            finally:
                kernel32.GlobalUnlock(handle)
        return kept
    finally:
        user32.CloseClipboard()


def _put(window: int, items: list[tuple[int, bytes]]) -> int:
    """Returns the number that Windows has given to this content."""
    _open(window)
    try:
        user32.EmptyClipboard()
        for f, data in [*items, (user32.RegisterClipboardFormatW(SECRET), b"\0")]:
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(data)))
            C.memmove(kernel32.GlobalLock(handle), data, len(data))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(f, handle):          # else it belongs to Windows from now on
                kernel32.GlobalFree(handle)
    finally:
        user32.CloseClipboard()
    return user32.GetClipboardSequenceNumber()                  # only now: closing it may count as a change


@contextmanager
def lent(text: str, window: int) -> Iterator[None]:
    """For the length of the block `text` is on the clipboard: press Ctrl+V in it. `window`: one of ours, whose thread takes
    messages (the watcher's), because Windows asks the owner of the clipboard now and then."""
    before = _save(window)
    ours = _put(window, [(CF_UNICODETEXT, (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le"))])
    try:
        yield
        time.sleep(READ_BY_THEN)
    finally:
        if user32.GetClipboardSequenceNumber() == ours:         # else the person has copied something meanwhile: that stays
            try:
                _put(window, before)
            except Unwilling:
                pass
