"""The processes of this computer: which one has the keyboard in a terminal, and how much of the processor one has used."""
from __future__ import annotations

import os
import re

from .. import terminals
from ..terminals import Process

LOOKS = re.compile(r"term|kgx|console|konsole|ptyxis|alacritty|kitty|tilix|guake|tilda|\bfoot\b|ghostty|warp|urxvt", re.I)     # the class of a window
TICK = os.sysconf("SC_CLK_TCK")         # a second has so many of them


def _processes() -> dict[int, Process]:
    """All of them. Takes about 7 ms."""
    out = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open(f"/proc/{name}/stat", "rb") as f:
                    text = f.read()
                out[int(name)] = Process(*map(int, text[text.rindex(b")") + 4:].split(b" ", 5)[:5]))
            except (OSError, ValueError, TypeError):
                continue                        # it has just ended
    return out


def _name(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/comm") as f:
            name = f.read().strip()
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            words = f.read().decode(errors="replace").split("\0")
    except OSError:
        return ""
    return terminals.called(name, words)


def in_front(window: int) -> str | None:
    """See terminals.in_front."""
    return terminals.in_front(window, _processes(), _name)


def cpu_seconds(pid: int) -> float:
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            fields = f.read().rpartition(b")")[2].split()
        return (int(fields[11]) + int(fields[12])) / TICK
    except (OSError, IndexError):
        return 0.0
