"""Whether macOS lets Khubin see and press things in other programs, and the way for the person to allow it.

    scope()              -> "all", "some" or "none", asked anew in a process of its own
    ask()                -> lets macOS know that Khubin wants it, also from a process of its own
    open_settings()      -> shows the page of System Settings where it is allowed
    Watch(on_change)     -> calls back within a moment when the person has changed something there
    screen()             -> True when the screen may be recorded (pictures and the titles of windows)

Until macOS 26 the switch is under Privacy & Security > Accessibility, and `ask()` makes macOS show a question that leads
there. Since macOS 27.3 new programs find it under System & App Protection Override, `ask()` shows nothing at all, and the
person may also allow single programs only. Then AXIsProcessTrusted says yes as soon as one of them is allowed; "some" means
that. See the dossier for the steps a person has to take.

A running process may keep getting the old answer. That is why `scope` starts a new one, as AltTab 11.12 and cua-driver 0.86 do.
It may be any process that Khubin itself has started: macOS looks at the program that is responsible for it, and that is Khubin.
The driver, which clicks and types later, must not even ask by itself while the answer is no: cua-driver keeps its own away from every
such question, because the "no" stays with the process that was told it.

The question for the screen, and the second one that macOS puts after it, are in the module of mac-capture.md.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import select
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Collection

SETTINGS = "x-apple.systempreferences:com.apple.preference.security?Privacy_"        # what AltTab opens, also on macOS 27.3
CHANGED = b"com.apple.tcc.access.changed"       # macOS tells everybody when any permission has changed
SOON = 0.3                                      # seconds; the news comes a moment before the answer is right
US = __spec__.name if __spec__ else "mac.permission"
HERSELF = [sys.executable, "-m", US]
HOME = str(Path(__file__).resolve().parents[US.count(".")])     # where `-m` finds us; the finished program knows that by itself


def scope_here() -> str:
    """The answer that this process gets.

    Not a question to repeat all the time: on macOS 27.3 each of these calls counts as a request that was refused, as long as the
    program is not allowed (the log names universalAccessAuthWarn). Ask at the start and when `Watch` calls."""
    import HIServices as HI
    option = getattr(HI, "kAXTrustedCheckOptionTargetBundleIdentifier", None)          # neither exists before macOS 27.3
    all_ = getattr(HI, "kAXTrustedCheckTargetAllApplications", None)
    if option is None or all_ is None:
        return "all" if HI.AXIsProcessTrusted() else "none"
    if HI.AXIsProcessTrustedWithOptions({option: all_}):
        return "all"
    return "some" if HI.AXIsProcessTrusted() else "none"


def screen_here() -> bool:
    import Quartz
    return bool(Quartz.CGPreflightScreenCaptureAccess())


def _helper(*words: str) -> dict:
    """What a new process of ours answers. ValueError when that does not work."""
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, (HOME, os.environ.get("PYTHONPATH"))))}
    try:
        done = subprocess.run([*HERSELF, *words], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(e) from e
    if done.returncode:
        raise ValueError(done.stderr.decode(errors="replace").strip()[-300:] or f"it ended with {done.returncode}")
    return json.loads(done.stdout)


def fresh() -> dict:
    """{"ax": "all", "screen": True, "fresh": True} from a new process. "fresh": False when that did not work: then nobody knows, it
    counts as no, and the next question may do better. This process does not ask in its place, for the reason given above."""
    try:
        return {**_helper(), "fresh": True}
    except ValueError as e:
        print(f"permission: asking anew does not work: {e}", file=sys.stderr)
        return {"ax": "none", "screen": False, "fresh": False}


def scope() -> str:
    return fresh()["ax"]


def screen(ours: Collection[int] = ()) -> bool:
    """macOS lets the titles of other programs' windows through at the same moment as the pictures, and it blanks them without the
    permission. The question that is meant for this (CGPreflightScreenCaptureAccess) keeps its first answer as long as a process lives.
    `ours`: the other processes of Khubin. Their titles prove nothing, because macOS may tell us those in any case."""
    from .windows import NORMAL, on_screen
    others = (s for s in on_screen() if s.pid != os.getpid() and s.pid not in ours)
    return any(s.title and s.layer == NORMAL for s in others) or fresh()["screen"]


def ask() -> None:
    """Up to macOS 27.2 this opens macOS's own question. From 27.3 on it only puts Khubin into the list "Recently requested" that
    the person sees when they add a program: call it right before `open_settings`.

    This is all that has to be asked: whoever may use accessibility may also send clicks and keys. And one question at a time, please:
    macOS shows one and forgets another that comes with it, so the one for the screen has to wait until this one is settled."""
    try:
        _helper("ask")
    except ValueError as e:
        print(f"permission: macOS was not asked: {e}", file=sys.stderr)


def open_settings(page: str = "Accessibility") -> None:
    """`page`: "Accessibility", which leads to the right page on macOS 27.3 too, or "ScreenCapture", "Automation", "Microphone"."""
    subprocess.run(["/usr/bin/open", SETTINGS + page], check=False)


class Watch(threading.Thread):
    """Calls `on_change()` whenever a permission of any program has changed. Look then with `scope`; it may have been another's.
    macOS says nothing when the answer changes without the person, as it can right after the Mac has started."""

    def __init__(self, on_change: Callable[[], None]):
        super().__init__(name="permission", daemon=True)
        self.on_change = on_change

    def run(self) -> None:
        fd, token = C.c_int(-1), C.c_int(-1)
        try:
            register = C.CDLL("/usr/lib/libSystem.B.dylib").notify_register_file_descriptor
            register.argtypes = [C.c_char_p, C.POINTER(C.c_int), C.c_int, C.POINTER(C.c_int)]
            refused = register(CHANGED, C.byref(fd), 0, C.byref(token))
        except (OSError, AttributeError) as e:
            refused = e
        if refused:
            print(f"permission: macOS does not tell when something changes ({refused})", file=sys.stderr)
            return
        while os.read(fd.value, 4):
            time.sleep(SOON)
            while select.select([fd.value], [], [], 0)[0]:      # several changes at once are one piece of news
                os.read(fd.value, 4)
            self.on_change()


if __name__ == "__main__":
    if sys.argv[1:] == ["ask"]:
        import HIServices
        HIServices.AXIsProcessTrustedWithOptions({HIServices.kAXTrustedCheckOptionPrompt: True})
        print("{}")
    else:
        print(json.dumps({"ax": scope_here(), "screen": screen_here()}))
