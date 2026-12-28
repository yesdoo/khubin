"""What each of our processes has to say about itself before anything else happens: real pixels, no slow lane, exact short waits."""
from __future__ import annotations

import ctypes as C
import sys
import threading

from ..system import NotHere
from .api import (PER_MONITOR_AWARE_V2, POWER_THROTTLING_EXECUTION_SPEED, POWER_THROTTLING_IGNORE_TIMER_RESOLUTION, PROCESS_POWER_THROTTLING_STATE, PTR,
                  ProcessPowerThrottling, error, kernel32, ole32, user32, winmm)


def begin() -> None:
    """Before the first window and the first question about sizes."""
    # Without this every coordinate is that of a made-up screen with 96 dpi, and clicks go beside their target. Windows takes it
    # only once: when the manifest of the .exe has said it already, this is refused, and all is well. When the manifest has said
    # less than that, nothing helps but to correct it.
    if (not user32.SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)
            and not user32.AreDpiAwarenessContextsEqual(user32.GetThreadDpiAwarenessContext(), PER_MONITOR_AWARE_V2)):
        raise NotHere(f"Windows does not tell us real pixels: look at the manifest of {sys.executable}")
    # COM ends with the last thread that has used it, and takes the libraries along that take the pictures, while threads of theirs are
    # still running. This keeps it for as long as we live.
    ole32.CoIncrementMTAUsage(C.byref(PTR()))
    # We have no window that anybody sees. On battery such a program gets the slow cores, and since Windows 11 its short waits are
    # rounded up. One at a time: Windows 10 does not know the second (error 87) and would refuse both.
    for policy in (POWER_THROTTLING_EXECUTION_SPEED, POWER_THROTTLING_IGNORE_TIMER_RESOLUTION):
        state = PROCESS_POWER_THROTTLING_STATE(1, policy, 0)
        if not kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), ProcessPowerThrottling, C.byref(state), C.sizeof(state)) and error() != 87:
            print(f"driver: Windows may slow us down (policy {policy}, error {error()})", file=sys.stderr)


class Exact:
    """While something is being done, waits end within about a millisecond. Otherwise threading.Condition.wait, queue.get and
    their like are rounded up to the next tick of 15.6 ms, and so is every turn that a thread waits for while others of ours
    compute. It costs power, so only then. time.sleep does not need it."""

    def __init__(self) -> None:
        self._lock, self._on = threading.Lock(), False

    def set(self, on: bool) -> None:
        with self._lock:
            if on != self._on:
                self._on = on
                (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
