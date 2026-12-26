"""Starting together with the desktop: one small file that GNOME reads when the person logs in.

The file itself is the setting, because the person may also switch it off in GNOME's own list of startup programs.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

ENTRY = """[Desktop Entry]
Type=Application
Name=Tandem
Comment=Ready for the shortcut, and for a phone or Mac
Exec="{program}" background
Icon=tandem
Terminal=false
X-GNOME-Autostart-enabled=true
"""


def file() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart/tandem.desktop"


def is_on() -> bool:
    try:
        lines = file().read_text("utf-8").lower().split("\n")
    except (OSError, ValueError):
        return False
    return "hidden=true" not in lines and "x-gnome-autostart-enabled=false" not in lines


def switch(on: bool) -> None:
    """Raises ValueError when Tandem is not installed, for instance when it runs from its source folder."""
    if not on:
        file().unlink(missing_ok=True)
        return
    program = os.environ.get("TANDEM_LAUNCHER") or shutil.which("tandem")
    if not program:
        raise ValueError("there is no installed Tandem that could be started")
    file().parent.mkdir(parents=True, exist_ok=True)
    file().write_text(ENTRY.format(program=program), "utf-8")
