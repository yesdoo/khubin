"""The programs that are installed, as their desktop files describe them, and the command line that starts each.

Follows the Desktop Entry Specification of freedesktop.org. The person's menu shows the same programs: a file in their
own folder hides the system's file of the same name, and what is not meant for this desktop is left out.
"""
from __future__ import annotations

import os
import re
import shutil
import threading
from pathlib import Path
from typing import Iterable, Iterator, NamedTuple
from urllib.parse import unquote, urlsplit

# Where Snap and Flatpak put the desktop files of their programs. A session started in the normal way has them in
# XDG_DATA_DIRS already; one started over ssh or by a service has not.
EXPORTS = ("~/.local/share/flatpak/exports/share", "/var/lib/flatpak/exports/share", "/var/lib/snapd/desktop")
THAI = ("th", "th_TH", "th_TH.UTF-8")
NEW_WINDOW = ("new-window", "new_window", "NewWindow", "newwindow", "NewDocument", "new-document", "new-empty-window")


class Program(NamedTuple):
    id: str                         # the name of its desktop file: "org.gnome.Calculator"
    name: str                       # as the menu shows it
    names: tuple[str, ...]          # the same and its Thai name
    kinds: tuple[str, ...]          # what sort of program it says it is: "Web Browser", "เว็บเบราว์เซอร์"
    keywords: tuple[str, ...]
    categories: frozenset[str]
    exec: str                       # the command line with its place holders
    runs: str                       # the program in it: "gnome-calculator"
    new_window: str                 # the command line that opens one more window, "" when it does not offer that
    wm_class: str                   # how its windows call themselves
    folder: str                     # where it wants to be started
    icon: str
    file: str
    terminal: bool                  # runs inside a terminal window
    dbus: bool                      # is started by a message on the session bus
    hidden: bool                    # not in the menu, but good for opening files and addresses


# ------------------------------------------------------------------ reading


def folders() -> list[Path]:
    """The folders that may hold desktop files, the most important first."""
    own = os.environ.get("XDG_DATA_HOME") or "~/.local/share"
    system = (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    more = [e for e in EXPORTS if "snapd" not in e or _snaps_can_run()]
    found = [Path(p).expanduser() / "applications" for p in (own, *system, *more) if p]
    return list(dict.fromkeys(found))


def _snaps_can_run() -> bool:
    """Programs from Snap refuse to start for someone whose home is not below /home."""
    return str(Path.home()).startswith("/home/")


def _files() -> Iterator[tuple[str, str, int]]:
    """(id, path, time of the last change) of every desktop file; the first of an id is the one that counts."""
    def look(folder: str, before: str) -> Iterator[tuple[str, str, int]]:
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            return                          # most systems do not have all of the folders
        for e in entries:
            try:
                if e.name.endswith(".desktop"):
                    yield before + e.name.removesuffix(".desktop"), e.path, e.stat().st_mtime_ns
                elif e.is_dir(follow_symlinks=False):           # a linked folder could lead back to this one
                    yield from look(e.path, f"{before}{e.name}-")
            except OSError:
                continue                    # a link to a program that has been removed
    for folder in folders():
        yield from look(str(folder), "")


_lock = threading.Lock()
_seen: dict[str, tuple[str, int]] = {}
_programs: dict[str, Program] = {}


def programs() -> dict[str, Program]:
    """Everything that is installed, by id. Read again only when a file has changed."""
    global _seen, _programs
    with _lock:
        files: dict[str, tuple[str, int]] = {}
        for id_, path, changed in _files():
            files.setdefault(id_, (path, changed))
        if files != _seen:
            _programs = {id_: p for id_, (path, _) in files.items() if (p := read(id_, path))}
            _seen = files
        return _programs


def read(id_: str, path: str) -> Program | None:
    """None when the file does not describe a program that can be started here."""
    try:
        groups = _groups(Path(path).read_text("utf-8", errors="replace"))
    except OSError:
        return None
    e = groups.get("Desktop Entry", {})
    dbus = e.get("DBusActivatable") == "true"
    if e.get("Type") != "Application" or e.get("Hidden") == "true" or not e.get("Name") or not (e.get("Exec") or dbus):
        return None
    if e.get("TryExec") and not shutil.which(_text(e["TryExec"])):
        return None
    line = _text(e.get("Exec", ""))
    if not (runner := main_program(line)) and not dbus or runner and not shutil.which(runner):
        return None                         # nothing to run, or the program itself is gone
    actions = [groups.get(f"Desktop Action {a}", {}) for a in NEW_WINDOW if a in _list(e.get("Actions", ""))]
    return Program(
        id_, _text(e["Name"]), _in_both(e, "Name"), _in_both(e, "GenericName"),
        tuple(w for key in ("Keywords", *(f"Keywords[{t}]" for t in THAI)) for w in _list(e.get(key, ""))),
        frozenset(_list(e.get("Categories", ""))), line, os.path.basename(runner), next((_text(a["Exec"]) for a in actions if a.get("Exec")), ""),
        _text(e.get("StartupWMClass", "")), _text(e.get("Path", "")), _text(e.get("Icon", "")), path,
        e.get("Terminal") == "true", dbus, e.get("NoDisplay") == "true" or not _for_this_desktop(e))


def _groups(text: str) -> dict[str, dict[str, str]]:
    groups: dict[str, dict[str, str]] = {}
    here: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            here = groups.setdefault(line[1:-1], {})
        elif "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            here.setdefault(key.strip(), value.strip())
    return groups


_ESCAPES = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}


