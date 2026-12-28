"""Timers on the main thread, and the rule that no exception of ours travels through Cocoa.

Four things about PyObjC that hold for this whole folder, because breaking them fails late and far away: a method of a class made here is
called by its name (`mouseMoved_` is `mouseMoved:`), ordinary Python methods in it carry `@objc.python_method`. Cocoa does not keep
delegates, targets and owners of tracking areas, so something of ours has to. A block that returns nothing has to return None: anything else ends the
process. And Python never clears away a ring of objects that leads through one of Cocoa: whoever makes one has to break it.
"""
from __future__ import annotations

import traceback
from typing import Any, Callable

import objc
from Foundation import NSRunLoop, NSRunLoopCommonModes, NSTimer

from ..system import log


def guarded(act: Callable[..., Any], *args: Any) -> Any:
    """Run something that Cocoa has called. A Python exception that leaves it would become an NSException in the middle of AppKit or
    WebKit and end the process, so it goes to the log and stays here. The pool is needed because an app that is never in front gets few
    events, and only an event makes AppKit empty its own."""
    try:
        with objc.autorelease_pool():
            return act(*args)
    except Exception:
        log(traceback.format_exc())
        return None


class Timer:
    """Runs also while a menu is open or a mouse button is held down (common modes); a plain scheduled timer would not."""

    def __init__(self, ms: float, f: Callable[[], Any], again: bool):
        self._f, self._again = f, again
        self._timer = NSTimer.timerWithTimeInterval_repeats_block_(max(ms, 1) / 1000, again, self._ring)
        NSRunLoop.mainRunLoop().addTimer_forMode_(self._timer, NSRunLoopCommonModes)

    def _ring(self, _timer: Any) -> None:
        if self._timer is None:             # cancelled while it was already on its way
            return
        if not self._again:
            self._timer = None
            guarded(self._f)
        elif not guarded(self._f):
            self.cancel()

    def cancel(self) -> None:
        timer, self._timer = self._timer, None
        if timer is not None:
            timer.invalidate()

    @property
    def on(self) -> bool:
        return self._timer is not None


def after(ms: float, f: Callable[[], Any]) -> Timer:
    return Timer(ms, f, False)


def every(ms: float, f: Callable[[], Any]) -> Timer:
    """As long as it returns true."""
    return Timer(ms, f, True)
