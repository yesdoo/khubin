"""Typing and pressing keys through XTEST.

Thai letters are on the second layout of the keyboard. Switching the layout is out of the question: GNOME puts
its own back within milliseconds, and it grabs all its shortcuts anew at every switch, which stops the whole
screen for about 50 ms each time. So the layout is only latched: it then counts for the very next key and falls
back by itself, and GNOME takes no notice.

Everything goes out in small batches while the X server is held, so that nobody else's key can come in between.
A batch is one piece: even if this process is killed in the middle, no key stays down.
"""
from __future__ import annotations

import ctypes as C
import time
from contextlib import contextmanager
from typing import Callable, Iterator, NamedTuple, Sequence

from .keymap import Keymap, Stroke, keysym_of, named, typeable
from .keys import Combo
from .ledger import Ledger
from .loans import Loans
from .repaints import Repaints
from .stop import Refused, Stop
from .x11 import LOCK, MOD2, MOD4, TST, X, XKB_CORE_KEYBOARD, Display, XkbState

class Pace(NamedTuple):
    batch: int                  # characters sent at once; 48 stay well inside Xlib's 16 KB buffer: one write
    pause: float                # seconds from one batch to the next
    ahead: int                  # characters the program may be behind with showing


PACES = {"slow": Pace(1, 0.020, 24), "normal": Pace(6, 0.012, 48), "fast": Pace(48, 0.0, 144)}
PATIENCE = 0.25                 # how long to wait until it shows them (a password prompt never does)
LET_GO = 0.25                   # how long to wait for a modifier somebody still holds
BEGUN = 2.0                     # and for one that the person has just pressed: it begins a shortcut, and not everybody is quick
_KEYS = {"\n": "Return", "\t": "Tab"}


