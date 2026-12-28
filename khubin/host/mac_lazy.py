"""PyObjC looks up each name of Apple's (Quartz.CGEventTapIsEnabled) when it is used for the first time, and two threads that do so at the same moment stumble over
each other: one of them gets a KeyError, or hears that there is no such name (13.1, seen on macOS 15: the thread that says that we hear the person had ended, and for
twenty seconds nothing was pressed). So here only one of them looks at a time. To be imported before the first framework."""
from __future__ import annotations

import threading
from typing import Any

import objc

_one = threading.RLock()                        # one for all: frameworks ask each other
_make = objc.createFrameworkDirAndGetattr


def _one_at_a_time(*, globals_dict: dict[str, Any], **about: Any) -> tuple[Any, Any]:
    names, look = _make(globals_dict=globals_dict, **about)

    def __getattr__(name: str) -> Any:
        with _one:
            return globals_dict[name] if name in globals_dict else look(name)       # somebody else has just found it
    return names, __getattr__


objc.createFrameworkDirAndGetattr = _one_at_a_time