def _text(value: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[0]), value)


def _list(value: str) -> list[str]:
    return [_text(v.replace("\\;", ";")) for v in re.split(r"(?<!\\);", value) if v]


def _in_both(e: dict[str, str], key: str) -> tuple[str, ...]:
    """A text of the file as it stands and in Thai. Which language the desktop itself speaks does not matter."""
    found = [e.get(key, "")] + [e.get(f"{key}[{t}]", "") for t in THAI]
    return tuple(dict.fromkeys(_text(v) for v in found if v))


def _for_this_desktop(e: dict[str, str]) -> bool:
    here = {d for d in (os.environ.get("XDG_CURRENT_DESKTOP") or "GNOME").split(":") if d}
    only, not_ = _list(e.get("OnlyShowIn", "")), _list(e.get("NotShowIn", ""))
    return bool(here & set(only)) if only else not here & set(not_)


# ------------------------------------------------------------------ the command line


class Word(NamedTuple):
    text: str
    quoted: bool        # place holders inside quotes are plain text


def words(line: str) -> list[Word]:
    """Split a command line. Nothing in it ever reaches a shell. Raises ValueError when a quote is left open."""
    out: list[Word] = []
    text, quoted, begun, i = "", False, False, 0
    while i < len(line):
        c = line[i]
        if c in " \t\n":
            if begun:
                out.append(Word(text, quoted))
            text, quoted, begun = "", False, False
        elif c in "\"'":
            quoted = begun = True
            i += 1
            while line[i:i + 1] != c:
                if i >= len(line):
                    raise ValueError("a quote is left open")
                if c == '"' and line[i] == "\\" and line[i + 1:i + 2] in ('"', "`", "$", "\\"):
                    i += 1
                text += line[i]
                i += 1
        else:
            if c == "\\" and i + 1 < len(line):
                i += 1
            text, begun = text + line[i], True
        i += 1
    if begun:
        out.append(Word(text, quoted))
    return out


def main_program(line: str) -> str:
    """The program a command line runs: "gimp" for "env LANG=C gimp-2.10 %U" is its first word that is not a setting."""
    try:
        all_ = [w.text for w in words(line)]
    except ValueError:
        return ""
    if all_ and os.path.basename(all_[0]) == "env":
        all_ = [w for w in all_[1:] if not re.match(r"-|\w+=", w)]
    return all_[0] if all_ else ""


def command(p: Program, line: str = "", urls: Iterable[str] = (), extra: Iterable[str] = ()) -> list[str]:
    """What to run. `extra` are options of ours, put before the files and addresses."""
    urls = list(urls)
    files = [path for u in urls if (path := local(u))]
    out: list[str] = []
    place = None                            # where our own options go
    given = False
    for w in words(line or p.exec):
        if w.quoted or "%" not in w.text:
            if w.text.startswith("@@") and place is None:
                place = len(out)            # Flatpak's marks around the files
            out.append(w.text)
            continue
        if place is None and re.fullmatch(r"%[fFuU]", w.text):
            place = len(out)
        if w.text in ("%F", "%U"):
            out += files if w.text == "%F" else urls
            given = True
        elif w.text == "%i":
            out += ["--icon", p.icon] if p.icon else []
        else:
            single = {"f": files[0] if files else "", "u": urls[0] if urls else "", "c": p.name, "k": p.file, "%": "%"}
            given |= bool(re.search(r"%[fu]", w.text))
            text = re.sub(r"%(.)", lambda m: single.get(m[1], ""), w.text)     # the others are out of use: nothing
            if text:
                out.append(text)
    if urls and not given:
        out += files or urls                # it does not say where they go: at the end
    if place is None:
        place = len(out) - (len(files or urls) if urls and not given else 0)
    out[place:place] = extra
    return out


def local(url: str) -> str:
    """The path a file address stands for, "" for any other address."""
    parts = urlsplit(url)
    return unquote(parts.path) if parts.scheme == "file" else ""
