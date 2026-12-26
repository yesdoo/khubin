"""Finds, starts and ends programs, and opens addresses, on a Mac.

    find("เครื่องคิดเลข")       -> [{"name": "Calculator", "id": "com.apple.calculator", "exec": "/System/Applications/Calculator.app"}]
    launch("เครื่องคิดเลข")     -> starts it, or brings its window to the front when it has one
    launch("new chrome")      -> one more window
    open_url("https://...")   -> in the person's own browser
    end("com.apple.TextEdit") -> asks it to quit; it may still want to know whether to save

Programs are started by macOS itself (/usr/bin/open), not by us: so they belong to nobody but the person, they come to the
front, and their permissions are asked in their own name. `open` answers when macOS has taken the order. That the window has
come is seen in the list of windows.
"""
from __future__ import annotations

import mimetypes
import os
import re
import stat
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Hashable, Iterable
from urllib.parse import unquote, urlsplit

from . import apps_files, bundles, known, windows
from .apps_files import Program

OPEN = "/usr/bin/open"
OURSELVES = "app.khubin.Khubin"         # whatever the id of the finished program will be
ON_ITS_WAY = 12.0                       # seconds in which a program that was started may still show its window
WITHOUT_KEYBOARD = 0.4                  # seconds until a new window that is not in front is brought there
# What our own process has set for itself and a program of the person must not inherit. `open` does hand it on (its manual says so).
PRIVATE = re.compile(r"PYTHON|VIRTUAL_ENV$|DYLD_|__CF|_MEIPASS|_PYI_|RESOURCEPATH$|ARGVZERO$|EXECUTABLEPATH$|OBJC_|PYOBJC|ORT_|KHUBIN_")
# Files that run something when they are opened.
RUNS = re.compile(r"\.(?:app|command|tool|terminal|sh|zsh|bash|py|pl|rb|scpt|scptd|applescript|workflow|action|pkg|mpkg|dmg|jar|prefpane|"
                  r"saver|kext|plugin|bundle|inetloc|fileloc|webloc|url|vncloc|afploc|ftploc|shortcut|mobileconfig|provisionprofile|xip|wflow|osax|jnlp)$", re.I)
At = Callable[[], Hashable]

_begun: dict[str, float] = {}           # id of a program -> when it was started last
_book: tuple[dict[str, Program], Any] | None = None


class NoApp(Exception):
    """No installed program is certainly the one that was meant. `suggestions` are names that come near."""

    def __init__(self, query: str, suggestions: Iterable[str] = ()):
        self.query, self.suggestions = query, list(suggestions)[:5]
        near = f"; similar: {', '.join(self.suggestions)}" if self.suggestions else ""
        super().__init__(f"no program fits {query[:80]!r}{near}")


def _names() -> Any:
    global _book
    from khubin.driver import apps_names
    now = apps_files.programs()
    if _book is None or _book[0] is not now:
        apps_names.KINDS = known.with_ids(apps_names.KINDS) if _book is None else apps_names.KINDS
        _book = now, apps_names.Book({id_: p for id_, p in now.items() if id_ != OURSELVES})
    return _book[1]


def find(query: str = "", limit: int = 5) -> list[dict]:
    """Programs that could be meant, the likeliest first: the one that `launch` would take. Without a query: all by name."""
    fitting, _, opens = _names().sure(query)
    found = dict.fromkeys([*([_choose(fitting, opens, [])[0]] if fitting else []), *(g.program for g in _names().like(query, max(0, limit)))])
    return [{"name": p.name, "id": p.id, "exec": p.exec} for p in list(found)[:max(0, limit)]]


def _choose(fitting: list[Program], opens: str, shown: list[windows.Window]) -> tuple[Program, list[windows.Window]]:
    """Several may fit, five browsers for instance. The person's own choice comes first, then the one that is open."""
    have = {p.id: [w for w in shown if w.app_id == p.id] for p in fitting}
    chosen = default_for(opens) if opens and len(fitting) > 1 else ""
    p = min(fitting, key=lambda p: (p.id != chosen, not have[p.id]))
    return p, have[p.id]


# ------------------------------------------------------------------ starting


def launch(query: str, at: At | None = None, press: Callable[[str], None] | None = None) -> dict:
    """`press("cmd+n")` is how some programs are made to open one more window. `window_comes` tells whether one is to be expected."""
    fitting, new, opens = _names().sure(query)
    if not fitting:
        raise NoApp(query, dict.fromkeys(p["name"] for p in find(query, 8)))
    p, its = _choose(fitting, opens, windows.windows())
    if its and (not new or p.id in known.NEW_WINDOW_KEYS):
        new = bool(new and press and windows.activate(its[0].xid))
        press(known.NEW_WINDOW_KEYS[p.id]) if new else windows.activate(its[0].xid)
    elif its or time.monotonic() - _begun.get(p.id, -ON_ITS_WAY) >= ON_ITS_WAY:        # else asked twice: it is still starting
        _start(p, new=bool(its), at=at)
    return {"name": p.name, "id": p.id, "already_running": bool(its), "window_comes": new or not its}


