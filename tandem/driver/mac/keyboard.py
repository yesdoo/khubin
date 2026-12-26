"""Typing and pressing keys. The same calls as the class for X11 (tandem/driver/keyboard.py).

Text does not go through the keys at all: a stroke carries its own characters. So Thai, emoji and everything else work whatever keyboard
is chosen, an input method for Chinese or Japanese does not turn our Latin letters into something else, and nobody's keyboard has to be
switched. New lines and tabs are the exception: they must be the real keys, or the address bar of Chrome does not go anywhere.

Unlike on X11 a modifier that the person holds changes nothing: every event says itself what is held.
"""
from __future__ import annotations

import time
import unicodedata
from contextlib import contextmanager
from typing import Callable, Iterator, NamedTuple, Sequence

from ..keys import Combo
from ..stop import Refused, Stop
from . import carbon, quartz
from .keymap import MEDIA, MODIFIERS, NAMED, OWN, RETURN, TAB, Layout, Stroke

MOST = 16                       # UTF-16 units in one stroke. From the 21st on macOS cuts them off, without a word
GAP = 0.008                     # between the strokes of a shortcut; closer together some programs miss that a key went up
LET_GO, BEGUN = 0.25, 2.0       # how long to wait for a modifier that the person holds: any, and one that they have just pressed
REPEAT_AFTER, REPEAT = 0.4, 0.033       # a key that is held: only real keyboards repeat by themselves
ECHO = 0.25                     # until our own keys have come back through the watcher's tap


class Pace(NamedTuple):
    units: int                  # at most so many UTF-16 units in one stroke
    pause: float                # seconds from one stroke to the next


PACES = {"slow": Pace(1, 0.022), "normal": Pace(8, 0.010), "fast": Pace(MOST, 0.006)}


def clusters(text: str) -> Iterator[str]:
    """What a person takes for one character: a Thai consonant with its vowel and tone mark, a flag, a family of four."""
    out, flags = "", 0
    for ch in text:
        n = ord(ch)
        flag = 0x1F1E6 <= n <= 0x1F1FF
        joins = out and (unicodedata.category(ch) in ("Mn", "Me", "Mc") or ch in "‍ำຳ" or 0x1F3FB <= n <= 0x1F3FF or 0xE0020 <= n <= 0xE007F
                         or out[-1] == "‍" or flag and flags % 2 == 1)
        if joins:
            out += ch
        else:
            if out:
                yield out
            out, flags = ch, 0
        flags = flags + 1 if flag else 0
    if out:
        yield out


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def strokes(text: str, most: int) -> Iterator[str | int]:
    """The text cut into strokes: pieces of at most `most` units, or key codes for new lines and tabs. No character is cut in two."""
    piece = ""
    for c in clusters(text.replace("\r\n", "\n")):
        key = {"\n": RETURN, "\r": RETURN, "\t": TAB}.get(c)
        if key is None and (len(c) == 1 and unicodedata.category(c) == "Cc"):
            continue                                    # other control characters: no key types them
        if piece and (key is not None or units(piece + c) > max(most, 1)):
            yield piece
            piece = ""
        if key is not None:
            yield key
        elif units(c) <= MOST:
            piece += c
        else:                                           # a very long one goes in several pieces, but no surrogate pair is torn apart
            for ch in c:
                if units(piece + ch) > MOST:
                    yield piece
                    piece = ""
                piece += ch
    if piece:
        yield piece


