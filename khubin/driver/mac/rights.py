"""What macOS lets us do, and the way for the person to allow it.

One permission for mouse, keys and listening to them, called Accessibility, from 27.0 on Device Control and Data Access, from 27.3 on System & App
Protection Override; another one for pictures. "Choose Apps", which 27.3 offers first, is not enough: AXIsProcessTrusted says yes to it, and our clicks
are thrown away all the same. That is why nobody here goes by that function. It must not be asked again and again either: 27.3 writes each such question
of a program that is not allowed down as a request that it has refused.

The questions that may be asked at any time (CGPreflight...) keep their first answer for as long as a process lives. macOS tells everybody when any
permission has changed; then a new process of ours is asked, which gets the true one.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import suppress
from functools import lru_cache
from typing import Any

import Quartz as Q

from ..a11y import PROJECT

PANE = "x-apple.systempreferences:com.apple.preference.security?Privacy_"
PAGES = {"control": "Accessibility", "screen": "ScreenCapture"}
CHANGED = b"com.apple.tcc.access.changed"


def _quick() -> dict[str, Any]:
    now: dict[str, Any] = {"screen": bool(Q.CGPreflightScreenCaptureAccess()), "control": bool(Q.CGPreflightPostEventAccess() and Q.CGPreflightListenEventAccess())}
    if not now["control"]:
        import HIServices
        if HIServices.AXIsProcessTrusted():     # "Choose Apps", see above. This function is only good for telling the two kinds of no apart
            now["why"] = {"control": "some"}
    return now


class _Changes:
    """Has a permission of any program changed since we last asked?"""

    def __init__(self) -> None:
        self._system, self._token = C.CDLL(None), C.c_int(-1)
        self._system.notify_register_check(CHANGED, C.byref(self._token))
        self.any()                              # the first answer is always yes

    def any(self) -> bool:
        news = C.c_int(0)
        self._system.notify_check(self._token, C.byref(news))
        return bool(news.value)


_lock = threading.Lock()
_now: dict[str, Any] = {}
_changes: _Changes | None = None
_changed = 0                    # how often so far
_asked: set[str] = set()


def allowed() -> dict[str, Any]:
    """What is known, at once. When the person has just changed something the answer is right a second later. Shows nothing."""
    global _changes, _changed, _now
    with _lock:
        if _changes is None:
            _changes, _now = _Changes(), _quick()
        elif _changes.any():
            _changed += 1
            threading.Thread(target=_ask_anew, args=(_changed,), name="rights", daemon=True).start()
        if not _now["screen"] and _titles():
            _now = {**_now, "screen": True}
        return dict(_now)


def _ask_anew(n: int) -> None:
    """More than once: the news may come before the answer is right, and there is no other news then."""
    global _now
    for pause in (0, 1, 3):
        time.sleep(pause)
        found = _fresh()
        with _lock:
            if n != _changed:                   # there has been another change since, and somebody else asks about it
                return
            _now = found or _now


def _helper(*words: str) -> subprocess.Popen:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(PROJECT), *filter(None, [os.environ.get("PYTHONPATH")])])}
    return subprocess.Popen([sys.executable, "-m", __name__, *words], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)


def _fresh() -> dict[str, Any] | None:
    process = _helper()
    try:
        return json.loads(process.communicate(timeout=10)[0])
    except (ValueError, subprocess.SubprocessError) as e:
        process.kill()
        print(f"rights: nobody can tell what has changed: {e!r}", file=sys.stderr, flush=True)
        return None


def _titles() -> bool:
    """macOS 26 has been seen to say no although pictures came. The titles of other programs' windows are only there with the permission."""
    from . import whose, windows
    ours = {os.getpid(), *whose.siblings(s.pid for s in windows.on_screen())}
    return any(s.title and s.layer == windows.NORMAL and s.pid not in ours for s in windows.on_screen())


@lru_cache(1)
def version() -> tuple[int, ...]:
    """Asked of Apple's own tool: to programs built for an older system macOS may give another number."""
    text = subprocess.run(["/usr/bin/sw_vers", "-productVersion"], capture_output=True, text=True, timeout=5).stdout.strip()
    return tuple(int(n) for n in text.split(".") if n.isdigit()) or (0,)


def allow(what: str) -> None:
    """Up to 27.2 macOS shows a question that leads to its settings, but only the first time. From 27.3 on it shows nothing: whoever has asked stands
    under "Recently Requested" there for some minutes, so that the person need not look for us on the disk. Asked in another process, because a
    no stays with the process that was told it."""
    if question_is_open():
        return                                  # a second one would only take its place
    _helper("ask", what)
    if what in _asked or what == "control" and version() >= (27, 3):
        subprocess.run(["/usr/bin/open", PANE + PAGES[what]], check=False)
    _asked.add(what)


def question_is_open() -> bool:
    """Does macOS ask the person for a permission or a password at this moment?"""
    from . import whose, windows
    return any(s.layer > windows.NORMAL and whose.program(s.pid).id in whose.ONLY_FOR_THE_PERSON for s in windows.on_screen())


def _ask(what: str) -> None:
    from .mainloop import stay_out_of_the_dock
    stay_out_of_the_dock()
    if what == "control":
        import HIServices
        HIServices.AXIsProcessTrustedWithOptions({HIServices.kAXTrustedCheckOptionPrompt: True})
        return
    import ScreenCaptureKit
    Q.CGRequestScreenCaptureAccess()
    answered = threading.Event()                # a process that ends at once after asking is sometimes left out of the list in the settings
    ScreenCaptureKit.SCShareableContent.getShareableContentWithCompletionHandler_(lambda content, error: answered.set())
    answered.wait(5)


if __name__ == "__main__":
    if sys.argv[1:2] == ["ask"]:
        _ask(sys.argv[2])
    else:
        with suppress(OSError):                 # whoever has asked may be gone
            print(json.dumps(_quick()), flush=True)
    os._exit(0)                                 # a thread of macOS may still be in Python
