"""The programs of this computer, for the list of programs that Khubin stays out of. Only files are read, so any thread may do it."""
from __future__ import annotations

import os
import plistlib
from pathlib import Path
from typing import Iterable

PLACES = ("/Applications", "/System/Applications", str(Path.home() / "Applications"),
          "/System/Cryptexes/App/System/Applications")              # Safari really lies here
FINDER = "/System/Library/CoreServices/Finder.app"                  # it lies among a hundred that nobody knows


def programs(shown: Iterable[str], places: Iterable[str] = PLACES) -> list[dict[str, str]]:
    """[{name, id}]: the name a person knows, and the bundle identifier, which the driver gets with every window.
    shown: the languages in which the person reads, the first one first."""
    found: dict[str, str] = {}
    for app in [Path(FINDER), *(app for place in places for pattern in ("*.app", "*/*.app") for app in sorted(Path(place).glob(pattern)))]:
        info = _table(app / "Contents/Info.plist")
        id_ = info.get("CFBundleIdentifier")
        if isinstance(id_, str) and 0 < len(id_) <= 100:
            found.setdefault(id_, _name(app, shown))
    return sorted(({"name": name, "id": id_} for id_, name in found.items()), key=lambda p: p["name"].lower())


def _name(app: Path, languages: Iterable[str]) -> str:
    """As the Finder shows it. Apple's own programs keep the names in all languages in one table, others in a file for each."""
    inside, own = app / "Contents/Resources", app.name.removesuffix(".app")
    everything = _table(inside / "InfoPlist.loctable")
    for language in languages:
        for code in dict.fromkeys((language.replace("-", "_"), language, language.split("-")[0])):
            table = everything.get(code) or _table(inside / f"{code}.lproj/InfoPlist.strings")
            for key in ("CFBundleDisplayName", "CFBundleName"):
                if isinstance(table, dict) and isinstance(name := table.get(key), str) and name.strip():
                    return name.strip()
        if language.split("-")[0] == "en":
            break                           # the name of the file is the English one
    return own


def _table(file: Path) -> dict:
    if not os.path.isfile(file):
        return {}
    try:
        found = plistlib.loads(file.read_bytes())
    except Exception:                       # plistlib raises nearly everything there is over a broken file, and over one in the old form
        return {}
    return found if isinstance(found, dict) else {}
