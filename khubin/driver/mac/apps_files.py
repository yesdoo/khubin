"""The programs that are installed on this Mac, under the names people call them by.

    programs()                                               -> {"com.google.Chrome": Program(name="Google Chrome", ...), ...}
    around("/Applications/Safari.app/Contents/MacOS/Safari") -> "/Applications/Safari.app"
    read("/System/Applications/Calculator.app")              -> Bundle(id="com.apple.calculator", name="Calculator", ...)

A program is a folder with an Info.plist in it. Only a few folders are looked into: Spotlight would know more, but it may be switched off, and
it also knows the programs in backups and in the trash. Only files are read, so all of this works from any thread.
"""
from __future__ import annotations

import os
import plistlib
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator, NamedTuple

# Below each of them one more level of folders counts: /Applications/Utilities, /Applications/Adobe ...
FOLDERS = ("~/Applications", "/Applications", "/System/Applications", "/System/Cryptexes/App/System/Applications", "/System/Library/CoreServices/Applications")
ALONE = ("/System/Library/CoreServices/Finder.app",)
SHOWN, SHORT = "CFBundleDisplayName", "CFBundleName"
# Before there were codes for languages, their folders had names.
OLD_NAMES = {"en": "English", "de": "German", "fr": "French", "ja": "Japanese", "es": "Spanish", "it": "Italian", "nl": "Dutch"}
WEB = {"http", "https"}
TERMINALS = {"com.apple.Terminal", "com.googlecode.iterm2", "com.mitchellh.ghostty", "net.kovidgoyal.kitty", "org.alacritty", "com.github.wez.wezterm",
             "dev.warp.Warp-Stable", "co.zeit.hyper", "org.tabby"}
# Hardly any program says by itself what sort it is. The words are the ones of the freedesktop menu, see KINDS in apps_names.py.
CATEGORIES = {
    "WebBrowser": "com.apple.Safari, com.google.Chrome, org.mozilla.firefox, com.microsoft.edgemac, com.brave.Browser, com.vivaldi.Vivaldi, "
                  "com.operasoftware.Opera, company.thebrowser.Browser, company.thebrowser.dia, org.chromium.Chromium",
    "FileManager": "com.apple.finder",
    "TerminalEmulator": ", ".join(TERMINALS),
    "TextEditor": "com.apple.TextEdit, com.coteditor.CotEditor, com.barebones.bbedit",
    "Calculator": "com.apple.calculator",
    # Apple's three have new ids in the App Store; older copies keep the ones with iWork in them.
    "Spreadsheet": "com.microsoft.Excel, com.apple.Numbers, com.apple.iWork.Numbers, org.libreoffice.script",
    "WordProcessor": "com.microsoft.Word, com.apple.Pages, com.apple.iWork.Pages, org.libreoffice.script",
    "Presentation": "com.microsoft.Powerpoint, com.apple.Keynote, com.apple.iWork.Keynote, org.libreoffice.script",
    "Calendar": "com.apple.iCal", "Clock": "com.apple.clock",
    "Email": "com.apple.mail, com.microsoft.Outlook, org.mozilla.thunderbird",
    "Audio": "com.apple.Music, com.spotify.client, org.videolan.vlc", "Video": "com.apple.QuickTimePlayerX, org.videolan.vlc, com.apple.TV",
    "Player": "com.apple.Music, com.spotify.client, com.apple.QuickTimePlayerX, org.videolan.vlc, com.apple.TV",
    "Scanning": "com.apple.Image_Capture"}


class Program(NamedTuple):
    id: str                         # "com.google.Chrome"
    name: str                       # as the Finder shows it
    names: tuple[str, ...]          # the same, and its Thai and English names
    kinds: tuple[str, ...]
    keywords: tuple[str, ...]
    categories: frozenset[str]
    technical: tuple[str, ...]
    exec: str                       # its folder; there is no command line
    hidden: bool                    # works without a window or an icon in the Dock
    terminal: bool = False