class Keyboard:
    def __init__(self, hands: quartz.Hands, stop: Stop, layout: Layout, modifier_at: Callable[[], float], hidden: Callable[[], bool]):
        """modifier_at: when the person last pressed Cmd, Ctrl or the like. hidden: their keys cannot be seen at this moment, see watch.py."""
        self._hands, self._stop, self._layout, self._modifier_at, self._hidden = hands, stop, layout, modifier_at, hidden
        self._down: list[tuple[int, int]] = []          # (key code, flags once it is up again), in the order in which they went down
        self._stuck = 0                                 # modifiers that somebody left hanging, such as a remote desktop
        self.ours: tuple[int, int] | None = None        # our own shortcut (key code, flags): the AI must not press it

    # ---- text

    def type(self, text: str, speed: str, generation: int, same_place: Callable[[], None], check: Callable[[], None] | None = None) -> None:
        """`same_place` and `check` are asked before every stroke and raise when the keyboard has gone elsewhere."""
        pace, due = PACES[speed], time.monotonic()
        self.free(generation)
        for stroke in strokes(text, pace.units):
            self._stop.wait(due - time.monotonic(), generation)
            self._visible()
            same_place()
            if check:
                check()
            self._stop.check(generation)
            if isinstance(stroke, int):
                self._tap(stroke, 0)
            else:
                self._hands.text(stroke)
            due = max(due + pace.pause, time.monotonic() + pace.pause / 2)
        self._came_back()

    def _visible(self) -> None:
        if self._hidden():
            raise Refused("secure", "a program hides the keyboard, so nobody could stop us by pressing a key")

    def _came_back(self) -> None:
        """Only now has the window server passed on everything. While the keyboard is hidden our own keys do not come back either."""
        if not carbon.secure_input() and not self._hands.echo.wait("key", ECHO):
            raise Refused("blind", "macOS has thrown the keys away, or the watcher does not see anything any more")

    # ---- combinations

    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None:
        """Press and let go of one combination."""
        if combo.key in MEDIA:
            self._stop.check(generation)
            self._hands.media(MEDIA[combo.key])
            return
        with self.hold(combo, generation, check=check):
            self._stop.wait(GAP, generation)
        self._came_back()

    @contextmanager
    def hold(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> Iterator[None]:
        """Keep a combination down for the length of the block."""
        self.free(generation)
        self._visible()
        mods, stroke = self._resolve(combo)
        if check:
            check()
        self._stop.check(generation)
        if stroke is None and combo.key not in MODIFIERS:       # a character that no key types: it can only be written
            self._hands.text(combo.key)
            yield
            return
        try:
            for name in mods:
                self._down_mod(name, generation)
            if stroke:
                self._hands.key(stroke.code, True, self._hands.flags, OWN.get(stroke.code, 0))
                self._down.append((stroke.code, self._hands.flags))
            yield
        finally:
            self.release()

    def hold_for(self, combo: Combo, seconds: float, generation: int, check: Callable[[], None] | None = None) -> None:
        """The key stays down for a while, and repeats like one that a finger rests on."""
        with self.hold(combo, generation, check):
            until, code = time.monotonic() + seconds, self._down[-1][0] if self._down else None
            self._stop.wait(min(seconds, REPEAT_AFTER), generation)
            while (left := until - time.monotonic()) > 0:
                if code is not None and code not in {c for c, _, _ in MODIFIERS.values()}:
                    self._hands.key(code, True, self._hands.flags, OWN.get(code, 0), repeat=True)
                self._stop.wait(min(left, REPEAT), generation)

    @contextmanager
    def modifiers(self, names: Sequence[str], generation: int) -> Iterator[None]:
        """Hold Cmd, Shift and the like around a click. The mouse events carry the flags as well: some programs ask for the one, some for the other."""
        try:
            for name in names:
                self._down_mod(name, generation)
            yield
        finally:
            self.release()

    def _resolve(self, combo: Combo) -> tuple[list[str], Stroke | None]:
        mods = list(dict.fromkeys(combo.mods))
        if unknown := [m for m in mods if m not in MODIFIERS]:
            raise Refused("bad", f"unknown modifier: {unknown[0]}")
        if combo.key in MODIFIERS:                      # nothing but modifiers
            return [*mods, combo.key], None
        if combo.key in NAMED:
            stroke = Stroke(NAMED[combo.key])
        elif len(combo.key) == 1:
            stroke = self._layout.find(combo.key, tuple(mods))
        else:
            raise Refused("bad", f"this key does not exist on a Mac: {combo.key}")
        if stroke and stroke.shift and not {"Shift_L", "Shift_R"} & set(mods):
            mods.append("Shift_L")
        if stroke and self.ours == (stroke.code, sum(MODIFIERS[m][1] for m in dict.fromkeys(mods))):
            raise Refused("own_window", "that is the shortcut of Tandem itself")
        return mods, stroke

    def _down_mod(self, name: str, generation: int) -> None:
        code, flag, left = MODIFIERS[name]
        before = self._hands.flags
        if before & flag:
            return
        self._hands.flags = before | flag | left
        self._hands.key(code, True, self._hands.flags)
        self._down.append((code, before))
        self._stop.wait(GAP, generation)

    def _tap(self, code: int, flags: int) -> None:
        self._hands.key(code, True, flags, OWN.get(code, 0))
        time.sleep(0.002)
        self._hands.key(code, False, flags)

    # ---- keys that are down

    def free(self, generation: int) -> None:
        """The person holds Cmd or the like, perhaps for a shortcut: they finish it first. After that it does not matter what is held."""
        since = time.monotonic()
        while not self._down and (held := quartz.held()) != self._stuck:
            if not held or time.monotonic() >= max(since + LET_GO, self._modifier_at() + BEGUN):
                self._stuck = held
                return
            self._stop.wait(0.01, generation)

    def release(self) -> None:
        """Let go of everything we hold, the last one first."""
        while self._down:
            code, flags = self._down.pop()
            self._hands.flags = flags
            self._hands.key(code, False, flags)
            if self._down:
                time.sleep(GAP)

    def close(self) -> None:
        self.release()
        self._hands.settle()
