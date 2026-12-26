"""What runs in a terminal at this moment: the shell that waits at its prompt, or something that it has started.

Enter at the prompt runs a command. In an editor it begins a new line, and whoever asks something takes it for the answer. What
stands on the screen does not tell these apart for sure; the processes do.
"""
from __future__ import annotations

import os
import re
from typing import NamedTuple

LOOKS = re.compile(r"term|kgx|console|konsole|ptyxis|alacritty|kitty|tilix|guake|tilda|\bfoot\b|ghostty|warp|urxvt", re.I)     # the class of a window
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "csh", "tcsh", "nu", "pwsh"}


class Process(NamedTuple):
    parent: int
    group: int
    session: int
    tty: int
    front: int              # the group that its terminal listens to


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
    """What a person would call it: a script by its own name and not by that of the shell which reads it."""
    try:
        with open(f"/proc/{pid}/comm") as f:
            name = f.read().strip()
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            words = f.read().decode(errors="replace").split("\0")
    except OSError:
        return ""
    script = next((w for w in words[1:] if w and not w.startswith("-")), "") if name in SHELLS else ""
    return os.path.basename(script) or name


def in_front(window: int) -> str | None:
    """The programs that have the keyboard in the terminal of this process, such as "nano" or "cat less". "" when its shell waits
    at the prompt. None when that is not certain: there is no terminal, or there are several in tabs and windows."""
    found = _processes()
    below: dict[int, list[int]] = {}
    for pid, p in found.items():
        below.setdefault(p.parent, []).append(pid)
    shells, todo = [], [window]
    while todo:
        pid = todo.pop()
        todo += below.get(pid, [])
        if pid in found and found[pid].session == pid and found[pid].tty:
            shells.append(pid)                  # whoever leads a session on a terminal of its own
    if len(shells) != 1:
        return None
    shell = found[shells[0]]
    names = [n for pid in sorted(found) if found[pid].group == shell.front and found[pid].tty == shell.tty and (n := _name(pid))]
    if shell.front == shell.group and names and names[0] in SHELLS:
        return ""
    return " ".join(dict.fromkeys(names)) or None
