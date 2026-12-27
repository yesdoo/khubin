"""Typing and pressing keys on Windows.

Text goes out as characters, not as keys (KEYEVENTF_UNICODE): then the layout, Caps Lock and an input method have no say in
it, and Thai, English and emoji are all the same. Line ends and tabs are keys, because programs look for the key.

One character at a time, and the next one only when the window has fetched the last. Windows keeps the character of such a key in one single
place for each program, and hands it out when the program asks what the key means. One that has fallen behind fetches many keys at once and
then finds the same character behind all of them: Notepad of Windows 11 made 67 times "%" of 67 Thai letters at 300 a second. Sending them one
by one, as Microsoft's PowerToys does, is not enough, and others have seen Notepad fail even with a pause and with an answer awaited after each.
So Notepad gets its text over the clipboard, or posted into its text box as messages, each of which carries its own character. boxes.py decides.

Whatever way it went: where Windows can be asked what stands there now, it is asked, and text that is not the one that was sent is repaired once
or reported ("garbled"). It never passes for written.

Windows of other computers (remote desktop, virtual machines) do not pass such characters on, and games that read the keyboard
directly never see them. The former get real keys, and what the layout does not have cannot be typed there.
"""
from __future__ import annotations

import ctypes as C
import sys
import time
from contextlib import contextmanager, suppress
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING, Callable, Iterator, Sequence

from ..keys import PACES, Combo, typeable
from ..person import wait_for_modifiers
from ..stop import Refused, Stop
from . import boxes, clipboard
from .api import INPUT, SMTO_ABORTIFHUNG, ULONG_PTR, WM_CHAR, WM_NULL, error, user32
from .send import key, sender
from .strokes import MODIFIERS, NAMED, SHIFTS, WIN_OR_ALT, Stroke, mod_bits, of_character, stroke, units
from .windows import focus, front, path_of, process_of

if TYPE_CHECKING:
    from .screen import Screen

CAREFUL, ALTOGETHER = 0.015, 8.0        # seconds for a character in programs that nobody has tried, and for all of them: the core does not wait for ever
LEAST = 0.0008                  # seconds between two of them in any case: 1,200 a second have arrived in browsers, all at once have not
SURE = 16                       # after so many characters we make sure that Windows still takes them. Since Windows 11 that costs 25 ms each time
ROUNDS = 4                      # so often a window has to answer before it gets the next character, see _fetched
SLICE = 50                      # ms for one of these answers, before we look whether we may go on at all
WAKES = 3.0                     # seconds until a program that has just started has its text box
STUCK = 5.0                     # seconds without an answer. Then the program hangs
PASTES = 5.0                    # seconds for a text over the clipboard. Too early, and it would paste what was there before
MOVES = 1.0                     # seconds for the caret. One that has not moved by then does not tell us anything
SETTLE = 0.3                    # seconds until a text box must show what it has been given
TAP = 0.030                     # a combination stays down so long. Pressed and let go in one piece, Explorer ignores Alt+Left
# And with a modifier until the program has seen it. Newer ones ask whether Ctrl is held only when they get round to the letter. Notepad does so after 0.02
# to 0.7 seconds, although it answers messages meanwhile, and has written an "a". What shows that it has is the caret or another window, if anything.
TAKES, BLINDLY = 1.5, 0.3       # seconds: how long we wait for that at most, and when there is no caret or this combination does nothing to it
TIRED, RESTS = 0.2, 0.3         # a program that was so long busy with a text over the clipboard gets a moment. It has lost the next key without it
PLAIN = 0.004                   # and a single key
IN_THE_WAY = 0.012              # after we have let go of somebody's modifier, before the first key: programs take the state with the message
MASK = Stroke(0xE8, 0)          # a key that means nothing. Win or Alt that goes up without another key in between opens the menu
KEYS = {"\n": NAMED["Return"], "\t": NAMED["Tab"]}


