"""What runs in a terminal window of Windows at this moment. The counterpart of driver/terminals.py, with one difference that matters:

cmd and PowerShell carry out scripts themselves. No other process appears then, so the processes alone cannot tell a shell that waits at
its prompt from a script that asks "delete all? (y/n)". "" ("the shell waits") is only said when its prompt can be read as well.

This runs in the worker, not in the driver: to ask a console who is attached to it, a process has to join it for a moment, and whoever
is attached when the person closes the window is ended together with it.
"""
from __future__ import annotations

import ctypes as C
import os
import re
import threading
from typing import Callable, NamedTuple

import windows_win
from com import UINT
from winapi import PROCESSENTRY32, EnumProc, kernel32, text_from, user32

CONSOLE, TERMINAL, TAB = "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow"
LOOKS = re.compile(rf"^(?:{CONSOLE}|{TERMINAL}|mintty|VirtualConsoleClass|org\.wezfurlong\.wezterm|kitty|com\.mitchellh\.ghostty)$")       # the class of a window
SHELLS = {"cmd", "powershell", "pwsh", "bash", "sh", "zsh", "fish", "nu", "elvish", "xonsh"}
# "C:\Users\me>", "PS C:\>", "me@pc:~$", "❯". Whoever has made a prompt of their own that ends in another way is asked once more often.
PROMPT = re.compile(r"(?:^(?:\([\w.-]+\)\s*)?(?:PS\s)?[A-Za-z]:\\[^<>|]*>|[$#❯➜λ»]|^>>?)\s*$")


class Process(NamedTuple):
    parent: int
    name: str               # small letters, without ".exe"


def processes() -> dict[int, Process]:
    """All of them. A parent may have ended long ago and its number belong to somebody else: only use it among processes of one console."""
    entry, found = PROCESSENTRY32(dwSize=C.sizeof(PROCESSENTRY32)), {}
    all_ = kernel32.CreateToolhelp32Snapshot(2, 0)          # TH32CS_SNAPPROCESS
    more = kernel32.Process32FirstW(all_, C.byref(entry))
    while more:
        found[entry.th32ProcessID] = Process(entry.th32ParentProcessID, entry.szExeFile.lower().removesuffix(".exe"))
        more = kernel32.Process32NextW(all_, C.byref(entry))
    kernel32.CloseHandle(all_)
    return found


def shells_of(window: int) -> list[int]:
    """The first process of every tab and pane in a window. An old console window belongs to it by itself. Windows Terminal keeps an
    invisible window for each of its tabs that belongs to that process, and says whose tab it is by being its owner."""
    if windows_win.class_of(window) == CONSOLE:
        return [windows_win.process_of(window)]
    found: list[int] = []

    def look(h: int, _: int) -> int:
        if windows_win.class_of(h) == TAB and windows_win.owner_of(h) and user32.GetAncestor(windows_win.owner_of(h), windows_win.ROOT) == window:
            found.append(windows_win.process_of(h))
        return 1

    user32.EnumWindows(EnumProc(look), 0)
    return found


_one_at_a_time = threading.Lock()


def attached(pid: int) -> tuple[list[int], str] | None:
    """The processes that share the console of this one, and its title. None when we may not look, as with an administrator's."""
    with _one_at_a_time:
        kernel32.SetConsoleCtrlHandler(None, 1)             # Ctrl+C in that window is not meant for us
        kernel32.FreeConsole()                              # one can only be in one console
        if not kernel32.AttachConsole(pid):
            return None
        try:
            ids = (UINT * 256)()
            count = kernel32.GetConsoleProcessList(ids, 256)
            return ([p for p in ids[:min(count, 256)] if p != os.getpid()], text_from(kernel32.GetConsoleTitleW, room=1024)) if count else None
        finally:
            kernel32.FreeConsole()


def in_front(window: int, line: Callable[[], str]) -> str | None:
    """The programs that have the keyboard in this window, such as "python" or "more". "" when its shell waits at the prompt. None when that is
    not certain. `line`: reads the line in which the cursor stands."""
    shells = shells_of(window)
    looks = [a for s in shells if (a := attached(s))]
    if len(looks) > 1:                                      # several tabs: the one in front has given the window its title
        title = windows_win.title_of(window)
        looks = [a for a in looks if a[1] == title]
    if len(looks) != 1:
        return None
    return judge(looks[0][0], processes(), line)


def judge(attached_: list[int], all_: dict[int, Process], line: Callable[[], str]) -> str | None:
    here = {p: all_[p] for p in attached_ if p in all_}
    if not here:
        return None
    running = [p for p in sorted(here) if here[p].name not in SHELLS]
    if running:
        # A shell that such a program has started ("wsl", "ssh" and the like never appear with one) is in front of it.
        newest = [p for p in here if here[p].name in SHELLS and here[p].parent in running]
        if not newest:
            return " ".join(dict.fromkeys(here[p].name for p in running))
    return "" if PROMPT.search(line().rstrip()) else None
