"""Typing and pressing keys on Windows.

Text goes out as characters, not as keys (KEYEVENTF_UNICODE): then the layout, Caps Lock and an input method have no say in
it, and Thai, English and emoji are all the same. Line ends and tabs are keys, because programs look for the key.

A character is sent by itself, never a whole line in one call. Windows keeps the character of such a key in one single place
for each program; one that looks ahead in its queue finds the next one there already, and letters come twice or not at all.
Microsoft's PowerToys types one by one for this reason.

Windows of other computers (remote desktop, virtual machines) do not pass such characters on, and games that read the keyboard
directly never see them. The former get real keys, and what the layout does not have cannot be typed there.
"""
from __future__ import annotations

import ctypes as C
import re
import time
from contextlib import contextmanager, suppress
from typing import Callable, Iterator, NamedTuple, Sequence

from tandem.driver.keys import Combo
from tandem.driver.stop import Refused, Stop

from .api import INPUT, SMTO_ABORTIFHUNG, ULONG_PTR, WM_NULL, front, user32
from .send import Sender, character, key
from .strokes import MODIFIERS, NAMED, SHIFTS, WIN_OR_ALT, Stroke, mod_bits, of_character, stroke, typeable


class Pace(NamedTuple):
    batch: int                  # characters between two pauses
    pause: float                # seconds
    ahead: int                  # characters after which the program has to show that it still listens


PACES = {"slow": Pace(1, 0.020, 24), "normal": Pace(3, 0.010, 48), "fast": Pace(12, 0.010, 144)}
PATIENCE = 250                  # ms for that
LET_GO = 0.25                   # how long to wait for a modifier somebody still holds
BEGUN = 2.0                     # and for one that the person has just pressed: it begins a shortcut, and not everybody is quick
TAP = 0.030                     # a combination stays down so long. Pressed and let go in one piece, Explorer ignores Alt+Left
PLAIN = 0.004                   # and a single key
IN_THE_WAY = 0.012              # after we have let go of somebody's modifier, before the first key: programs take the state with the message
MASK = Stroke(0xE8, 0)          # a key that means nothing. Win or Alt that goes up without another key in between opens the menu
KEYS = {"\n": NAMED["Return"], "\t": NAMED["Tab"]}
# Programs that show the screen of another machine and pass on scan codes. The first row is KeePass' list, kept for years; the
# second is our guess.
FAR = re.compile(r"(mstsc|msrdc|virtualbox(vm)?|vpxclient|vmware(-vmx|-authd|-unity-helper|-view)?|vmplayer|vmrc|dwrcc|kaseyaliveconnect|"
                 r"msrdcw|vmconnect|anydesk|teamviewer|rustdesk|parsecd)(\.exe)?$", re.I)


class Keyboard:
    def __init__(self, sender: Sender, stop: Stop, modifier_at: Callable[[], float], program: Callable[[int], str] = lambda window: "",
                 shortcut: Callable[[], tuple[int, int] | None] = lambda: None):
        """modifier_at: when the person last pressed Ctrl, Win or the like. program: the name of the .exe that a window belongs to.
        shortcut: our own, as Watcher.hotkey has it."""
        self._sender, self._stop, self._modifier_at, self._program, self._shortcut = sender, stop, modifier_at, program, shortcut
        self._down: list[Stroke] = []           # keys we hold at this moment, or could not let go of
        self._holding = 0

    # ---- text

    def type(self, text: str, speed: str, generation: int, window: int, same_place: Callable[[], None], check: Callable[[], None] | None = None) -> None:
        """Type the text. `window` is the one that has the keyboard; `same_place` is asked before every few characters and raises
        when the keyboard has gone elsewhere. `check` is asked right before each one."""
        text, pace, how = typeable(text), PACES[speed], character
        if FAR.match(self._program(window)):
            how = self._as_keys
            for ch in {*text} - {*KEYS}:
                how(ch)                         # raises for one that cannot be typed there, before the first one goes out
        self._sender.probe()
        due, unseen = time.monotonic(), 0
        for i in range(0, len(text), pace.batch):
            self._stop.wait(due - time.monotonic(), generation)
            self.free(generation)
            same_place()
            for ch in text[i:i + pace.batch]:
                self._stop.check(generation)
                if check:
                    check()
                self._sender.send(*(tap(KEYS[ch]) if ch in KEYS else how(ch)))
            unseen += pace.batch
            if unseen >= pace.ahead:
                self._listens(window)
                unseen = 0
            due = max(due + pace.pause, time.monotonic())

    @staticmethod
    def _as_keys(ch: str) -> list[INPUT]:
        s = of_character(ch, layout_in_front())
        if s is None:
            raise Refused("bad", f"the window of another computer cannot be given {ch!r}: the keyboard layout does not have it")
        return [key(NAMED["Shift_L"], True), *tap(s), key(NAMED["Shift_L"], False)] if s.shift else tap(s)

    @staticmethod
    def _listens(window: int) -> None:
        """A program that hangs is not given more. This says that it takes messages, not that it has painted what it was sent."""
        user32.SendMessageTimeoutW(window, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, PATIENCE, C.byref(ULONG_PTR()))

    # ---- combinations

    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None:
        with self.hold(combo, generation, check=check):
            time.sleep(TAP if combo.mods else PLAIN)            # not to be interrupted: it must become a whole keystroke

    @contextmanager
    def hold(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> Iterator[None]:
        """Keep a combination down for the length of the block."""
        layout = layout_in_front()
        keys = [self._stroke(name, layout) for name in (*combo.mods, combo.key)]
        if keys[-1].shift and not SHIFTS & {k.vk for k in keys}:
            keys.insert(0, NAMED["Shift_L"])
        if (keys[-1].vk, mod_bits(k.vk for k in keys[:-1])) == self._shortcut():
            raise Refused("own_window", "that is the shortcut of Tandem itself")         # Windows does not ask who has pressed it
        self.free(generation)
        self._stop.check(generation)
        if check:
            check()
        self._holding += 1
        try:
            self._down += keys                  # before they go out: whatever happens then, they are let go
            self._sender.send(*(key(k, True) for k in keys))
            self._sender.seen()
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
        since = time.monotonic()
        while held := self._held():
            if time.monotonic() >= max(since + LET_GO, self._modifier_at() + BEGUN):
                break
            self._stop.wait(0.01, generation)
        if not held:
            return
        # A remote desktop often leaves one hanging when its window loses the keyboard.
        if WIN_OR_ALT & {s.vk for s in held}:
            self._sender.send(*tap(MASK))
        self._sender.send(*(key(s, False) for s in held))
        self._stop.wait(IN_THE_WAY, generation)
        if self._held():
            raise Refused("person", "somebody is holding a modifier key")

    def _let_go(self) -> None:
        if self._down:
            self._sender.send(*(key(k, False) for k in reversed(self._down)))
            self._down.clear()                  # when Windows does not take it, we still hold them

    def release(self) -> None:
        """However an action has ended, nothing stays pressed. Not even a UAC prompt makes this fail: the next action begins with it."""
        with suppress(Refused):
            self._let_go()

    def tidy(self) -> None:
        """Nothing is borrowed on Windows; the X11 keyboard gives keys back here."""
        return None

    close = release


def tap(s: Stroke) -> list[INPUT]:
    return [key(s, True), key(s, False)]


def layout_in_front() -> int:
    """The layout belongs to the thread that has the window in front, not to us."""
    return user32.GetKeyboardLayout(user32.GetWindowThreadProcessId(front(), None)) or 0
