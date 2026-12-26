"""May we act, and may we listen? What macOS says about it, whether that is true, and how the person gives the permission.

macOS calls the same permission by three names: Accessibility (up to 26), Device Control and Data Access (27.0 to 27.2) and System & App
Protection Override (from 27.3). From 27.3 on a program cannot ask for it any more: no window comes, and we are not in the list either.
The person has to add us with the + button, and to choose "Override System Protections" there. With "Choose Apps", which is offered first,
macOS says that we are trusted and drops every click and key.

What macOS answers may be old: a process keeps the first answer about posting and listening. So in the end only the test counts.
"""
from __future__ import annotations

import platform
import subprocess
from functools import lru_cache
from typing import Any

import HIServices
import Quartz as Q

from .keymap import NAMED
from .quartz import Hands, pointer

PANE = "x-apple.systempreferences:com.apple.preference.security?"
LINKS = {"control": PANE + "Privacy_Accessibility", "listen": PANE + "Privacy_ListenEvent", "screen": PANE + "Privacy_ScreenCapture"}


@lru_cache(maxsize=1)
def version() -> tuple[int, int]:
    """Asked of Apple's own tool: to programs built for an older system macOS may give another number than the true one."""
    try:
        text = subprocess.run(["/usr/bin/sw_vers", "-productVersion"], capture_output=True, text=True, timeout=5).stdout.strip()
    except OSError:
        text = platform.mac_ver()[0]
    major, minor, *_ = (*(text or "0").split("."), "0")
    return int(major), int(minor)


def pane_name(language: str = "en") -> str:
    """What the list is called in the settings of this macOS."""
    v = version()
    if v >= (27, 3):
        return "การข้ามการป้องกันระบบและแอป" if language == "th" else "System & App Protection Override"
    if v >= (27, 0):
        return "Device Control and Data Access"         # TODO the Thai name, from a Mac with 27.0 to 27.2
    return "การช่วยการเข้าถึง" if language == "th" else "Accessibility"


def control() -> str:
    """"all", "some" (only programs that the person has picked: not enough for us) or "none"."""
    try:
        everything = {HIServices.kAXTrustedCheckOptionPrompt: False,
                      HIServices.kAXTrustedCheckOptionTargetBundleIdentifier: HIServices.kAXTrustedCheckTargetAllApplications}
    except AttributeError:                              # before 27.3 there is only all or nothing
        return "all" if HIServices.AXIsProcessTrusted() else "none"
    if HIServices.AXIsProcessTrustedWithOptions(everything):
        return "all"
    return "some" if HIServices.AXIsProcessTrusted() else "none"


def state() -> dict[str, Any]:
    return {"control": control(), "post": bool(Q.CGPreflightPostEventAccess()), "listen": bool(Q.CGPreflightListenEventAccess()), "macos": version()}


def ask() -> None:
    """Let macOS ask the person, where it still does so. Both at once is no use: it shows one question at a time and forgets the other."""
    if version() < (27, 3) and control() == "none":
        HIServices.AXIsProcessTrustedWithOptions({HIServices.kAXTrustedCheckOptionPrompt: True})
    elif not Q.CGPreflightListenEventAccess():
        Q.CGRequestListenEventAccess()


def open_settings(which: str) -> bool:
    from AppKit import NSWorkspace
    from Foundation import NSURL
    return bool(NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(LINKS[which])))


def works(hands: Hands) -> bool:
    """The test: a button that no mouse has goes up without having gone down, and then F20 does. No program takes notice of that, but if
    one of them comes back through the watcher's tap we may post and listen."""
    hands.mouse(Q.kCGEventOtherMouseUp, pointer(), 31)
    if hands.echo.wait("button", 0.4):
        return True
    hands.key(NAMED["F20"], False, 0)
    return hands.echo.wait("key", 0.4)
