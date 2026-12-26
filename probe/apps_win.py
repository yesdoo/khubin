"""Finds and starts programs on Windows, and opens addresses and files. The same functions and answers as driver/apps.py:

    find("เครื่องคิดเลข")      -> [{"name": "เครื่องคิดเลข", "id": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", ...}]
    launch("chrome")          -> starts it, or brings its window to the front when it has one
    launch("new chrome")      -> one more window
    open_url("https://...")   -> in the person's own browser; also "C:\\Users\\me\\Documents\\letter.docx"

What people call programs is in apps_names.py and which addresses are never opened in apps_address.py: both are the same on every system.
All of this may be called from any thread.
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time
from typing import Any, Callable, Hashable
from urllib.parse import unquote, urlsplit

import com
import programs_win
import terminals_win
import windows_win
from apps_address import BadAddress, NoApp, checked
from apps_names import Book
from programs_win import Program
from toast_win import ID as OURSELVES
from windows_win import Window

PATIENCE = 1.5          # seconds in which something that cannot be started says so. A question of Windows to the person may take any time
ON_ITS_WAY = 12.0       # seconds in which a program that was started may still show its window
WITHOUT_KEYBOARD = 0.4  # seconds until a new window that did not get the keyboard is given it
A_STRANGER = 1.0        # seconds after which a new window that no program in the list lays claim to is taken for that of the one that was started
A_PATH = re.compile(r"[A-Za-z]:[\\/]")
# What the person is at: when that is still the same once the window of a program has come, it is given the keyboard.
At = Callable[[], Hashable]

_book: tuple[dict[str, Program], Book] | None = None
_begun: dict[str, float] = {}           # id of a program -> when it was started last


# ------------------------------------------------------------------ finding


def _names(fresh: bool = False) -> Book:
    """The names of what is installed; made again when that has changed."""
    global _book
    now = programs_win.programs(fresh)
    if _book is None or _book[0] is not now:
        _book = now, Book({id_: p for id_, p in now.items() if id_ != OURSELVES})
    return _book[1]


def find(query: str = "", limit: int = 5) -> list[dict]:
    """Programs that could be meant, the likeliest first: the one that `launch` would take. Without a query: all by name."""
    fitting, _, opens = _names().sure(query)
    found = dict.fromkeys([*([_choose(fitting, opens, [])[0]] if fitting else []), *(g.program for g in _names().like(query, max(0, limit)))])
    return [{"name": p.name, "id": p.id, "exec": p.exec} for p in list(found)[:max(0, limit)]]


def launch(query: str, at: At | None = None) -> dict:
    """Start a program, or bring it to the front when it has a window. `query` is a name in Thai or English or an id.
    `window_comes` tells whether a window is to be expected."""
    fitting, new, opens = _names().sure(query)
    if not fitting:
        fitting, new, opens = _names(fresh=True).sure(query)            # it may have been installed a minute ago
    if not fitting:
        raise NoApp(query, dict.fromkeys(p["name"] for p in find(query, 8)))
    com.begin()                                                         # what a window says about its program comes through COM
    p, its = _choose(fitting, opens, windows_win.windows())
    if its and not new:
        _bring(its[0])
    elif its or time.monotonic() - _begun.get(p.id, -ON_ITS_WAY) >= ON_ITS_WAY:         # else asked twice: it is still starting
        _start(lambda: programs_win.start(p, new=bool(its)), p, p.name, at)
    return {"name": p.name, "id": p.id, "already_running": bool(its), "window_comes": new or not its}


def _choose(fitting: list[Program], opens: str, shown: list[Window]) -> tuple[Program, list[Window]]:
    """Several may fit: two versions of Office, or five browsers. The person's own choice comes first, then the one that is open, then the one
    that the list has first."""
    all_ = programs_win.programs().values()
    whose = [(w, programs_win.owner(w.path, w.app_id, all_)) for w in shown]          # once for all of them: it goes through the whole list each time
    have = {p.id: [w for w, o in whose if o is not None and o.id == p.id and w.app != "Run"] for p in fitting}
    chosen = programs_win.default_for(opens) if opens and len(fitting) > 1 else ""
    p = min(fitting, key=lambda p: (p.id != chosen, not have[p.id]))
    return p, have[p.id]


def windows_of(p: Program, shown: list[Window]) -> list[Window]:
    """The windows of a program, topmost first."""
    all_ = programs_win.programs().values()
    return [w for w in shown if (o := programs_win.owner(w.path, w.app_id, all_)) is not None and o.id == p.id and w.app != "Run"]


def _bring(w: Window) -> None:
    if not windows_win.activate(w.xid):
        print(f"apps: {w.app} did not come to the front", file=sys.stderr)


# ------------------------------------------------------------------ starting


def _start(work: Callable[[], Any], p: Program | None, name: str, at: At | None) -> None:
    """Do what starts something, and see its window come."""
    id_ = p.id if p else name
    _begun[id_] = begun = time.monotonic()
    before, known, outcome = at() if at else None, set(windows_win.clients()), []

    def go() -> None:
        try:
            work()
        except OSError as e:                        # NotStarted and ComError are such
            outcome.append(e)

    windows_win.let_next_come_forward()
    t = threading.Thread(target=go, name="start", daemon=True)
    t.start()
    t.join(PATIENCE)
    if outcome:
        _begun.pop(id_, None)
        print(f"apps: cannot start {id_}: {outcome[0]}", file=sys.stderr)
        raise NoApp(name) from outcome[0]
    if p:
        threading.Thread(target=_see_come, args=(p, begun, known, (lambda: at() == before) if at else None), name="app comes", daemon=True).start()


def _see_come(p: Program, begun: float, known: set[int], waits_for_it: Callable[[], bool] | None) -> None:
    """Once its window has been there it is not on its way any more: whoever closes it may ask for it again at once. Windows may keep the keyboard
    from it, for instance when the person has touched something meanwhile. When they are still at the same thing, they are waiting for this one,
    and would write into the program behind it."""
    com.begin()
    while not time.sleep(0.1) and _begun.get(p.id) == begun and time.monotonic() - begun < ON_ITS_WAY:
        new = [w for w in windows_win.windows() if w.xid not in known]
        its = [w for w in new if _may_be(p, w)]
        if not its and time.monotonic() - begun > A_STRANGER:       # a Java program, a console of the administration (mmc), what a launcher has started
            its = [w for w in new if programs_win.owner(w.path, w.app_id, programs_win.programs().values()) is None]
        if its:
            _begun.pop(p.id, None)
            time.sleep(WITHOUT_KEYBOARD)
            if waits_for_it and waits_for_it() and windows_win.active() != its[0].xid:
                _bring(its[0])
            return


def _may_be(p: Program, w: Window) -> bool:
    """What runs in a console may appear in Windows Terminal."""
    return bool(windows_of(p, [w])) or terminals_win.LOOKS.match(w.cls) is not None and ("TerminalEmulator" in p.categories or programs_win.for_a_console(p.target))


# ------------------------------------------------------------------ addresses and files


def open_url(address: str, at: At | None = None) -> dict:
    """Open a web or mail address, or a file in the person's own folders. Raises BadAddress for anything else."""
    s = address.strip()
    target = own_file(s, "") if A_PATH.match(s) else checked(s, own_file)
    p, is_choice = _opener(target)
    com.begin()
    its = windows_of(p, windows_win.windows()) if p else []
    if its:
        _bring(its[0])                              # the page opens in the window that was in front last
    if p is None or is_choice or not p.target:
        work = lambda: programs_win.open_address(target)                # Windows gives it to the program that the person has chosen
    else:                                           # neither an address that was checked nor a path can have a quotation mark in it
        work = lambda: programs_win.in_apartment(programs_win.shell_execute, p.target, f'{p.arguments} "{target}"'.strip())
    name = p.name if p else os.path.splitext(target)[1] or target.partition(":")[0]
    _start(work, p, name, at)
    return {"name": name, "id": p.id if p else "", "already_running": bool(its), "window_comes": not its}