class Keyboard:
    """See Keyboard in driver/system.py."""

    def __init__(self, screen: Screen, stop: Stop, modifier_at: Callable[[], float]) -> None:
        self._stop, self._modifier_at = stop, modifier_at
        self._down: list[Stroke] = []           # keys we hold at this moment, or could not let go of
        self._holding = 0
        self._idle: set[Combo] = set()          # combinations that have moved no caret, such as Ctrl+S

    # ---- text

    def type(self, text: str, speed: str, generation: int, window: int, same_place: Callable[[], None], check: Callable[[], None] | None = None) -> None:
        """Raises "garbled" when something else stands there afterwards. What it says goes to the AI."""
        text, box, begun = typeable(text), focus() or window, time.monotonic()
        while boxes.waking(window, box) and time.monotonic() - begun < WAKES:
            self._stop.wait(0.05, generation)
            box = focus() or window
        way = boxes.way(PureWindowsPath(path_of(process_of(window))).name, window, box)
        if way == "keys":
            for ch in {*text} - {*KEYS}:
                self._as_keys(ch)               # raises for one that cannot be typed there, before the first one goes out
        since = boxes.caret(box)
        if way == "paste" and since:
            self.free(generation)
            same_place()
            if check:
                check()
            if self._pasted(text, box, since, generation):
                return
        one = {"keys": self._key, "paste": lambda ch: self._post(box, ch)}.get(way, sender().character)
        batch, pause, _ = PACES[speed]
        if way == "careful" and speed != "slow":
            batch, pause = 1, min(CAREFUL, ALTOGETHER / max(1, len(text)) + pause / batch)
        due, tells = time.monotonic(), True
        for i in range(0, len(text), batch):
            self._stop.wait(due - time.monotonic(), generation)
            self.free(generation)
            same_place()
            for n, ch in enumerate(text[i:i + batch], 1):
                self._stop.check(generation)
                if check:
                    check()
                at = focus() or window
                before = boxes.caret(at) if tells else None
                (self._key if ch in KEYS and way != "paste" else one)(ch)
                if not before:
                    time.sleep(LEAST)
                self._fetched(at, generation)
                if before and not self._has_moved(at, before, generation):
                    tells = False               # it takes numbers only, perhaps, or is full: never mind
                if (i + n) % SURE == 0 or i + n == len(text):
                    sender().nudge()            # raw input does not show such characters, but it shows this, and then Windows has not thrown them away either
                    sender().seen()
            due = max(due + pause, time.monotonic())
        if since and focus() == box:
            self._look_again(text, box, since, generation)

    # ---- the ways of a single character

    def _key(self, ch: str) -> None:
        sender().send(*(tap(KEYS[ch]) if ch in KEYS else self._as_keys(ch)))
        sender().seen()

    @staticmethod
    def _post(box: int, ch: str) -> None:
        """The message that a key becomes in the end, put into the queue of the text box itself. No keyboard has any part in it, not for a line end either:
        a real key would overtake the letters before it."""
        for unit in units("\r" if ch == "\n" else ch):
            if not user32.PostMessageW(box, WM_CHAR, unit, 1):
                raise Refused("error", f"the text box takes no message (error {error()})")

    # ---- the clipboard, and looking at what has come of it

    def _pasted(self, text: str, box: int, since: boxes.Caret, generation: int) -> bool:
        """False when the clipboard is not to be had, so that it has to be typed."""
        def arrived() -> bool:
            now = boxes.caret(box)
            return now is not None and now != since and boxes.written(box, since, text)[0] is True
        begun = time.monotonic()
        try:
            with clipboard.lent(text, arrived, PASTES):
                self.press(Combo(("Control_L",), "v"), generation)
                self._fetched(box, generation)
        except clipboard.Unwilling as e:
            print(f"driver: no text over the clipboard: {e}", file=sys.stderr, flush=True)
            return False
        if boxes.caret(box) in (since, None):
            # It may still come: whoever typed it now would have it twice.
            raise Refused("garbled", "the program has not taken the text from the clipboard: look whether it stands there now")
        right, there = boxes.written(box, since, text)
        if right is False:
            raise garbled(text, there)
        if time.monotonic() - begun > TIRED:
            self._stop.wait(RESTS, generation)
        return True

    def _look_again(self, text: str, box: int, since: boxes.Caret, generation: int) -> None:
        """Does it stand there? A piece of one line is marked and written over once, by way of the clipboard. With a line end or a tab in it that
        could send a message a second time or fill in the wrong field, so that is only reported."""
        until = time.monotonic() + SETTLE
        while (found := boxes.written(box, since, text))[0] is False and time.monotonic() < until:
            self._stop.wait(0.02, generation)
        right, there = found
        if right is not False:
            return
        now = boxes.caret(box)
        if not now or {*KEYS} & {*text}:
            raise garbled(text, there)
        self._stop.check(generation)
        boxes.mark(box, since.start, now.stop)
        marked = boxes.caret(box)
        done = False
        if marked and marked.start == since.start:
            with suppress(Refused):
                done = self._pasted(text, box, marked, generation)
        if not done:
            boxes.mark(box, now.stop, now.stop)         # as it was
            self._stop.check(generation)
            raise garbled(text, there)

    @staticmethod
    def _as_keys(ch: str) -> list[INPUT]:
        s = of_character(ch, layout_in_front())
        if s is None:
            raise Refused("bad", f"the window of another computer cannot be given {ch!r}: the keyboard layout does not have it")
        return [key(NAMED["Shift_L"], True), *tap(s), key(NAMED["Shift_L"], False)] if s.shift else tap(s)

    def _fetched(self, window: int, generation: int, patience: float = STUCK) -> None:
        """Wait until the program has fetched what lies in its queue, and has asked for the character behind the key.

        A message that is sent and says nothing (WM_NULL) is answered whenever a program looks for messages, before it gets the next one
        of its queue. So each answer means that it has looked once more. The key takes it two looks (down, up), a third that finds
        nothing when it collects them first, and by the fourth it has worked them off. A program at rest answers at once, one that is
        busy when it has time again: so nobody is written to quicker than he can read."""
        answers, since = 0, time.monotonic()
        while answers < ROUNDS:
            if user32.SendMessageTimeoutW(window, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, SLICE, C.byref(ULONG_PTR())):
                answers += 1
                continue
            if not user32.IsWindow(window):
                return                          # it has gone; same_place tells what that means
            if time.monotonic() - since > patience:
                if patience < STUCK:
                    return
                raise Refused("stale", "the program does not take what is typed")
            self._stop.wait(0.01, generation)   # one that counts as hanging fails without waiting

    def _has_moved(self, box: int, before: boxes.Caret, generation: int) -> bool:
        since = time.monotonic()
        while boxes.caret(box) in (before, None):
            if time.monotonic() - since > MOVES:
                return False
            time.sleep(0.001)                   # not stop.wait: that is rounded up to the next tick of 15.6 ms on some of them
            self._stop.check(generation)
        return True

    # ---- combinations

    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None:
        box, window, held = focus(), front(), bool(combo.mods) and "Super_L" not in combo.mods
        since, before = time.monotonic(), None
        while held and boxes.is_new_kind(box) and (before := boxes.caret(box)) is None and boxes.has_caret(box) and time.monotonic() - since < TAKES:
            self._stop.wait(PLAIN, generation)                  # it is busy; else its first answer would look like a caret that has moved
        with self.hold(combo, generation, check=check):
            time.sleep(TAP if combo.mods else PLAIN)            # not to be interrupted: it must become a whole keystroke
            if held:
                self._fetched(box or window, generation, TAKES)
            if held and boxes.is_new_kind(box):
                since, patience = time.monotonic(), TAKES if before and combo not in self._idle else BLINDLY
                while boxes.caret(box) in (before, None) and front() == window:         # None: it is too busy to answer
                    if time.monotonic() - since > patience:
                        if before and before.stop:                              # in an empty box ctrl+a moves nothing either
                            self._idle.add(combo)
                        break
                    self._stop.wait(PLAIN, generation)

    @contextmanager
    def hold(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> Iterator[None]:
        """Keep a combination down for the length of the block."""
        layout = layout_in_front()
        keys = [self._stroke(name, layout) for name in (*combo.mods, combo.key)]
        if keys[-1].shift and not SHIFTS & {k.vk for k in keys}:
            keys.insert(0, NAMED["Shift_L"])
        if (keys[-1].vk, mod_bits(k.vk for k in keys[:-1])) == sender().shortcut():
            raise Refused("own_window", "that is the shortcut of Khubin itself")         # Windows does not ask who has pressed it
        self.free(generation)
        self._stop.check(generation)
        if check:
            check()
        self._holding += 1
        try:
            self._down += keys                  # before they go out: whatever happens then, they are let go
            sender().send(*(key(k, True) for k in keys))
            sender().seen()
            yield
        finally:
            self._holding -= 1
            self._let_go()

    @staticmethod
    def _stroke(name: str, layout: int) -> Stroke:
        if s := stroke(name, layout):
            return s
        raise Refused("bad", f"no key for {name!r} on this keyboard")

    @contextmanager
    def modifiers(self, names: Sequence[str], generation: int) -> Iterator[None]:
        """Hold ctrl, shift and the like around a click."""
        if not names:
            yield
            return
        with self.hold(Combo(tuple(names[:-1]), names[-1]), generation):
            yield

    # ---- keys that are down

    def _held(self) -> list[Stroke]:
        """Modifiers that are down and not by us."""
        ours = {k.vk for k in self._down}
        return [s for s in NAMED.values() if s.vk in MODIFIERS - ours and user32.GetAsyncKeyState(s.vk) < 0]

    def free(self, generation: int) -> None:
        """Before a click, the wheel or a key: with a modifier that somebody holds they would mean something else, such as zooming."""
        if not self._holding:
            self._let_go()                      # a UAC prompt may have come while we held something: then nobody took the release
        if not self._held() or wait_for_modifiers(lambda: bool(self._held()), self._modifier_at, self._stop, generation):
            return
        held = self._held()
        # A remote desktop often leaves one hanging when its window loses the keyboard.
        if WIN_OR_ALT & {s.vk for s in held}:
            sender().send(*tap(MASK))
        sender().send(*(key(s, False) for s in held))
        self._stop.wait(IN_THE_WAY, generation)
        if self._held():
            raise Refused("person", "somebody is holding a modifier key")

    def _let_go(self) -> None:
        if self._down:
            sender().send(*(key(k, False) for k in reversed(self._down)))
            self._down.clear()                  # when Windows does not take it, we still hold them

    def release(self) -> None:
        """However an action has ended, nothing stays pressed. Not even a UAC prompt makes this fail: the next action begins with it."""
        with suppress(Refused):
            self._let_go()

    def tidy(self) -> None:
        """The clipboard is given back at once, and nothing else is borrowed."""

    def layout_changed(self) -> None:
        """Nothing is remembered of it."""

    close = release


def garbled(sent: str, there: str) -> Refused:
    """What it says goes to the AI."""
    return Refused("garbled", f"the program has made something else of the text: {there[:60]!r} stands there instead of {sent[:60]!r}. "
                              "Look, and correct it before you go on")


def tap(s: Stroke) -> list[INPUT]:
    return [key(s, True), key(s, False)]


def layout_in_front() -> int:
    """The layout belongs to the thread that has the window in front, not to us."""
    return user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(front(), None)) or 0
