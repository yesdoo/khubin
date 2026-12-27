"""The few accessibility calls with which a window is brought to the front. Each is a message to its program, which may hang."""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import HIServices as HI
import objc

PATIENCE = 0.25                 # seconds that a program gets for each answer; else it would be six
OK = 0


def app(pid: int) -> Any:
    HI.AXUIElementSetMessagingTimeout(HI.AXUIElementCreateSystemWide(), PATIENCE)       # counts for all calls of this process
    return HI.AXUIElementCreateApplication(pid)


def get(element: Any, name: str) -> Any:
    """None when there is no such thing, or no answer."""
    wrong, value = HI.AXUIElementCopyAttributeValue(element, name, None)
    return value if wrong == OK else None


def put(element: Any, name: str, value: Any) -> bool:
    return HI.AXUIElementSetAttributeValue(element, name, value) == OK


def lift(window: Any) -> bool:
    return HI.AXUIElementPerformAction(window, "AXRaise") == OK


@lru_cache(1)
def _number_of() -> Any:
    """Which window of the window server an element is. Apple does not document it; every tool for windows uses it."""
    found: dict[str, Any] = {}
    bundle = objc.loadBundle("ApplicationServices", {}, bundle_path="/System/Library/Frameworks/ApplicationServices.framework", scan_classes=False)
    objc.loadBundleFunctions(bundle, found, [("_AXUIElementGetWindow", b"i^{__AXUIElement=}o^I")])      # skips what is not there
    return found.get("_AXUIElementGetWindow")


def number(window: Any) -> int:
    ask = _number_of()
    wrong, value = ask(window, None) if ask else (1, 0)
    return int(value) if wrong == OK else 0


def window(program: Any, id: int) -> Any:
    for name in ("AXFocusedWindow", "AXMainWindow"):
        if (w := get(program, name)) is not None and number(w) == id:
            return w
    return next((w for w in get(program, "AXWindows") or () if number(w) == id), None)