def _opener(target: str) -> tuple[Program | None, bool]:
    """The program for this, None when nobody knows it, and whether it is the one that the person has chosen. A page is always shown by a browser:
    other programs have the habit of making themselves the one for addresses and pages."""
    if A_PATH.match(target):
        type_ = "inode/directory" if os.path.isdir(target) else os.path.splitext(target)[1].lower()
    else:
        type_ = "x-scheme-handler/" + target.partition(":")[0].lower()
    chosen = programs_win.programs().get(programs_win.default_for(type_)) if type_ else None
    if type_ not in (".htm", ".html", ".xhtml") and not type_.endswith(("http", "https")) or chosen and "WebBrowser" in chosen.categories:
        return chosen, chosen is not None
    browsers, _, opens = _names().sure("web browser")
    return (_choose(browsers, opens, [])[0] if browsers else None), False


def own_file(url: str, host: str) -> str:
    """The real path of a file that may be opened. `url`: "file:///C:/Users/me/letter.docx", or the path itself. Raises BadAddress."""
    if host not in ("", "localhost"):
        raise BadAddress("files of other computers are not opened")
    path = url if A_PATH.match(url) else unquote(urlsplit(url).path).lstrip("/").replace("/", "\\")
    if "\0" in path or not A_PATH.match(path):
        raise BadAddress("this is not a file")
    if why := programs_win.may_open(path):
        raise BadAddress(why)
    return os.path.realpath(path)
