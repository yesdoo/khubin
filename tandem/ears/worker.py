"""The thread that owns the recogniser: loads it, asks it for words, and gives its gigabyte back when nobody speaks."""
from __future__ import annotations

import ctypes
import gc
import sys
import threading
import time
from typing import Callable, Protocol

from .listener import Job, Listener, Words
from .recogniser import Interrupted

FORGET_AFTER = 600          # seconds without listening; loading it again takes about 2 s, and the sound is kept meanwhile


class Hears(Protocol):
    def words(self, job: Job) -> Words: ...
    def break_off(self) -> None: ...        # from another thread: let the running `words` end with Interrupted


class Worker:
    def __init__(self, load: Callable[[], Hears], listener: Listener, ready: Callable[[], None], failed: Callable[[str], None],
                 forget_after: float = FORGET_AFTER):
        """ready: called after each loading. failed: loading or listening did not work, and why."""
        self._load, self._listener, self._ready, self._failed, self._forget_after = load, listener, ready, failed, forget_after
        self._changed = threading.Condition()
        self._poked = self._in_use = False
        self._wanted = True                     # at the start: have it ready before it is needed
        self._since = time.monotonic()          # when it was last in use
        self._minor: Hears | None = None        # at work on something that may be broken off
        self.loaded = False

    def start(self) -> None:
        threading.Thread(target=self._run, name="recogniser", daemon=True).start()

    def wake(self, urgent: bool = False) -> None:
        """There may be something to do. urgent: they have stopped speaking, and now the words so far matter more than
        those of a moment ago."""
        with self._changed:
            self._poked = True
            if urgent and self._minor:
                self._minor.break_off()
            self._changed.notify()

    def use(self, on: bool) -> None:
        """Somebody is listened to from now on, or no longer."""
        with self._changed:
            self._in_use, self._since = on, time.monotonic()
            self._wanted = self._wanted or on
        self.wake()

    def _run(self) -> None:
        hears: Hears | None = None
        while True:
            if hears is None and self._wanted:
                hears = self._try_to_load()
            if hears and (job := self._listener.job()):
                if not self._listen(hears, job):
                    hears, self.loaded, self._wanted = None, False, True
                continue
            rest = self._rest() if hears else None
            if rest is not None and rest <= 0:
                hears, self.loaded = None, False
                gc.collect()
                ctypes.CDLL(None).malloc_trim(0)        # hand the memory back to the system, not only to ourselves
                print("recogniser put away: nobody has used it for a while", file=sys.stderr)
                continue
            with self._changed:
                if not self._poked:
                    self._changed.wait(rest)
                self._poked = False

    def _rest(self) -> float | None:
        """Seconds until the recogniser may be put away; None while it is in use."""
        with self._changed:
            if self._in_use:
                return None
            rest = self._since + self._forget_after - time.monotonic()
            if rest <= 0:
                self._wanted = False            # until somebody speaks again
            return rest

    def _listen(self, hears: Hears, job: Job) -> bool:
        t = time.monotonic()
        with self._changed:
            self._minor = None if job.still else hears
        try:
            words = hears.words(job)
        except Interrupted:
            return True
        except Exception as e:                          # out of memory, most likely: say so, and start afresh
            self._listener.done(job, Words(""))
            self._failed(f"listening failed: {e!r}")
            return False
        finally:
            with self._changed:
                self._minor = None
        self._listener.done(job, words, time.monotonic() - t)
        return True

    def _try_to_load(self) -> Hears | None:
        self._wanted = False
        t = time.monotonic()
        try:
            hears = self._load()
        except Exception as e:
            self._listener.cancel()                     # nobody will ever find the words for what is waiting
            self._failed(f"the recogniser cannot be loaded: {e}")
            return None
        print(f"recogniser loaded in {time.monotonic() - t:.1f} s", file=sys.stderr)
        self.loaded = True
        self._ready()
        return hears
