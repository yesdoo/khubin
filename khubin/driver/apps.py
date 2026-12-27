"""Finds and starts programs, and opens addresses: what is meant, and what is allowed.

    apps = Apps(here)
    apps.find("เครื่องคิดเลข")      -> [{"name": "Calculator", "id": "org.gnome.Calculator", "exec": "gnome-calculator"}]
    apps.launch("chrome")          -> starts it, or brings its window to the front when it has one
    apps.launch("new chrome")      -> one more window
    apps.open_url("https://...")   -> in the person's own browser

`launch` raises NoApp when nothing fits well: starting something unrelated is worse than asking. Every call makes a Screen of
its own, so all of this may be called from any thread.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Hashable, Iterable
from urllib.parse import quote, unquote, urlsplit
from urllib.request import url2pathname

from .apps_names import Book
from .stop import Refused

if TYPE_CHECKING:
    from .system import Program, Screen, System, Window

OURSELVES = "khubin"
ON_ITS_WAY = 12.0       # seconds in which a program that was started may still show its window
WITHOUT_KEYBOARD = 0.4  # seconds until a new window that did not get the keyboard is given it
PAGES = (".html", ".htm", ".xhtml", ".xht")
# What the person is at: when that is still the same once the window of a program has come, it is given the keyboard.
At = Callable[["Screen"], Hashable]


class NoApp(Exception):
    """No installed program is certainly the one that was meant. `suggestions` are names that come near."""

    def __init__(self, query: str, suggestions: Iterable[str] = ()):
        self.query, self.suggestions = query, list(suggestions)[:5]
        near = f"; similar: {', '.join(self.suggestions)}" if self.suggestions else ""
        super().__init__(f"no program fits {query[:80]!r}{near}")


class BadAddress(Refused, ValueError):
    """An address that is never opened."""

    def __init__(self, message: str):
        super().__init__("bad", message)


class Apps:
    def __init__(self, here: System):
        self._here = here
        self._book: tuple[dict[str, Program], Book] | None = None
        self._begun: dict[str, float] = {}      # id of a program -> when it was started last

    # ---------------------------------------------------------------- finding

    def names(self) -> Book:
        """The names of what is installed; made again when that has changed."""
        now = self._here.programs()
        if self._book is None or self._book[0] is not now:
            self._book = now, Book({id_: p for id_, p in now.items() if id_ != OURSELVES})
        return self._book[1]

    def find(self, query: str = "", limit: int = 5) -> list[dict]:
        """Programs that could be meant, the likeliest first: the one that `launch` would take. Without a query: all by name."""
        fitting, _, opens = self.names().sure(query)
        found = dict.fromkeys([*([self._choose(fitting, opens, [])[0]] if fitting else []), *(g.program for g in self.names().like(query, max(0, limit)))])
        return [{"name": p.name, "id": p.id, "exec": p.exec} for p in list(found)[:max(0, limit)]]

    def launch(self, query: str, at: At | None = None) -> dict:
        """Start a program, or bring it to the front when it has a window. `query` is a name in Thai or English or an id.
        `window_comes` tells whether a window is to be expected."""
        fitting, new, opens = self.names().sure(query)
        if not fitting:
            raise NoApp(query, dict.fromkeys(p["name"] for p in self.find(query, 8)))
        self._here.leave_overview()
        with closing(self._here.Screen()) as screen:
            p, its = self._choose(fitting, opens, screen.windows())
            if its and not new:
                screen.activate(its[0].id)
            elif its or time.monotonic() - self._begun.get(p.id, -ON_ITS_WAY) >= ON_ITS_WAY:       # else asked twice: it is still starting
                self._start(screen, p, new=bool(its), at=at)
        return {"name": p.name, "id": p.id, "already_running": bool(its), "window_comes": new or not its}

    def _choose(self, fitting: list[Program], opens: str, shown: list[Window]) -> tuple[Program, list[Window]]:
        """Several may fit: two versions of LibreOffice, or five browsers. The person's own choice comes first, then the one
        that is open, then the one the menu lists first."""
        have = {p.id: self._windows_of(p, shown) for p in fitting}
        chosen = self._here.default_for(opens) if opens and len(fitting) > 1 else ""
        p = min(fitting, key=lambda p: (p.id != chosen, not have[p.id]))
        return p, have[p.id]

    def _windows_of(self, p: Program, shown: list[Window]) -> list[Window]:
        """The windows of a program, topmost first."""
        all_ = self._here.programs()
        return [w for w in shown if p.id in self._here.owners(w, all_)]

    # ---------------------------------------------------------------- starting

    def _start(self, screen: Screen, p: Program, urls: tuple[str, ...] = (), new: bool = False, at: At | None = None) -> None:
        self._begun[p.id] = begun = time.monotonic()
        before = at(screen) if at else None
        try:
            self._here.start(p, urls, new, lambda: self._begun.pop(p.id, None))         # there will be no window; it may be tried again
        except (OSError, ValueError) as e:              # the second: what the system knows of it makes no sense
            self._begun.pop(p.id, None)
            print(f"apps: cannot start {p.id}: {e}", file=sys.stderr)
            raise NoApp(p.name) from e
        threading.Thread(target=self._see_come, args=(p, begun, (lambda s: at(s) == before) if at and not new else None), name="app comes", daemon=True).start()

    def _see_come(self, p: Program, begun: float, waits_for_it: Callable[[Screen], bool] | None) -> None:
        """Once its window has been there it is not on its way any more: whoever closes it may ask for it again at once. GNOME opens
        some without the keyboard, such as LibreOffice and the terminal, and only says that they are ready. The person has asked for
        this one, and would write into the program behind it."""
        screen, all_ = None, self._here.programs()
        try:
            while not time.sleep(0.2) and self._begun.get(p.id) == begun and time.monotonic() - begun < ON_ITS_WAY:
                screen = screen or self._here.Screen()
                its = [w for w in screen.windows() if p.id in self._here.owners(w, all_)]
                if its:
                    self._begun.pop(p.id, None)
                    time.sleep(WITHOUT_KEYBOARD)
                    if waits_for_it and waits_for_it(screen) or self._below_others(screen, its):
                        screen.activate(its[0].id)
        finally:
            if screen:
                screen.close()

    @staticmethod
    def _below_others(screen: Screen, its: list[Window]) -> bool:
        """It has the keyboard, but another program covers it: GNOME does that to Chrome."""
        first = next((w.id for w in screen.windows() if OURSELVES not in w.app.lower()), 0)
        return screen.active() == its[0].id != first

    # ---------------------------------------------------------------- addresses

    def open_url(self, address: str, at: At | None = None) -> dict:
        """Open a web or mail address, or a file in the person's home folder. Raises BadAddress for anything else."""
        url = checked(address, self._here)
        p = self._opener(url)
        if p is None:
            raise NoApp("web browser" if url.startswith("http") else url.split(":", 1)[0])
        self._here.leave_overview()
        with closing(self._here.Screen()) as screen:
            its = self._windows_of(p, screen.windows())
            if its:
                screen.activate(its[0].id)              # the page opens in the window that was in front last
            self._start(screen, p, (url,), at=at)
        return {"name": p.name, "id": p.id, "already_running": bool(its), "window_comes": not its}

    def _opener(self, url: str) -> Program | None:
        """The program the person has chosen for this. A page is always shown by a browser: other programs have the habit of
        making themselves the one for addresses and pages."""
        if what := local(url):
            web = what.lower().endswith(PAGES) and not os.path.isdir(what)
        else:
            what = url.split(":", 1)[0].lower()
            web = what in ("http", "https")
        p = self._here.programs().get(self._here.default_for("https" if web else what))
        if web and (p is None or "WebBrowser" not in p.categories):
            p = next(iter(self.names().sure("web browser")[0]), None)
        return p


