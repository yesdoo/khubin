"""What the hands and the watch have to know of each other, on one page of memory that both processes have.

Windows says of every event which program has made it only by a mark that this program puts on it (send.py). That does for nearly all of
them. A few programs take a key away and send it again without the mark: PowerToys when it has changed a key, some input methods.
So the last keys are written down here. The other way round the watch writes down which of our calls it has seen: Windows never tells
that it has thrown something away, so what does not come back was not done.

Neither side ever waits for the other: each number is written by one of them only, and the processor writes it in one go.
"""
from __future__ import annotations

import mmap
from collections import deque
from typing import Any

from .strokes import sided

KEEP = 300                      # ms in which a key that has no mark may still be one of ours
KEYS = 128


class _Number:
    """32 bits."""

    def __init__(self, place: int) -> None:
        self._place = place

    def __get__(self, ledger: Any, _: Any = None) -> int:
        return ledger._numbers[self._place]

    def __set__(self, ledger: Any, value: int) -> None:
        ledger._numbers[self._place] = value & 0xFFFFFFFF


class Ledger:
    back = _Number(0)           # by the watch: the last of our calls that it has seen
    shortcut = _Number(1)       # and our own shortcut: virtual key, and the MOD_ bits above it
    number = _Number(2)         # by the hands: the last of our calls that it has to see

    def __init__(self, page: Any = None) -> None:
        """page: memory that two processes share. Without one it is only for this process."""
        view = memoryview(page if page is not None else bytearray(mmap.PAGESIZE))
        self._numbers, self._keys = view[:64].cast("I"), view[64:64 + 8 * KEYS].cast("Q")
        self._serial = 0
        self._used: deque[int] = deque(maxlen=KEYS)

    def sent(self, vk: int, pressed: bool, now: int) -> None:
        """now: in ms, on a clock that both sides have."""
        self._serial = self._serial + 1 & 0xFFFF
        self._keys[self._serial % KEYS] = now << 32 | self._serial << 16 | sided(vk) << 8 | pressed

    def is_ours(self, vk: int, pressed: bool, now: int) -> bool:
        """Have we sent this key just now? Each counts once."""
        wanted = sided(vk) << 8 | pressed
        for entry in self._keys:
            if entry & 0xFFFF == wanted and now - (entry >> 32) & 0xFFFFFFFF <= KEEP and entry and entry not in self._used:
                self._used.append(entry)
                return True
        return False


def ledger_of(pid: int) -> Ledger:
    """That of the process whose hands are ours. Whoever comes first makes the page; it is gone when nobody has it any more."""
    return Ledger(mmap.mmap(-1, mmap.PAGESIZE, tagname=f"Local\\Khubin-{pid}"))          # type: ignore[call-arg]