def _start(p: Program, urls: tuple[str, ...] = (), new: bool = False, at: At | None = None) -> None:
    _begun[p.id] = begun = time.monotonic()
    before = at() if at else None
    if not _open(_order(p, urls, new)):
        _begun.pop(p.id, None)
        raise NoApp(p.name)
    waits = (lambda: at() == before) if at and not new else None
    threading.Thread(target=_see_come, args=(p, begun, waits), name="app comes", daemon=True).start()


def _order(p: Program, urls: tuple[str, ...], new: bool) -> list[str]:
    """What `open` is told. Programs go by their ids, so it does not matter where they lie. Of two copies of a program macOS then takes the
    one it knows best; that is also what the person gets from the Dock."""
    if new and known.sort_of(p.id, p.file) in ("chromium", "gecko") and "WebBrowser" in p.categories:
        # A second copy hands its wish over to the browser that runs already, and ends.
        return ["-n", "-b", p.id, "--args", "--new-window", *urls]
    # A program that runs already comes to the front with this, and makes a window when it has none.
    return ["-b", p.id, *urls]


def _open(order: list[str]) -> bool:
    env = {k: v for k, v in os.environ.items() if not PRIVATE.match(k)}
    try:
        done = subprocess.run([OPEN, *order], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"apps: open {order[:3]}: {e}", file=sys.stderr)
        return False
    if done.returncode:
        print(f"apps: open {order[:3]}: {done.stderr.decode(errors='replace')[:300]}", file=sys.stderr)
    return done.returncode == 0


def _see_come(p: Program, begun: float, waits_for_it: Callable[[], bool] | None) -> None:
    """Once its window has been there it is not on its way any more: whoever closes it may ask for it again at once. The person
    has asked for this one, and would write into the program behind it."""
    while not time.sleep(0.2) and _begun.get(p.id) == begun and time.monotonic() - begun < ON_ITS_WAY:
        its = [w for w in windows.windows() if w.app_id == p.id]
        if its:
            _begun.pop(p.id, None)
            time.sleep(WITHOUT_KEYBOARD)
            if waits_for_it and waits_for_it() and windows.front_pid() != its[0].pid:
                windows.activate(its[0].xid)


# ------------------------------------------------------------------ the person's own choices


def default_for(type_: str) -> str:
    """The id of the program that macOS opens a kind of address or file with: "x-scheme-handler/https", "text/plain"."""
    from AppKit import NSWorkspace
    from Foundation import NSURL
    space = NSWorkspace.sharedWorkspace()
    if type_ == "inode/directory":
        return known.FINDER
    if type_.startswith("x-scheme-handler/"):
        scheme = type_.split("/", 1)[1]
        example = NSURL.URLWithString_(f"{scheme}://example.com/" if scheme.startswith("http") else f"{scheme}:someone@example.com")
        url = space.URLForApplicationToOpenURL_(example)
    else:
        from UniformTypeIdentifiers import UTType
        kind = UTType.typeWithMIMEType_(type_)
        url = space.URLForApplicationToOpenContentType_(kind) if kind else None
    b = bundles.read(str(url.path())) if url else None
    return b.id if b else ""


def open_url(url: str, at: At | None = None) -> dict:
    """`url` has been through `checked` (khubin/driver/apps.py). A page is always shown by a browser."""
    web = url.startswith(("http://", "https://"))
    path = unquote(urlsplit(url).path) if url.startswith("file:") else ""
    if path and runs_something(path):
        raise NoApp(path)
    if web:
        p = apps_files.programs().get(default_for("x-scheme-handler/https"))
        if p is None or "WebBrowser" not in p.categories:
            p = next(iter(_names().sure("web browser")[0]), None)
        if p is None:
            raise NoApp("web browser")
        its = [w for w in windows.windows() if w.app_id == p.id]
        _start(p, (url,), at=at)
        return {"name": p.name, "id": p.id, "already_running": bool(its), "window_comes": not its}
    if not _open([url]):
        raise NoApp(url.split(":", 1)[0])
    return {"name": "", "id": "", "already_running": False, "window_comes": True}


def runs_something(path: str) -> bool:
    """macOS runs a script or a program without an ending in Terminal, when the file is marked as one that may run. That is not what "open
    this file" means. The file itself is not looked into: Khubin would read in the person's Downloads or Documents then, and macOS would
    ask them, in the middle of a request, whether it may. `open` needs no such permission."""
    if RUNS.search(path.rstrip("/")):
        return True
    try:
        mode = os.stat(path).st_mode
    except OSError:
        return False
    # On sticks and network drives every file is marked so. There the ending has to tell.
    return stat.S_ISREG(mode) and bool(mode & 0o111) and not _is_known(os.path.splitext(path)[1])


def _is_known(ending: str) -> bool:
    """Does macOS know files with this ending (".pdf")?"""
    if len(ending) < 2:
        return False
    try:
        from UniformTypeIdentifiers import UTType
    except ImportError:
        return mimetypes.guess_type("x" + ending)[0] is not None
    kind = UTType.typeWithFilenameExtension_(ending[1:])
    return bool(kind and not kind.isDynamic())


# ------------------------------------------------------------------ ending


def end(id_: str) -> bool:
    """True when it has been asked. Whether it goes is up to the program: it may ask the person about unsaved work."""
    from AppKit import NSRunningApplication
    asked = [app.terminate() for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(id_)]
    return bool(asked) and all(asked)
