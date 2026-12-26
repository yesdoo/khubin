"""What our own process has to say about itself before anything else happens: real pixels, no slow lane, exact short waits.

Call `begin()` first thing in the driver, before the first window and the first question about sizes.
"""
from __future__ import annotations

import ctypes as C
import sys

from .api import (PER_MONITOR_AWARE_V2, POWER_THROTTLING_EXECUTION_SPEED, POWER_THROTTLING_IGNORE_TIMER_RESOLUTION, PROCESS_POWER_THROTTLING_STATE,
                  ProcessPowerThrottling, error, kernel32, user32, winmm)


def begin() -> None:
    # Without this every coordinate is that of a made-up screen with 96 dpi, and clicks go beside their target. Windows takes it
    # only once: when the manifest of the .exe has said it already (the better place for it), this is refused, and all is well.
    # When the manifest has said less than that, nothing helps but to correct it.
    if (not user32.SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)
            and not user32.AreDpiAwarenessContextsEqual(user32.GetThreadDpiAwarenessContext(), PER_MONITOR_AWARE_V2)):
        raise RuntimeError(f"Windows does not tell us real pixels: look at the manifest of {sys.executable}")
    # We have no window that anybody sees. On battery such a program gets the slow cores, and since Windows 11 its short waits are
    # rounded up. One at a time: Windows 10 does not know the second (error 87) and would refuse both.
    for policy in (POWER_THROTTLING_EXECUTION_SPEED, POWER_THROTTLING_IGNORE_TIMER_RESOLUTION):
        state = PROCESS_POWER_THROTTLING_STATE(1, policy, 0)
        if not kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), ProcessPowerThrottling, C.byref(state), C.sizeof(state)) and error() != 87:
            print(f"driver: Windows may slow us down (policy {policy}, error {error()})", file=sys.stderr)


class Exact:
    """While something is being done, waits end within about a millisecond. Otherwise threading.Condition.wait, queue.get and
    their like are rounded up to the next tick of 15.6 ms. It costs power, so only then."""

    def __init__(self) -> None:
        self._on = False

    def set(self, on: bool) -> None:
        if on != self._on:
            self._on = on
            (winmm.timeBeginPeriod if on else winmm.timeEndPeriod)(1)
