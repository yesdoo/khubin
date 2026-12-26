"""One of our web pages, whatever shows it: what it may load, and the messages between it and Python.

The pages come from the folder web/ through a scheme of our own, so there is no port and no network. They may load
nothing else, go nowhere else and store nothing. Text always travels as data (JSON in an argument), never as part of a
script.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, NamedTuple

from .system import Kit, View, log

WEB = Path(__file__).resolve().parent / "web"
SCHEME = "khubin"
HOME = SCHEME + "://ui/"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".woff2": "font/woff2"}
FORGIVEN = 60_000                           # ms after which a page that broke down once counts as healthy again


def policy(source: str = SCHEME + ":") -> str:
    """What a page may load. source: where it comes from, for a view that cannot have our scheme."""
    return f"default-src 'none'; script-src {source}; style-src {source}; font-src {source}; base-uri 'none'; form-action 'none'"


POLICY = policy()


class File(NamedTuple):
    data: bytes
    type: str


def served(path: str) -> File | None:
    """What a page gets when it asks for this path. None for anything that is not ours: the view then answers that there is no such thing."""
    name = path.lstrip("/")
    # Compared with what is there instead of joined to a path, so that nothing outside web/ can be asked for.
    file = next((f for f in WEB.rglob("*") if f.is_file() and f.relative_to(WEB).as_posix() == name), None)
    if file is None or file.suffix not in TYPES:
        log(f"a page asked for {name!r}, which is not there")
        return None
    return File(file.read_bytes(), TYPES[file.suffix])


def address(name: str) -> str:
    """Where this page is. Its view goes there and nowhere else: no links, no new windows, no file dropped onto it."""
    return HOME + name + ".html"


class Page:
    """`receive(name, data)` is called for every message of the page; `lost()` when it had to be loaded again. For `exact` and
    `ink` see View in system.py."""

    def __init__(self, kit: Kit, view: type[View], name: str, receive: Callable[[str, dict], None], lost: Callable[[], None], *,
                 exact: bool = False, ink: bool = False):
        self.name, self._kit, self._receive, self._lost = name, kit, receive, lost
        self._waiting: list[str] | None = []                # messages for a page that is still loading
        self._crashes = 0
        self.view = view(name, self._heard, self._died, exact=exact, ink=ink)
        self.view.load()

    def send(self, event: str, /, **p: Any) -> None:
        text = json.dumps({"e": event, "p": p}, ensure_ascii=False)
        if self._waiting is not None:
            self._waiting.append(text)
        else:
            self.view.tell(text)

    def _heard(self, text: str) -> None:
        try:
            m = json.loads(text)
            event, p = m["e"], m.get("p") or {}
        except (ValueError, KeyError, TypeError) as e:
            log(f"{self.name}: a message nobody understands: {e}")
            return
        if event == "ready":
            waiting, self._waiting = self._waiting or [], None
            for text in waiting:
                self.view.tell(text)
        elif event == "problem":
            log(f"{self.name}: {p.get('text')}")
            return
        self._receive(event, p)

    def _died(self, why: str) -> None:
        """The page runs in a process of its own. If that dies, load the page again and tell it everything."""
        self._crashes += 1
        log(f"{self.name}: the page's process ended ({why}), attempt {self._crashes}")
        self._waiting = []
        if self._crashes > 3:                               # the core starts a fresh ui
            log("the page does not stay alive")
            os._exit(1)                                     # see __main__.py
        self._kit.after(FORGIVEN, self._forgive)
        self.view.load()
        self._lost()

    def _forgive(self) -> None:
        self._crashes = max(0, self._crashes - 1)
