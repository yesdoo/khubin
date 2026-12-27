"""What runs in a terminal window of Windows at this moment. The counterpart of driver/terminals.py, with one difference that matters:

cmd and PowerShell carry out scripts themselves. No other process appears then, so the processes alone cannot tell a shell that waits at
its prompt from a script that asks "delete all? (y/n)". "" ("the shell waits") is only said when its prompt can be read as well.

To ask a console who is attached to it, a process has to join it for a moment, and whoever is attached when the person closes the window is ended
together with it. So this is a process of its own, which programs.py asks as the driver asks the reader of buttons (see a11y.py):

    {"id": 7, "m": "runs", "p": {"window": 41}, "until": ..}  ->  "python", "" or None
    {"id": 8, "m": "shell", "p": {"tab": 43, "pid": 5}, "until": ..}  ->  "cmd", or "" when nobody can tell
"""
from __future__ import annotations

import ctypes as C
import os
import re
import sys
from typing import NamedTuple

from ...wire import Conn
from . import names_windows as windows
from .names_api import CONSOLE_SCREEN_BUFFER_INFO, PROCESSENTRY32, EnumProc, kernel32, text_from, user32
from .names_com import COORD, UINT

CONSOLE, TERMINAL, TAB = "ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "PseudoConsoleWindow"
LOOKS = re.compile(rf"^(?:{CONSOLE}|{TERMINAL}|mintty|VirtualConsoleClass|org\.wezfurlong\.wezterm|kitty|com\.mitchellh\.ghostty)$")       # the class of a window
SHELLS = {"cmd", "powershell", "pwsh", "bash", "sh", "zsh", "fish", "nu", "elvish", "xonsh"}
# "C:\Users\me>dir", "PS C:\> ", and at the very end "me@pc:~$ ", "❯ ". Whoever has made a prompt of their own that looks otherwise is asked once more often.
PROMPT = re.compile(r"^(?:\([\w.-]+\)\s*)?(?:PS\s)?(?:[A-Za-z]:\\|\\\\)[^<>|*?\"]*>|(?:[$#❯➜λ»]|^>>?)\s*$")
READ_WRITE, SHARED, OPEN_EXISTING, NO_FILE = 0xC0000000, 3, 3, C.c_void_p(-1).value


class Process(NamedTuple):
    parent: int
    name: str               # small letters, without ".exe"


class Console(NamedTuple):
    attached: list[int]     # the processes in it, the newest first
    title: str
    line: str               # that of the cursor, up to it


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
    """The first process of every tab and pane in a window, now and then its OpenConsole.exe instead."""
    return [pid for _, pid in tabs_of(window)]


def tabs_of(window: int) -> list[tuple[int, int]]:
    """The console window of every tab and pane, and the process that it belongs to. An old console window belongs to its shell by itself. Windows Terminal
    keeps an invisible one for each of its tabs, and says whose tab it is by being its owner. That one belongs to the shell too, but for
    every tenth or so that is started from Start: there Windows has asked before the shell was in it, and stays with OpenConsole.exe."""
    if windows.class_of(window) == CONSOLE:
        return [(window, windows.process_of(window))]
    found: list[tuple[int, int]] = []

    def look(h: int, _: int) -> int:
        if windows.class_of(h) == TAB and (owner := windows.owner_of(h)) and user32.GetAncestor(owner, windows.ROOT) == window:
            found.append((h, windows.process_of(h)))
        return 1

    user32.EnumWindows(EnumProc(look), 0)
    return found


def join(pid: int, window: int = 0) -> Console | None:
    """What the console of this process holds. None when we may not look, as with an administrator's, or when it has another window than this one."""
    kernel32.FreeConsole()                                  # one can only be in one console
    if not kernel32.AttachConsole(pid):
        return None
    try:
        if window and kernel32.GetConsoleWindow() != window:
            return None
        ids = (UINT * 256)()
        count = kernel32.GetConsoleProcessList(ids, 256)
        return Console([p for p in ids[:min(count, 256)] if p != os.getpid()], text_from(kernel32.GetConsoleTitleW, room=1024), _line()) if count else None
    finally:
        kernel32.FreeConsole()


def _line() -> str:
    """From the beginning of the line in which the cursor stands up to the cursor. One that goes on from the row above is put together."""
    out = kernel32.CreateFileW("CONOUT$", READ_WRITE, SHARED, None, OPEN_EXISTING, 0, None)
    if not out or out == NO_FILE:
        return ""
    try:
        info, got = CONSOLE_SCREEN_BUFFER_INFO(), UINT()
        if not kernel32.GetConsoleScreenBufferInfo(out, C.byref(info)):
            return ""
        width, row, end, text = info.size.X, info.cursor.Y, info.cursor.X, ""
        for y in range(row, max(-1, row - 4), -1):
            buffer = C.create_unicode_buffer(width + 1)
            kernel32.ReadConsoleOutputCharacterW(out, buffer, end if y == row else width, COORD(0, y), C.byref(got))
            if y != row and (not buffer.value or buffer.value[-1:].isspace() or len(buffer.value) < width):
                break                                       # the row above ends before its end: nothing goes on from there
            text = buffer.value + text
            if y == row and PROMPT.search(text):
                break
        return text
    finally:
        kernel32.CloseHandle(out)


def in_front(window: int) -> str | None:
    """The programs that have the keyboard in this window, such as "python" or "more". "" when its shell waits at the prompt. None when that is
    not certain."""
    all_ = processes()
    looks = [c for tab, pid in tabs_of(window) if (c := _look_into(tab, pid, all_))]
    if len(looks) > 1:                                      # several tabs: the one in front has given the window its title
        title = windows.title_of(window)
        looks = [c for c in looks if c.title == title]
    return judge(looks[0].attached, all_, looks[0].line) if len(looks) == 1 else None


def _look_into(tab: int, pid: int, all_: dict[int, Process]) -> Console | None:
    if pid in all_ and all_[pid].name != "openconsole":
        return join(pid)
    return next((c for p in sorted(all_, reverse=True) if all_[p].name in SHELLS and (c := join(p, tab))), None)


def shell_in(tab: int, pid: int) -> str:
    """The shell that was started in a tab whose window belongs to OpenConsole.exe, see tabs_of."""
    all_ = processes()
    console = _look_into(tab, pid, all_)
    return next((all_[p].name for p in reversed(console.attached) if p in all_ and all_[p].name in SHELLS), "") if console else ""


def judge(attached: list[int], all_: dict[int, Process], line: str) -> str | None:
    here = {p: all_[p] for p in attached if p in all_}
    if not here:
        return None
    running = [p for p in sorted(here) if here[p].name not in SHELLS]
    # A shell that such a program has started is in front of it ("wsl", "ssh" and the like never appear with one).
    if running and not any(here[p].name in SHELLS and here[p].parent in running for p in here):
        return " ".join(dict.fromkeys(here[p].name for p in running))
    return "" if PROMPT.search(line.rstrip()) else None


def main() -> int:
    conn = Conn()
    kernel32.SetConsoleCtrlHandler(None, 1)                 # Ctrl+C in that window is not meant for us
    conn.event("ready", bus=True)
    for message, _ in conn.messages():
        value = None
        try:
            value = shell_in(**message["p"]) if message["m"] == "shell" else in_front(message["p"]["window"])
        except OSError as e:
            print(f"terminals: {e}", file=sys.stderr, flush=True)
        conn.answer(message["id"], {"value": value, "bus": True})
    return 0


if __name__ == "__main__":
    sys.exit(main())
