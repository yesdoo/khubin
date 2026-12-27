"""What a microphone is, on every system."""
from __future__ import annotations

import threading
from concurrent.futures import Future
from typing import Callable, NamedTuple, TypeVar

RATE = 16000
PATIENCE = 1.5              # seconds: `hello` has to be answered within 2
T = TypeVar("T")


class Mic(NamedTuple):
    id: str
    name: str


class NoMic(Exception):
    """There is no microphone, or no way to use it. The text says why, for the log. denied: there may be one, but the system does not let
    us use it, and that is something the person can change."""

    def __init__(self, why: str, denied: bool = False):
        super().__init__(why)
        self.denied = denied


def in_time(ask: Callable[[], T]) -> T:
    """What `ask` returns; NoMic when it takes too long. The sound services of macOS and Windows can hang, and with them whoever asks them something."""
    done: Future[T] = Future()

    def run() -> None:
        try:
            done.set_result(ask())
        except Exception as e:
            done.set_exception(e)

    threading.Thread(target=run, name="microphones", daemon=True).start()       # if it hangs, it hangs alone
    try:
        return done.result(PATIENCE)
    except TimeoutError:
        raise NoMic("the sound service of this computer does not answer") from None
