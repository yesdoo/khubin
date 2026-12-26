"""The programs of this computer, for the list of programs that Tandem stays out of."""
from __future__ import annotations

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio  # noqa: E402


def programs() -> list[dict[str, str]]:
    """[{name, id}]: the name a person knows, and the word that the program's windows carry. The driver only sees the
    windows, so a person who types "Files" would protect nothing: its windows are called org.gnome.Nautilus."""
    found: dict[str, str] = {}
    for app in Gio.AppInfo.get_all():
        if not app.should_show():
            continue
        file = (app.get_id() or "").removesuffix(".desktop")
        id_ = app.get_startup_wm_class() or file.rsplit("_", 1)[-1]     # a snap's file is called firefox_firefox
        if id_ and len(id_) <= 100:
            found.setdefault(id_, app.get_display_name() or app.get_name())
    return sorted(({"name": name, "id": id_} for id_, name in found.items()), key=lambda p: p["name"].lower())
