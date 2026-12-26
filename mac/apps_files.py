"""The programs that are installed on this Mac, under the names people call them by.

    programs()   -> {"com.google.Chrome": Program(name="Google Chrome", names=("Google Chrome",), ...), ...}

The result has the same shape as the one of khubin/driver/apps_files.py, so apps_names.Book works with it unchanged. Finding
them means looking into a few folders: Spotlight would know more, but it may be switched off, and it also knows the programs
in backups and in the trash.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Iterator, NamedTuple

from . import bundles, known

# Where programs are kept. Below each of them one more level of folders counts: /Applications/Utilities, /Applications/Adobe ...
FOLDERS = ("~/Applications", "/Applications", "/System/Applications", "/System/Cryptexes/App/System/Applications",
           "/System/Library/CoreServices/Applications")
ALONE = ("/System/Library/CoreServices/Finder.app",)
WEB = {"http", "https"}


class Program(NamedTuple):
    """Field by field the Program of khubin/driver/apps_files.py."""
    id: str                         # "com.google.Chrome"
    name: str                       # as the Finder shows it
    names: tuple[str, ...]          # the same, its Thai and its English name
    kinds: tuple[str, ...]
    keywords: tuple[str, ...]
    categories: frozenset[str]
    exec: str                       # the folder of the program; there is no command line
    runs: str                       # the name of the program file: "Google Chrome"
    new_window: str
    wm_class: str                   # how windows.Window.cls calls it
    folder: str
    icon: str
    file: str
    terminal: bool
    dbus: bool
    hidden: bool                    # works without a window or an icon in the Dock


def folders() -> list[Path]:
    return [Path(f).expanduser() for f in FOLDERS]


def _found() -> Iterator[str]:
    for folder in folders():
        yield from _in(str(folder), 1)
    yield from ALONE


def _in(folder: str, deeper: int) -> Iterator[str]:
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        return                              # not everybody has all of these folders
    for e in entries:
        if e.name.lower().endswith(".app"):
            yield e.path
        elif deeper and not e.name.startswith(".") and e.is_dir(follow_symlinks=False):
            yield from _in(e.path, deeper - 1)


_lock = threading.Lock()
_seen: dict[str, int] = {}
_programs: dict[str, Program] = {}


def programs(languages: tuple[str, ...] = ()) -> dict[str, Program]:
    """Everything that is installed, by id. Read again only when a program has come, gone or changed."""
    global _seen, _programs
    with _lock:
        now: dict[str, int] = {}
        for path in _found():
            try:
                now[path] = os.stat(f"{path}/Contents").st_mtime_ns
            except OSError:
                now[path] = 0               # one made for the iPhone has no such folder
        if now != _seen or not _programs:
            speaks = list(languages or spoken())
            found: dict[str, Program] = {}
            for path in now:
                if (p := read(path, speaks)) and p.id not in found:         # the person's own copy comes first
                    found[p.id] = p
            _programs, _seen = found, now
        return _programs


def spoken() -> list[str]:
    """The languages the person has chosen, the most important first, and always Thai and English."""
    try:
        from Foundation import NSLocale
        chosen = [str(x) for x in NSLocale.preferredLanguages()]
    except ImportError:
        chosen = []
    return list(dict.fromkeys((*chosen, "th", "en")))


def read(path: str, languages: list[str]) -> Program | None:
    b = bundles.read(path)
    if b is None or b.info.get("CFBundlePackageType", "APPL") != "APPL":
        return None
    names, info = bundles.names(b, languages), b.info
    runs = str(info.get("CFBundleExecutable") or "")
    icon = str(info.get("CFBundleIconFile") or "")
    if icon and "." not in icon:
        icon += ".icns"
    kinds = known.categories(b.id) | ({"WebBrowser"} if b.id not in known.TERMINALS and _is_browser(info) else set())
    return Program(b.id, names[0], names, (), (), frozenset(kinds), path, runs, "", b.name, "",
                   f"{path}/Contents/Resources/{icon}" if icon else "", path, False, False,
                   _yes(info.get("LSUIElement")) or _yes(info.get("LSBackgroundOnly")))


def _yes(value: object) -> bool:
    return value is True or str(value).lower() in ("1", "yes", "true")


def _is_browser(info: dict) -> bool:
    """It opens web addresses and also pages from files. iTerm 3.6 says so too, because it can show a page in a tab."""
    addresses = {str(s).lower() for t in _dicts(info, "CFBundleURLTypes") for s in t.get("CFBundleURLSchemes") or ()}
    pages = {str(s).lower() for t in _dicts(info, "CFBundleDocumentTypes")
             for s in (*(t.get("LSItemContentTypes") or ()), *(t.get("CFBundleTypeExtensions") or ()))}
    return WEB <= addresses and bool({"public.html", "public.xhtml", "html", "htm"} & pages)


def _dicts(info: dict, key: str) -> list[dict]:
    value = info.get(key)
    return [t for t in value if isinstance(t, dict)] if isinstance(value, list) else []
