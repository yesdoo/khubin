"""Installed programs and their windows: which belongs to which, which one the person has chosen for something, and starting them.

What is asked of a system about programs in driver/system.py. apps_files knows what is installed, terminals the processes.

Programs are started by macOS itself (/usr/bin/open), not by us: so they belong to nobody but the person, they come to the front, and
their permissions are asked in their own name.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
import threading
import time
from functools import lru_cache
from typing import Any, Callable, Sequence

from ..system import Window
from . import a11y_api as ax
from . import apps_files, terminals
from .apps_files import Program, programs  # noqa: F401  (one of the things that are asked for here)
from .terminals import cpu_seconds  # noqa: F401

# What our own process has set for itself and a program of the person must not inherit. `open` does hand it on.
PRIVATE = re.compile(r"PYTHON|VIRTUAL_ENV$|DYLD_|__CF|_MEIPASS|_PYI_|RESOURCEPATH$|ARGVZERO$|EXECUTABLEPATH$|OBJC_|PYOBJC|ORT_|KHUBIN_")
# Files that run something when they are opened, or lead to another place.
RUNS = re.compile(r"\.(?:app|command|tool|terminal|sh|zsh|bash|py|pyw|pl|rb|scpt|scptd|applescript|workflow|wflow|action|pkg|mpkg|dmg|jar|jnlp|prefpane|saver|"
                  r"kext|plugin|bundle|osax|inetloc|fileloc|webloc|url|vncloc|afploc|ftploc|shortcut|mobileconfig|provisionprofile|xip)$", re.I)
FINDER = "com.apple.finder"
# A second copy of these hands its wish over to the one that runs already, and ends.
HANDS_OVER = re.compile(r"com\.google\.Chrome|org\.chromium\.|com\.microsoft\.(?:edgemac|VSCode)|com\.brave\.|com\.vivaldi\.|"
                        r"com\.operasoftware\.|org\.mozilla\.firefox", re.I)
# In these the first entry of a menu with Cmd+N opens one more window. In Mail it writes a message, in Calendar it makes an event.
NEW_IS_CMD_N = {FINDER, "com.apple.Safari", "com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty", "com.apple.TextEdit"}
ANSWERS = 1.0           # seconds for a program to answer when we look for its menu


# ------------------------------------------------------------------ which one


def owners(window: Window, programs: dict[str, Program]) -> set[str]:
    """The id of the program that this window belongs to. The folder of its process tells what the window does not."""
    if known := {n for n in window.names if n in programs}:
        return known
    b = apps_files.read(apps_files.around(terminals.path(window.pid)))
    return {b.id} & set(programs) if b else set()


def is_browser(window: Window) -> bool:
    return any("WebBrowser" in programs()[id_].categories for id_ in owners(window, programs()))


def is_terminal(window: Window) -> bool:
    return bool(terminals.LOOKS.search(window.app)) or not apps_files.TERMINALS.isdisjoint(window.names)


def in_front_of_terminal(window: Window) -> str | None:
    return terminals.in_front(window.pid)


def default_for(what: str) -> str:
    from AppKit import NSWorkspace
    from Foundation import NSURL
    space = NSWorkspace.sharedWorkspace()
    if what.startswith("/"):
        found = space.URLForApplicationToOpenURL_(NSURL.fileURLWithPath_(what))
    elif what == "inode/directory":
        return FINDER
    elif "/" in what:
        kind = _types().typeWithMIMEType_(what)
        found = space.URLForApplicationToOpenContentType_(kind) if kind else None
    else:
        address = NSURL.URLWithString_(f"{what}://example.com/" if what in ("http", "https") else f"{what}:someone@example.com")
        found = space.URLForApplicationToOpenURL_(address) if address else None
    b = apps_files.read(str(found.path())) if found else None
    return b.id if b else ""


@lru_cache(1)
def _types() -> Any:
    """UTType. All it takes and gives are objects, so it needs no package of PyObjC of its own."""
    import objc
    objc.loadBundle("UniformTypeIdentifiers", {}, bundle_path="/System/Library/Frameworks/UniformTypeIdentifiers.framework", scan_classes=False)
    return objc.lookUpClass("UTType")


def runs_code(path: str) -> bool:
    """macOS runs a script or a program without an ending in Terminal, when the file is marked as one that may run. The file itself is not looked
    into: Khubin would read in the person's Downloads or Documents then, and macOS would ask them, in the middle of a request, whether it may."""
    if RUNS.search(path.rstrip("/")):
        return True
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return False
    if not stat.S_ISREG(mode) or not mode & 0o111:
        return False
    # On sticks and network drives every file is marked so. There the ending has to tell.
    kind = _types().typeWithFilenameExtension_(os.path.splitext(path)[1][1:] or "-")
    return kind is None or bool(kind.isDynamic())