class Bundle(NamedTuple):
    id: str
    name: str                       # of its folder, without .app: "Google Chrome", the same in every language
    path: str
    info: dict[str, Any]            # its Info.plist


# ------------------------------------------------------------------ one program


def around(path: str) -> str:
    """The program that a file belongs to. The outermost one counts: Chrome's helpers are programs inside of Chrome."""
    found = re.match(r"(.*?\.app)(?:/|$)", path, re.I)
    return found[1] if found else ""


def read(path: str) -> Bundle | None:
    """None when this is no program, or no longer there."""
    file = _info_file(path)
    try:
        return _read(path, file, os.stat(file).st_mtime_ns)
    except OSError:
        return None


def _info_file(path: str) -> str:
    file = f"{path}/Contents/Info.plist"
    # Programs made for the iPhone are wrapped: Name.app/WrappedBundle -> Wrapper/Other.app
    return file if os.path.exists(file) else f"{path}/WrappedBundle/Info.plist"


@lru_cache(1024)
def _read(path: str, file: str, changed: int) -> Bundle | None:
    info = _load(file)
    return Bundle(str(info["CFBundleIdentifier"]), os.path.basename(path)[:-4], path, info) if info.get("CFBundleIdentifier") else None


def _names(b: Bundle, languages: list[str]) -> tuple[str, ...]:
    """What the program is called in these languages, and by its own folder. The first is what the Finder shows when the first language is
    the person's."""
    plain = [b.name, b.info.get(SHOWN), b.info.get(SHORT)]
    written_in = str(b.info.get("CFBundleDevelopmentRegion") or "en").lower()           # no translation is needed for this one: "en", "en_US", "English"
    found = [name for language in languages for name in _translated(b, language) or (plain if written_in.startswith(language[:2].lower()) else [])]
    return tuple(dict.fromkeys(n for n in map(_clean, (*found, *plain)) if n))


def _clean(name: object) -> str:
    """WhatsApp has a mark for the direction of writing in front of its name."""
    return "".join(c for c in name if c.isprintable()).strip() if isinstance(name, str) else ""


def _translated(b: Bundle, language: str) -> list[str]:
    inside = os.path.dirname(_info_file(b.path))
    if os.path.isdir(f"{inside}/Resources"):    # wrapped programs keep their languages right next to Info.plist
        inside += "/Resources"
    parts = re.split(r"[-_]", language)         # "zh-Hant-TW" -> zh-Hant-TW, zh_Hant_TW, zh-Hant, ..., zh
    codes = list(dict.fromkeys(mark.join(parts[:n]) for n in range(len(parts), 0, -1) for mark in "-_"))
    table = _load(f"{inside}/InfoPlist.loctable")               # all languages in one file: Apple's programs
    for code in codes:
        if isinstance(own := table.get(code), dict) and (found := [own[key] for key in (SHOWN, SHORT) if key in own]):
            return found
    for folder in (*codes, OLD_NAMES.get(codes[-1], "")):
        own = _load(f"{inside}/{folder}.lproj/InfoPlist.strings") if folder else {}
        if found := [own[key] for key in (SHOWN, SHORT) if key in own]:
            return found
    return []


def _load(file: str) -> dict[str, Any]:
    """A property list, or a .strings file as people write it. {} for everything else."""
    try:
        with open(file, "rb") as f:
            raw = f.read()
    except OSError:
        return {}
    if raw[:6] != b"bplist" and raw.removeprefix(b"\xef\xbb\xbf").lstrip()[:2] not in (b"<?", b"<!", b"<p"):
        return _strings(raw)
    try:
        table = plistlib.loads(raw)
    except Exception:                           # plistlib raises nearly everything there is over a broken file
        return {}
    return table if isinstance(table, dict) else {}


