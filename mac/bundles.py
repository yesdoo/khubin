"""The folders that Mac programs are: what they are called, in which languages, and what they can open.

    around("/Applications/Safari.app/Contents/MacOS/Safari")  -> "/Applications/Safari.app"
    read("/System/Applications/Calculator.app")               -> Bundle(id="com.apple.calculator", name="Calculator", ...)
    names(bundle, ["th", "en"])                               -> ("Calculator", "เครื่องคิดเลข")

Only files are read, so all of this works without AppKit and from any thread.
"""
from __future__ import annotations

import os
import plistlib
import re
from functools import lru_cache
from typing import Any, NamedTuple

SHOWN, SHORT = "CFBundleDisplayName", "CFBundleName"
# Before there were codes for languages, their folders had names.
OLD_NAMES = {"en": "English", "de": "German", "fr": "French", "ja": "Japanese", "es": "Spanish", "it": "Italian", "nl": "Dutch"}


class Bundle(NamedTuple):
    id: str
    name: str                   # of its folder, without .app: "Google Chrome", the same in every language
    path: str
    info: dict[str, Any]        # its Info.plist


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
    try:
        with open(file, "rb") as f:
            info = plistlib.load(f)
    except Exception:                           # plistlib raises nearly everything there is over a broken file
        return None
    if not isinstance(info, dict) or not info.get("CFBundleIdentifier"):
        return None
    return Bundle(str(info["CFBundleIdentifier"]), os.path.basename(path)[:-4], path, info)


# ------------------------------------------------------------------ names in the person's language


def names(b: Bundle, languages: list[str]) -> tuple[str, ...]:
    """What the program is called in these languages ("th", "en"), and by its own folder. The first is what Finder shows
    when the first language is the person's."""
    translated = [name for language in languages for name in _translated(b, language)]
    plain = [b.name, b.info.get(SHOWN), b.info.get(SHORT)]
    return tuple(dict.fromkeys(n.strip() for n in (*translated, *plain) if isinstance(n, str) and n.strip()))


def _translated(b: Bundle, language: str) -> list[str]:
    inside = os.path.dirname(_info_file(b.path)) + "/Resources"
    if not os.path.isdir(inside):               # wrapped programs keep their languages right next to Info.plist
        inside = os.path.dirname(_info_file(b.path))
    codes = _codes(language)
    table = _load(f"{inside}/InfoPlist.loctable")               # all languages in one file: Apple's programs since macOS 11
    for code in codes:
        if isinstance(own := table.get(code), dict) and (found := _both(own)):
            return found
    for folder in (*codes, OLD_NAMES.get(codes[-1], "")):
        if folder and (found := _both(_load(f"{inside}/{folder}.lproj/InfoPlist.strings"))):
            return found
    return []


def _both(table: dict[str, Any]) -> list[str]:
    return [v for key in (SHOWN, SHORT) if isinstance(v := table.get(key), str)]


def _codes(language: str) -> list[str]:
    """How folders and tables may call a language, the nearest first: "zh-Hant-TW" -> zh-Hant-TW, zh_Hant_TW, zh-Hant, ..., zh"""
    parts = re.split(r"[-_]", language)
    return list(dict.fromkeys(mark.join(parts[:n]) for n in range(len(parts), 0, -1) for mark in "-_"))


def _load(file: str) -> dict[str, Any]:
    try:
        with open(file, "rb") as f:
            raw = f.read()
    except OSError:
        return {}
    try:
        if raw[:6] == b"bplist" or raw.lstrip()[:5] == b"<?xml":
            table = plistlib.loads(raw)
            return table if isinstance(table, dict) else {}
    except Exception:
        return {}
    return strings(raw)


_ENTRY = re.compile(r'(?:"((?:[^"\\]|\\.)*)"|([\w.]+))\s*=\s*(?:"((?:[^"\\]|\\.)*)"|([\w.]+))\s*;', re.S)
_COMMENT = re.compile(r'("(?:[^"\\]|\\.)*")|/\*.*?\*/|//[^\n]*', re.S)
_LETTERS = {"n": "\n", "t": "\t", "r": "\r"}


def strings(raw: bytes) -> dict[str, str]:
    """A .strings file as people write it: "CFBundleName" = "Kalender"; in UTF-8 or UTF-16."""
    sixteen = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
    text = raw.decode("utf-16" if sixteen else "utf-8-sig", errors="replace")
    text = _COMMENT.sub(lambda m: m[1] or " ", text)

    def plain(s: str) -> str:
        s = re.sub(r"\\U([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), s)
        return re.sub(r"\\(.)", lambda m: _LETTERS.get(m[1], m[1]), s, flags=re.S)
    return {plain(m[1] or m[2] or ""): plain(m[3] or m[4] or "") for m in _ENTRY.finditer(text)}
