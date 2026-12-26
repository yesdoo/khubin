"""Who may act right now.

The reader thread says so when a newer generation arrives, the watcher when the person touches something. The
action thread asks at every step and does all of its waiting in here, so that a stop reaches it at once.
"""
from __future__ import annotations

import threading
import time


class Refused(Exception):
    """An action that was not carried out, or not to its end. `code` is one of those in the Driver API."""

    def __init__(self, code: str, message: str = "", **details: bool):
        super().__init__(message or code)
        self.code, self.details = code, details


class Stop:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._generation = 0
        self._person = -1               # the generation the person ended
        self._closed = False

    @property
    def generation(self) -> int:
        return self._generation

    def newer(self, generation: int) -> None:
        """Everything older than this is over."""
        with self._changed:
            if generation > self._generation:
                self._generation = generation
                self._changed.notify_all()

    def person(self) -> None:
        """The person took over: the generation that is running now is over."""
        with self._changed:
            self._person = self._generation
            self._changed.notify_all()

    @property
    def ended_by_person(self) -> bool:
        """Have they taken over, and nothing newer has begun since?"""
        return self._person >= self._generation

    def close(self) -> None:
        """The driver is leaving."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()

    def _reason(self, generation: int) -> Refused | None:
        if self._closed or generation < self._generation:
            return Refused("cancelled", "a newer request or a stop ended this one")
        if generation <= self._person:
            return Refused("person", "the person took over")
        return None

    def check(self, generation: int) -> None:
        """Raise Refused when this generation may no longer act."""
        if reason := self._reason(generation):
            raise reason

    def wait(self, seconds: float, generation: int) -> None:
        """Sleep, but raise Refused the moment this generation is over."""
        until = time.monotonic() + seconds
        with self._changed:
            while True:
                if reason := self._reason(generation):
                    raise reason
                left = until - time.monotonic()
                if left <= 0:
                    return
                self._changed.wait(left)
