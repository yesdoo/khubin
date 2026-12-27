"""Characters that no layout has (emoji, Chinese, a long dash), put on unused keys while they are being typed.

Every change of the keyboard makes GNOME grab all its shortcuts anew, which keeps the X server busy for about
45 ms, however many keys the change covers. So we make few changes: several characters share a key (layouts and
shift levels), and neighbouring keys are changed in one go.
"""
from __future__ import annotations

import ctypes as C
import time
from typing import Iterable

from ..stop import Stop
from .keymap import Keymap, Stroke
from .x11 import SHIFT, X, Display

READY = 0.06            # programs need a moment to take in the changed keyboard
KEEP = 0.25             # they look a key up when they get to it, which is later than when it was pressed
LINGER = 1.0            # keep them a little longer than that: the next field of a form may need the same ones


class Loans:
    def __init__(self, d: Display, stop: Stop):
        self._d, self._stop = d, stop
        self._on: dict[int, list[int]] = {}         # key -> the keysyms we put on it, slot by slot
        self._used: dict[int, float] = {}           # key -> when it was lent or last pressed
        self.ready_at = 0.0

    @property
    def codes(self) -> frozenset[int]:
        return frozenset(self._on)

    @staticmethod
    def _slots(keymap: Keymap) -> int:
        """How many characters fit on one key: two shift levels in each layout (the core protocol knows three)."""
        return 2 * min(keymap.groups, 3)

    @classmethod
    def capacity(cls, keymap: Keymap) -> int:
        """How many different characters can be lent at the same time."""
        return len(keymap.unused) * cls._slots(keymap)

    def find(self, sym: int) -> Stroke | None:
        for code, syms in self._on.items():
            if sym in syms:
                layout, shifted = divmod(syms.index(sym), 2)
                return Stroke(code, layout, SHIFT if shifted else 0)
        return None

    def lend(self, syms: Iterable[int], keymap: Keymap, generation: int) -> None:
        """Put these keysyms on keys. Do not press one before `ready_at`."""
        new = [s for s in dict.fromkeys(syms) if not self.find(s)]
        if not new:
            return
        slots = self._slots(keymap)
        need = -(-len(new) // slots)
        if need > len(keymap.unused):
            raise LookupError("this keyboard has too few unused keys for the special characters")
        self._make_room(need - (len(keymap.unused) - len(self._on)), generation)
        codes = _pick([c for c in keymap.unused if c not in self._on], need)
        now = time.monotonic()
        for i, code in enumerate(codes):
            share = new[i * slots:(i + 1) * slots]
            self._on[code] = share + [share[0]] * (slots - len(share))
            self._used[code] = now
        self._write(codes)
        self.ready_at = time.monotonic() + READY

    def pressed(self, code: int) -> None:
        if code in self._used:
            self._used[code] = time.monotonic()

    def _write(self, codes: Iterable[int]) -> None:
        """Tell the server what is on these keys now, with one change per run of neighbours."""
        for run in _runs(sorted(codes)):
            rows = [self._on.get(code, []) for code in run]
            width = max(map(len, rows)) or 1
            syms = [s for row in rows for s in row + [0] * (width - len(row))]
            X.XChangeKeyboardMapping(self._d.p, run[0], width, (C.c_ulong * len(syms))(*syms), len(run))
        self._d.sync()

    # ---- giving them back

    def _make_room(self, keys: int, generation: int) -> None:
        if keys > 0:
            oldest = sorted(self._on, key=lambda c: self._used[c])[:keys]
            self._stop.wait(self._used[oldest[-1]] + KEEP - time.monotonic(), generation)
            self._clear(oldest)

    def tidy(self, keep: float = LINGER) -> float | None:
        """Clear the keys nobody needs any more. Returns the seconds until the next one is due, None when nothing
        is left."""
        now = time.monotonic()
        self._clear([c for c, t in self._used.items() if t + keep <= now])
        return max(0.0, min(self._used.values()) + keep - now) if self._used else None

    def clear(self) -> None:
        """Clear all of them, after the shortest safe wait. Works in every state: this is also the way out."""
        while (left := self.tidy(KEEP)) is not None:
            time.sleep(left + 0.001)

    def _clear(self, codes: list[int]) -> None:
        if codes:
            for code in codes:
                del self._on[code], self._used[code]
            self._write(codes)


def _runs(codes: list[int]) -> list[list[int]]:
    """Neighbouring keycodes together: [8, 93, 94] -> [[8], [93, 94]]"""
    out: list[list[int]] = []
    for code in codes:
        if out and code == out[-1][-1] + 1:
            out[-1].append(code)
        else:
            out.append([code])
    return out


def _pick(free: list[int], need: int) -> list[int]:
    """Keys that need as few changes as possible: the shortest run that is enough, else the longest ones."""
    runs = sorted(_runs(free), key=len)
    if enough := next((r for r in runs if len(r) >= need), None):
        return enough[:need]
    return [code for run in reversed(runs) for code in run][:need]