# ------------------------------------------------------------------ starting


def start(program: Program, addresses: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None:
    """See System.start. A program that runs already comes to the front with this, and most make a window when they have none."""
    if not os.path.isdir(program.exec):
        raise OSError(f"{program.exec} is no longer there")
    threading.Thread(target=_start, args=(program, tuple(addresses), new, failed), name="open", daemon=True).start()


def _start(p: Program, addresses: tuple[str, ...], new: bool, failed: Callable[[], None]) -> None:
    """`open` ends when the program has said that it is there. Before the first start of one from the Internet macOS asks the person, and
    until they have answered it waits as well."""
    env = {k: v for k, v in os.environ.items() if not PRIVATE.match(k)}
    try:
        done = subprocess.run(["/usr/bin/open", *order(p, addresses, new)], env=env, stdin=subprocess.DEVNULL, capture_output=True)
        trouble = done.stderr.decode(errors="replace")[:300].strip() if done.returncode else ""
        if not done.returncode and new and p.id in NEW_IS_CMD_N and not _one_more(p.id):
            trouble = "it has no entry for a new window in its menus"
    except OSError as e:
        trouble = str(e)
    if trouble:
        print(f"apps: {p.id}: {trouble}", file=sys.stderr, flush=True)
        failed()


def order(p: Program, addresses: tuple[str, ...] = (), new: bool = False) -> list[str]:
    """What `open` is told."""
    if new and HANDS_OVER.match(p.id):
        return ["-n", "-a", p.exec, "--args", "--new-window", *addresses]
    return ["-a", p.exec, *addresses]


def _one_more(id_: str) -> bool:
    """Press the entry of its menus that has Cmd+N. A key would go to whatever has the keyboard just then, and be another one on another layout."""
    from AppKit import NSRunningApplication
    until = time.monotonic() + 3 * ANSWERS
    while time.monotonic() < until:
        for running in NSRunningApplication.runningApplicationsWithBundleIdentifier_(id_):
            app = ax.app(running.processIdentifier())
            ax.patience(ANSWERS, app)
            try:
                bar = ax.get(app, "AXMenuBar")
                for menu in (ax.some(bar, "AXChildren", 1, 3) or [] if bar is not None else []):       # not the one with the apple
                    if (entry := _with_cmd_n(menu)) is not None:
                        return ax.act(entry, "AXPress")
            except (ax.NoAnswer, ax.NotAllowed):
                pass
        time.sleep(0.1)
    return False


def _with_cmd_n(menu: Any, deeper: int = 1) -> Any:
    """Terminal has it one level deeper: Shell > New Window > New Window with Profile."""
    for inside in ax.some(menu, "AXChildren", 0, 1) or []:
        for entry in ax.some(inside, "AXChildren", 0, 60) or []:
            said = ax.several(entry, ("AXMenuItemCmdChar", "AXMenuItemCmdModifiers"))
            if said.get("AXMenuItemCmdChar") == "N" and said.get("AXMenuItemCmdModifiers") == 0:
                return entry
            if deeper and (found := _with_cmd_n(entry, deeper - 1)) is not None:
                return found
    return None
