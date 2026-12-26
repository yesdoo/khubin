"""What runs in a terminal at this moment: the shell that waits at its prompt, or something that it has started.

Enter at the prompt runs a command. In an editor it begins a new line, and whoever asks something takes it for the answer. What
stands on the screen does not tell these apart for sure; the processes do. A system lists them; what they mean is the same on all
that know terminals and process groups.
"""
from __future__ import annotations

import os
from typing import Callable, NamedTuple, Sequence

SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "csh", "tcsh", "nu", "pwsh"}


class Process(NamedTuple):
    parent: int
    group: int
    session: int
    tty: int
    front: int              # the group that its terminal listens to


def called(name: str, words: Sequence[str]) -> str:
    """What a person would call a process: a script by its own name and not by that of the shell which reads it.
    words: its command line."""
    script = next((w for w in words[1:] if w and not w.startswith("-")), "") if name in SHELLS else ""
    return os.path.basename(script) or name


def in_front(window: int, found: dict[int, Process], name: Callable[[int], str]) -> str | None:
    """The programs that have the keyboard in the terminal of this process, such as "nano" or "cat less". "" when its shell waits
    at the prompt. None when that is not certain: there is no terminal, or there are several in tabs and windows.
    found: all processes. name: what one of them is `called`."""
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
    names = [n for pid in sorted(found) if found[pid].group == shell.front and found[pid].tty == shell.tty and (n := name(pid))]
    if shell.front == shell.group and names and names[0] in SHELLS:
        return ""
    return " ".join(dict.fromkeys(names)) or None
