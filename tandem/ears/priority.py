"""Asks the system to serve some of our threads before ordinary programs.

Understanding a sentence takes a tenth of a second on an idle computer and several times as long next to a program that
keeps all processors busy, just when "stop" has to be understood. RealtimeKit is there for such cases: every Ubuntu
desktop has it, sound programs use it, and it needs no rights. Measured next to 29 busy threads: a third less waiting.
"""
from __future__ import annotations

import os
import sys
import threading
from typing import Callable, TypeVar

NICE = -10          # ordinary programs have 0; RealtimeKit allows down to -15
T = TypeVar("T")


def _threads() -> set[int]:
    return {int(t) for t in os.listdir("/proc/self/task")}


def raised(make: Callable[[], T]) -> T:
    """Runs `make`, and raises the priority of this thread and of every thread that was started meanwhile."""
    before = _threads()
    made = make()
    _raise({threading.get_native_id(), *(_threads() - before)})
    return made


def _raise(threads: set[int]) -> None:
    try:
        import dbus

        kit = dbus.SystemBus().get_object("org.freedesktop.RealtimeKit1", "/org/freedesktop/RealtimeKit1", introspect=False)
        for t in threads:
            kit.MakeThreadHighPriority(dbus.UInt64(t), dbus.Int32(NICE), dbus_interface="org.freedesktop.RealtimeKit1", timeout=2)
    except Exception as e:                      # no D-Bus, no RealtimeKit, not allowed: slower, but nothing is broken
        print(f"no raised priority: {e}", file=sys.stderr)