class Keyboard:
    def __init__(self, d: Display, ledger: Ledger, stop: Stop, modifier_at: Callable[[], float]):
        """modifier_at: when the person last pressed Ctrl, Super or the like."""
        self._d, self._ledger, self._stop, self._modifier_at = d, ledger, stop, modifier_at
        self._loans = Loans(d, stop)
        self._down: list[int] = []              # keys we hold at this moment
        self._changed = False
        self.keymap = Keymap(d)

    def layout_changed(self) -> None:
        """From the watcher thread: read the keyboard again before the next key."""
        self._changed = True

    def _refresh(self) -> None:
        if self._changed:
            self._changed = False
            self.keymap = Keymap(self._d, self._loans.codes)

    # ---- text

    def type(self, text: str, speed: str, generation: int, window: int, same_place: Callable[[], None],
             check: Callable[[], None] | None = None) -> None:
        """Type the text. `window` is the one that has the keyboard; `same_place` is asked before every batch and
        raises when the keyboard has gone elsewhere. `check`: see _send.

        No faster than the program shows it: Writer and the like take in everything first and paint afterwards,
        so a long text sent at once would freeze the window for many seconds, even after a stop."""
        self._refresh()
        pace = PACES[speed]
        repaints = Repaints(self._d, window)
        due, unseen = time.monotonic(), 0
        try:
            for piece, special in self._pieces(typeable(text)):
                if special:
                    self._loans.lend([keysym_of(c) for c in special], self.keymap, generation)
                for i in range(0, len(piece), pace.batch):
                    chars = piece[i:i + pace.batch]
                    if special and not special.isdisjoint(chars):
                        self._stop.wait(self._loans.ready_at - time.monotonic(), generation)
                    self._stop.wait(due - time.monotonic(), generation)
                    if repaints.seen():
                        unseen = 0
                    elif unseen and unseen + len(chars) > pace.ahead:
                        repaints.wait(PATIENCE, self._stop, generation)
                        unseen = 0
                    self.free(generation)
                    same_place()
                    self._send(lambda active: self._characters(chars, active), generation, check=check)
                    unseen += len(chars)
                    due = max(due + pace.pause, time.monotonic())
        finally:
            repaints.close()

    def _pieces(self, text: str) -> Iterator[tuple[str, frozenset[str]]]:
        """Cut the text so that each piece needs no more special characters than there are unused keys."""
        most = max(1, self._loans.capacity(self.keymap))
        start, special = 0, set()
        for i, ch in enumerate(text):
            if ch in _KEYS or ch in special or self.keymap.char(ch, 0):
                continue
            if len(special) == most:
                yield text[start:i], frozenset(special)
                start, special = i, set()
            special.add(ch)
        if start < len(text):
            yield text[start:], frozenset(special)

    def _strokes(self, chars: str, active: int) -> list[Stroke]:
        out = []
        for ch in chars:
            stroke = (self.keymap.shortcut(_KEYS[ch]) if ch in _KEYS else self.keymap.char(ch, active)) \
                or self._loans.find(keysym_of(ch))
            if stroke is None:
                raise LookupError(f"no key gives {ch!r}")
            out.append(stroke)
        return out

    # ---- combinations

    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None:
        """Press and let go of one combination."""
        with self.hold(combo, generation, tap=True, check=check):
            pass

    @contextmanager
    def hold(self, combo: Combo, generation: int, tap: bool = False, check: Callable[[], None] | None = None) -> Iterator[None]:
        """Keep a combination down for the length of the block. With `tap` it is up again before the block runs."""
        self._refresh()
        mods = [self._combo_key(m, generation).code for m in combo.mods]
        stroke = self._combo_key(combo.key, generation)
        extra = [c for c in self.keymap.holding(stroke.mods) if not self._same_modifier(c, mods)]
        codes = [*mods, *extra, stroke.code]
        # Caps Lock and Num Lock are taken out of the way for all keys except themselves
        locks = not self.keymap.modifier.get(stroke.code, 0) & (LOCK | MOD2)
        try:
            self._send(lambda active: self._combination(codes, stroke.group, tap, active), generation, locks, check)
            yield
        finally:
            self.release()

    def _combo_key(self, key: str, generation: int) -> Stroke:
        if stroke := self.keymap.shortcut(key):
            return stroke
        sym = keysym_of(key) if len(key) == 1 else named(key)       # F24, or a letter no layout has
        if not sym:
            raise Refused("bad", f"unknown key: {key}")
        self._loans.lend([sym], self.keymap, generation)
        self._stop.wait(self._loans.ready_at - time.monotonic(), generation)
        return self._loans.find(sym)

    def _same_modifier(self, code: int, held: Sequence[int]) -> bool:
        bits = self.keymap.modifier.get(code, 0)
        return any(self.keymap.modifier.get(h, 0) & bits for h in held)

    @contextmanager
    def modifiers(self, names: Sequence[str], generation: int) -> Iterator[None]:
        """Hold ctrl, shift and the like around a click."""
        if not names:
            yield
            return
        with self.hold(Combo(tuple(names[:-1]), names[-1]), generation):
            yield

    # ---- sending

    def _send(self, work: Callable[[int], None], generation: int, clear_locks: bool = True, check: Callable[[], None] | None = None) -> None:
        """Do `work` as one batch. It gets the number of the active layout. `check` raises when the keyboard is elsewhere; it is
        called while the X server is held, so it may ask nobody else."""
        for _ in range(4):
            if self._batch(work, generation, clear_locks, check):
                return
            self._free_modifiers(generation)
        raise Refused("person", "somebody is holding a modifier key")

    def _batch(self, work: Callable[[int], None], generation: int, clear_locks: bool, check: Callable[[], None] | None) -> bool:
        """False when nothing was sent because somebody holds a modifier: the text would become shortcuts."""
        d, kbd = self._d, XKB_CORE_KEYBOARD
        X.XGrabServer(d.p)
        try:
            state = XkbState()
            X.XkbGetState(d.p, kbd, C.byref(state))         # a round trip; a busy server may have kept us waiting for a while
            self._stop.check(generation)
            if state.base_mods and not self._down:
                return False
            if check:
                check()                                     # from here on nobody can take the keyboard away
            if state.latched_mods:                          # sticky keys
                X.XkbLatchModifiers(d.p, kbd, 0xFF, 0)
            if state.latched_group:
                X.XkbLatchGroup(d.p, kbd, -state.latched_group)
            locked = state.locked_mods if clear_locks else 0
            if locked:
                X.XkbLockModifiers(d.p, kbd, 0xFF, 0)
            work(state.locked_group)
            if locked:
                X.XkbLockModifiers(d.p, kbd, 0xFF, locked)
        finally:
            X.XUngrabServer(d.p)
            d.sync()
            self._ledger.delivered()
        return True

    def _latch(self, wanted: int | None, active: int) -> None:
        """Use layout `wanted` for the next key only."""
        if wanted is not None and wanted != active:
            X.XkbLatchGroup(self._d.p, XKB_CORE_KEYBOARD, wanted - active)

    def _characters(self, chars: str, active: int) -> None:
        strokes = self._strokes(chars, active)              # may raise, so before anything is sent
        held, codes = 0, []
        for code, group, mods in strokes:
            if mods != held:
                for c in reversed(codes):
                    self._key(c, False)
                held, codes = mods, self.keymap.holding(mods)
                for c in codes:
                    self._key(c, True)
            self._latch(group, active)
            self._key(code, True)
            self._key(code, False)
        for c in reversed(codes):
            self._key(c, False)

    def _combination(self, codes: Sequence[int], group: int | None, tap: bool, active: int) -> None:
        for code in codes[:-1]:
            self._key(code, True)
        self._latch(group, active)
        self._key(codes[-1], True)
        if tap:
            for code in reversed(codes):
                self._key(code, False)

    def _key(self, code: int, pressed: bool) -> None:
        self._ledger.sent(("key", code, pressed))
        TST.XTestFakeKeyEvent(self._d.p, code, int(pressed), 0)
        self._loans.pressed(code)
        if pressed:
            self._down.append(code)
        elif code in self._down:
            self._down.remove(code)

    # ---- keys that are down

    def free(self, generation: int) -> None:
        """Before a click, the wheel or a key: with a modifier that somebody holds they would mean something else, such as
        zooming. It may take a while, so whoever has to know what is on the screen looks after this."""
        state = XkbState()
        X.XkbGetState(self._d.p, XKB_CORE_KEYBOARD, C.byref(state))
        if state.base_mods and not self._down:
            self._free_modifiers(generation)

    def _free_modifiers(self, generation: int) -> None:
        """Somebody holds ctrl, shift or the like. Give them a moment; then let go of it ourselves, because a
        remote desktop often leaves one hanging when its window loses the keyboard. Too early, and their Ctrl+C would
        write a "c" into our text."""
        since = time.monotonic()
        state = XkbState()
        while time.monotonic() < max(since + LET_GO, self._modifier_at() + BEGUN):
            self._stop.wait(0.01, generation)
            X.XkbGetState(self._d.p, XKB_CORE_KEYBOARD, C.byref(state))
            if not state.base_mods:
                return
        bits = (C.c_ubyte * 32)()
        X.XQueryKeymap(self._d.p, bits)
        held = [code for code in self.keymap.modifier if bits[code >> 3] & 1 << (code & 7)]
        blank = next((code for code in self.keymap.unused if code not in self._loans.codes), None)
        if blank and any(self.keymap.modifier[code] & MOD4 for code in held):
            self._key(blank, True)                      # a Super that goes up without another key in between opens the overview,
            self._key(blank, False)                     # and all that we do would land in there
        for code in held:
            self._key(code, False)
        self._d.sync()
        self._ledger.delivered()

    def release(self) -> None:
        """Let go of everything we hold."""
        if self._down:
            for code in reversed(self._down[:]):
                self._key(code, False)
            self._d.sync()
            self._ledger.delivered()

    def tidy(self) -> float | None:
        """Give back borrowed keys that are due. Returns the seconds until the next ones are, None if none."""
        return self._loans.tidy()

    def close(self) -> None:
        self.release()
        self._loans.clear()
