"""Tells our own mouse and keyboard events from the person's.

A person on AnyDesk comes in through XTEST exactly like we do, so the device says nothing. But the server
reports every event it accepted, in the order it accepted them, with the numbers that were sent. So we write
down what we send, and whatever comes back that is not on the list was somebody else.
"""
from __future__ import annotations

import threading
import time
from collections import deque

KEEP = 2.0              # seconds after the server has had an event; later than that it will not come back
_NOT_YET = float("inf")

Event = tuple           # ("move", x, y) | ("key", code, pressed) | ("button", number, pressed)


class Ledger:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sent: deque[list] = deque()       # [event, forget it after this time]

    def sent(self, event: Event) -> None:
        """Call this before the event goes out: it may be back before the next line of Python runs."""
        with self._lock:
            self._sent.append([event, _NOT_YET])

    def delivered(self) -> None:
        """The server has worked off everything sent so far (after a round trip)."""
        until = time.monotonic() + KEEP
        with self._lock:
            for entry in reversed(self._sent):
                if entry[1] != _NOT_YET:
                    break
                entry[1] = until

    def is_ours(self, event: Event) -> bool:
        """Was this event sent by us? Each one is recognised once."""
        now = time.monotonic()
        with self._lock:
            sent = self._sent
            while sent and sent[0][1] < now:
                sent.popleft()
            for i, entry in enumerate(sent):
                if entry[0] == event:
                    # The order is kept, so anything sent before it was swallowed by the server
                    # (it drops, for instance, the press of a key that is already down).
                    for _ in range(i + 1):
                        sent.popleft()
                    return True
            return False


ledger = Ledger()       # the one of this process: Hand and Keyboard write into it, Watch reads it