_ENTRY = re.compile(r'(?:"((?:[^"\\]|\\.)*)"|([\w.]+))\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([\w.]+))\s*;', re.S)
_COMMENT = re.compile(r'("(?:[^"\\]|\\.)*")|/\*.*?\*/|//[^\n]*', re.S)
_LETTERS = {"n": "\n", "t": "\t", "r": "\r"}


def _strings(raw: bytes) -> dict[str, str]:
    """"CFBundleName" = "Kalender"; in UTF-8 or UTF-16."""
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", errors="replace")
    text = _COMMENT.sub(lambda m: m[1] or " ", text)

    def plain(s: str) -> str:
        return re.sub(r"\\(?:U([0-9a-fA-F]{4})|(.))", lambda m: chr(int(m[1], 16)) if m[1] else _LETTERS.get(m[2], m[2]), s, flags=re.S)
    return {plain(m[1] or m[2] or ""): plain(m[3] or m[4] or "") for m in _ENTRY.finditer(text)}


# ------------------------------------------------------------------ all of them


_lock = threading.Lock()
_seen: dict[str, int] = {}
_programs: dict[str, Program] = {}


def programs() -> dict[str, Program]:
    """Everything that is installed, by id. Read again only when a program has come, gone or changed."""
    global _seen, _programs
    with _lock:
        now: dict[str, int] = {}
        for path in _found():
            try:
                now[path] = os.stat(_info_file(path)).st_mtime_ns
            except OSError:
                pass                                # a link to a program that has been removed
        if now != _seen:
            languages, found = _spoken(), {}
            for path in now:
                if (p := _program(path, languages)) and p.id not in found:          # the person's own copy comes first
                    found[p.id] = p
            _programs, _seen = found, now
        return _programs


def _found() -> Iterator[str]:
    for folder in FOLDERS:
        yield from _in(str(Path(folder).expanduser()), 1)
    yield from ALONE


def _in(folder: str, deeper: int) -> Iterator[str]:
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        return                                      # not everybody has all of these folders
    for e in entries:
        if e.name.lower().endswith(".app"):
            yield e.path
        elif deeper and not e.name.startswith(".") and e.is_dir(follow_symlinks=False):
            yield from _in(e.path, deeper - 1)


def _spoken() -> list[str]:
    """The languages the person has chosen, the most important first, and always Thai and English."""
    from Foundation import NSLocale
    return list(dict.fromkeys((*map(str, NSLocale.preferredLanguages()), "th", "en")))


def _program(path: str, languages: list[str]) -> Program | None:
    b = read(path)
    if b is None or b.info.get("CFBundlePackageType", "APPL") not in ("APPL", "FNDR"):         # the second is the Finder's own
        return None
    names = _names(b, languages)
    categories = {c for c, ids in CATEGORIES.items() if b.id in ids.split(", ")}
    if b.id not in TERMINALS and _shows_pages(b.info):
        categories.add("WebBrowser")
    return Program(b.id, names[0], names, (), (), frozenset(categories), (b.name, str(b.info.get("CFBundleExecutable") or "")), path,
                   any(str(b.info.get(key)).lower() in ("1", "yes", "true") for key in ("LSUIElement", "LSBackgroundOnly")))


def _shows_pages(info: dict) -> bool:
    """It opens web addresses and also pages from files. iTerm says so too, because it can show a page in a tab."""
    addresses = {str(s).lower() for t in _dicts(info, "CFBundleURLTypes") for s in t.get("CFBundleURLSchemes") or ()}
    pages = {str(s).lower() for t in _dicts(info, "CFBundleDocumentTypes")
             for s in (*(t.get("LSItemContentTypes") or ()), *(t.get("CFBundleTypeExtensions") or ()))}
    return WEB <= addresses and bool({"public.html", "public.xhtml", "html", "htm"} & pages)


def _dicts(info: dict, key: str) -> list[dict]:
    value = info.get(key)
    return [t for t in value if isinstance(t, dict)] if isinstance(value, list) else []