def checked(address: str, here: System) -> str:
    """The address in full and without anything a program could take for something else. Raises BadAddress."""
    s = address.strip()
    if not s or len(s) > 8000 or re.search(r"[\x00-\x1f\x7f]", s):
        raise BadAddress("this is not an address")
    if re.match(r"(?:localhost|\d{1,3}(?:\.\d{1,3}){3}|\[[0-9a-f:]+\])(?::\d+)?(?:[/?#]|$)", s, re.I):
        s = "http://" + s
    elif re.match(r"(?:[\wั-๎-]+\.)+[^\W\d_]{2,}\.?(?::\d+)?(?:[/?#]|$)", s) and not s.startswith("-"):      # Thai vowels and tone marks are no \w
        s = "https://" + s
    try:
        parts = urlsplit(s)
        host = parts.hostname or ""
        if not host.isascii():
            s = s.replace(host, host.encode("idna").decode(), 1)
        s.encode()                          # half a letter cannot be sent
    except ValueError as e:                 # a UnicodeError is one too
        raise BadAddress(f"this is not an address: {e}") from None
    scheme = parts.scheme.lower()
    if scheme in ("http", "https"):
        if not re.match(r"[\w\[]", host) and not re.match(r"[0-9a-f:]+$", host) or re.search(r"\s", host):
            raise BadAddress("this web address names no site")
        if "@" in parts.netloc:             # it would sign the person in, and https://bank.com@other.com/ is no bank
            raise BadAddress("addresses with a name or a password in them are not opened")
    elif scheme == "mailto":
        if not parts.path or parts.path.startswith("-") or "attach" in unquote(parts.query + parts.fragment).lower():
            raise BadAddress("this mail address names nobody, or wants to add a file")
    elif scheme == "file":
        return _own_file(s, host, here)
    else:
        raise BadAddress(f"addresses of the kind {scheme or s[:20]!r} are not opened")
    return quote(s, safe="%/:?#[]@!$&'()*+,;=-._~|")


def _own_file(url: str, host: str, here: System) -> str:
    """Only what the person sees in their own folder: not the system's files, and not the hidden folders, which hold keys
    and sign-ins. Nothing that would run."""
    if host not in ("", "localhost"):
        raise BadAddress("files of other computers are not opened")
    try:
        path = local(url)
    except OSError:                         # newer Pythons do not take a name of a computer for a folder
        path = "\0"
    if "\0" in path:
        raise BadAddress("this is not a file")
    path, home = os.path.realpath(path), os.path.realpath(Path.home())
    if path != home and not path.startswith(home + os.sep):
        raise BadAddress("only files in the home folder are opened")
    if any(part.startswith(".") for part in path[len(home):].split(os.sep)) or here.hides(path):
        raise BadAddress("hidden files are not opened")
    if not os.path.exists(path):
        raise BadAddress("there is no such file")
    if not os.path.isdir(path) and here.runs_code(path):
        raise BadAddress("programs are not started this way")
    return Path(path).as_uri()


def local(url: str) -> str:
    """The path a file address stands for, "" for any other address."""
    parts = urlsplit(url)
    return url2pathname(parts.path) if parts.scheme == "file" else ""
