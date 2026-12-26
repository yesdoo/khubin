"""A message in the corner of the screen, from Khubin itself.

    ready(when)              asks the person once whether Khubin may do that; `when(True)` or `when(False)` comes later
    show("Done", "...")      False when macOS cannot show it, and then the bar has to say it

Only the main process of a finished program can do this: macOS takes the name and the icon from the bundle, and
UNUserNotificationCenter ends a process that has none with an exception. So it is not even touched then. The answers come on
threads of macOS and need the main run loop, which the process with the bar has.
"""
from __future__ import annotations

import sys
import uuid
from typing import Callable

from .login import ID


def _center() -> object | None:
    from Foundation import NSBundle
    if NSBundle.mainBundle().bundleIdentifier() != ID:          # started from the source: the bundle is Python's own (org.python.python)
        return None
    from UserNotifications import UNUserNotificationCenter
    return UNUserNotificationCenter.currentNotificationCenter()


def ready(when: Callable[[bool], None]) -> None:
    center = _center()
    if center is None:
        return when(False)
    import UserNotifications as UN

    def answered(granted: bool, error: object) -> None:         # has to return None: anything else ends the process (seen on real Macs)
        if error:
            print(f"notify: {error}", file=sys.stderr)
        when(bool(granted))
    center.requestAuthorizationWithOptions_completionHandler_(UN.UNAuthorizationOptionAlert | UN.UNAuthorizationOptionSound, answered)


def show(title: str, text: str = "", sound: bool = False) -> bool:
    center = _center()
    if center is None:
        return False
    import UserNotifications as UN
    content = UN.UNMutableNotificationContent.alloc().init()
    content.setTitle_(title)
    content.setBody_(text)
    if sound:
        content.setSound_(UN.UNNotificationSound.defaultSound())
    request = UN.UNNotificationRequest.requestWithIdentifier_content_trigger_(str(uuid.uuid4()), content, None)       # None: at once

    def done(error: object) -> None:
        if error:
            print(f"notify: {error}", file=sys.stderr)
    center.addNotificationRequest_withCompletionHandler_(request, done)
    return True
