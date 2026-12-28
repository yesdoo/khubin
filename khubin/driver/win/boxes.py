"""Which way text goes into a window, and what stands in a text box of Windows afterwards.

    keys         the screen of another computer: only real keys get through
    paste        the text box of Windows 11 Notepad: it garbles characters that come without a key, sometimes even slow ones
    characters   programs in which such characters have been seen to arrive, and Windows' old text boxes
    careful      everything else, above all WinUI and UWP programs: the same characters, never more than one in 15 ms

Windows' own text boxes, that of Notepad is one, can be asked for their caret and their text. Nothing else can, not this way.
"""
from __future__ import annotations

import ctypes as C
import re
from typing import NamedTuple

from .api import DWORD, EM_GETPASSWORDCHAR, EM_GETSEL, EM_SETSEL, SMTO_ABORTIFHUNG, ULONG_PTR, WM_GETTEXT, WM_GETTEXTLENGTH, user32
from .windows import class_of, parts_of

# Programs that show the screen of another machine and pass on scan codes. The first row is KeePass' list, kept for years; the
# second is our guess.
FAR = re.compile(r"(mstsc|msrdc|virtualbox(vm)?|vpxclient|vmware(-vmx|-authd|-unity-helper|-view)?|vmplayer|vmrc|dwrcc|kaseyaliveconnect|"
                 r"msrdcw|vmconnect|anydesk|teamviewer|rustdesk|parsecd)(\.exe)?$", re.I)
NOTEPAD = "RichEditD2DPT"       # the part of Notepad of Windows 11 that has the keyboard
INPUT_SITE = "Windows.UI.Input.InputSite"
BOX = re.compile(r"(^|\.)T?(rich)?edit", re.I)          # Edit, RICHEDIT50W, RichEditD2DPT, WindowsForms10.EDIT.app.0..., TEdit
# Whole windows in which text has arrived without a mistake at every speed on real machines: Chrome, Edge and what is built on them, Firefox, Windows
# Terminal and the old console. tests/real/win/driver.py is the place to try others.
PROVEN = re.compile(r"Chrome_WidgetWin_\d+|MozillaWindowClass|CASCADIA_HOSTING_WINDOW_CLASS|ConsoleWindowClass")
SLICE = 50                      # ms for one answer
READING = 1000                  # ms for the whole text
MOST = 1_000_000                # units of 16 bits; a longer document is not read


def is_new_kind(box: int) -> bool:
    """A program that gets its keys in the new way of Windows 11 (WinUI), behind the back of its windows."""
    return class_of(box).startswith((NOTEPAD, INPUT_SITE))


def has_caret(box: int) -> bool:
    """caret() answers here, now or when the program has time for it."""
    return bool(BOX.search(class_of(box)))


def waking(window: int, box: int) -> bool:
    """Notepad of Windows 11 shows itself some time before its text box is there, has the keyboard and answers."""
    kind = class_of(box)
    if kind == NOTEPAD:
        return caret(box) is None
    if class_of(window) != "Notepad":
        return False
    return box == window or kind.startswith(INPUT_SITE) and not any(class_of(h) == NOTEPAD for h in parts_of(window))


class Caret(NamedTuple):
    """What is marked, in units of 16 bits; twice the same when nothing is."""
    start: int
    stop: int


def way(program: str, window: int, box: int) -> str:
    """program: the name of the .exe. window: the one in front. box: the part of it that has the keyboard."""
    if FAR.match(program):
        return "keys"
    kind = class_of(box)
    if kind == NOTEPAD:
        return "paste"
    return "characters" if BOX.search(kind) or PROVEN.fullmatch(class_of(window)) else "careful"


def _ask(box: int, message: int, w: int = 0, l: int = 0, ms: int = SLICE) -> int | None:
    answer = ULONG_PTR()
    return answer.value if user32.SendMessageTimeoutW(box, message, w, l, SMTO_ABORTIFHUNG, ms, C.byref(answer)) else None


def caret(box: int) -> Caret | None:
    """None: it is none of Windows' text boxes, or it does not answer."""
    start, stop = DWORD(), DWORD()
    if not has_caret(box) or _ask(box, EM_GETSEL, C.addressof(start), C.addressof(stop)) is None:
        return None
    return Caret(start.value, stop.value)


def mark(box: int, start: int, stop: int) -> None:
    _ask(box, EM_SETSEL, start, stop)


def counted(text: str) -> str:
    """Counted as Windows counts: an emoji is two. Line ends as rich text has them."""
    raw = text.replace("\r\n", "\r").replace("\n", "\r").encode("utf-16-le", "surrogatepass")
    return "".join(map(chr, memoryview(raw).cast("H")))


def written(box: int, since: Caret, text: str) -> tuple[bool | None, str]:
    """Does `text` stand between the place where the caret was and where it is now, and what stands there? None: nobody can tell. Nothing but
    this piece is handed on. A password is never read."""
    now = caret(box)
    if now is None or now.start < since.start or _ask(box, EM_GETPASSWORDCHAR) != 0:
        return None, ""
    length = _ask(box, WM_GETTEXTLENGTH, ms=READING)
    if length is None or length > MOST:
        return None, ""
    room = (C.c_uint16 * (length + 1))()
    n = _ask(box, WM_GETTEXT, len(room), C.addressof(room), READING)
    if n is None:
        return None, ""
    whole, wanted, there = "".join(map(chr, room[:n])), counted(text), ""
    # A rich text box counts a line end as one and hands it out as two; the old one counts two
    for told in (whole.replace("\r\n", "\r"), whole):
        there = told[since.start:now.start].replace("\r\n", "\r")
        if there == wanted:
            return True, there
    return False, there
