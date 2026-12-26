"""What runs in a terminal at this moment: the shell that waits at its prompt, or something that it has started.

    in_front(pid, id_)   -> "" at the prompt, "nano" or "cat less" for what has the keyboard, None when that is not certain

Enter at the prompt runs a command. In an editor it begins a new line, and whoever asks something takes it for the answer. The
kernel knows for each terminal device which group of processes it listens to. With one tab that is enough, and needs no
permission. With several tabs one has to know which device the front tab has, and only the terminal program can tell: see
`device_in_front`, which needs the permission to control that program (Automation). Without it the answer is None, and Khubin
asks the person before it presses Enter.
"""
from __future__ import annotations

import ctypes as C
import os
import re
import subprocess
from typing import Callable, Iterable

from . import processes
from .processes import NO_TTY, Process

LOOKS = re.compile(r"terminal|iterm|ghostty|alacritty|kitty|wezterm|warp|hyper|tabby", re.I)        # for the name or the id of a program
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh", "csh", "tcsh", "nu", "pwsh"}
# iTerm hands its shells to servers that live on when iTerm ends, and which are not its children. Their name has a version behind it.
HELPERS = {"com.googlecode.iterm2": re.compile(r"iTermServer")}
SCRIPTS = {
    "com.apple.Terminal": 'tell application id "com.apple.Terminal" to get tty of selected tab of front window',         # not looked up
    "com.googlecode.iterm2": 'tell application id "com.googlecode.iterm2" to get tty of current session of current window',
    "com.mitchellh.ghostty": 'tell application id "com.mitchellh.ghostty" to get tty of focused terminal of selected tab of front window'}
ALLOWED, WOULD_ASK, REFUSED, NOT_RUNNING = 0, -1744, -1743, -600


def in_front(window: int, id_: str = "") -> str | None:
    found = processes.every()
    devices = devices_of(found, window, HELPERS.get(id_))
    if not devices:
        return None
    if len(devices) > 1:
        path = device_in_front(id_)
        try:
            device = os.stat(path).st_rdev if path.startswith("/dev/tty") else NO_TTY
        except OSError:
            device = NO_TTY
        if device not in devices:
            return None
        devices = {device}
    return runs_on(found, devices.pop(), called)


def devices_of(found: dict[int, Process], window: int, helper: re.Pattern | None = None) -> set[int]:
    """The terminal devices of everything that was started by this program."""
    below: dict[int, list[int]] = {}
    for pid, p in found.items():
        below.setdefault(p.parent, []).append(pid)
    devices, todo, seen = set(), [window, *(pid for pid, p in found.items() if helper and helper.match(p.name))], set()
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        todo += below.get(pid, [])
        if pid in found and pid != window and found[pid].tty != NO_TTY:
            devices.add(found[pid].tty)
    return devices


def runs_on(found: dict[int, Process], device: int, name: Callable[[int, Process], str]) -> str | None:
    """`login`, which Terminal puts before the shell, waits in another group and does not count."""
    there = {pid: p for pid, p in found.items() if p.tty == device}
    front = next((p.front for p in there.values()), 0)
    group = [pid for pid in sorted(there) if there[pid].group == front]
    names = [n for pid in group if (n := name(pid, there[pid]))]
    if not names:
        return None
    first = there[group[0]]
    parent = there.get(first.parent)
    started_by_a_shell = parent is not None and parent.name.lstrip("-") in SHELLS
    if len(names) == 1 and names[0] in SHELLS and not started_by_a_shell:
        return ""
    return " ".join(dict.fromkeys(names))


def called(pid: int, p: Process) -> str:
    """What a person would call it: a script by its own name and not by that of the shell which reads it."""
    name = os.path.basename(processes.path(pid)) or p.name.lstrip("-")
    script = next((w for w in processes.words(pid)[1:] if w and not w.startswith("-")), "") if name in SHELLS else ""
    return os.path.basename(script) or name


# ------------------------------------------------------------------ which tab


def device_in_front(id_: str) -> str:
    """The device of the tab in front, such as "/dev/ttys003". "" when the program cannot tell or we may not ask it."""
    if id_ not in SCRIPTS or may_control(id_) != ALLOWED:
        return ""
    try:
        done = subprocess.run(["/usr/bin/osascript", "-e", SCRIPTS[id_]], capture_output=True, timeout=1.0, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.decode(errors="replace").strip()


class _Address(C.Structure):
    _pack_, _layout_ = 2, "ms"              # AEDataModel.h: #pragma pack(push, 2); the second is wanted by Python 3.14 and later
    _fields_ = [("kind", C.c_uint32), ("data", C.c_void_p)]


def _four(letters: str) -> int:
    return int.from_bytes(letters.encode(), "big")


def may_control(id_: str, ask: bool = False) -> int:
    """ALLOWED, WOULD_ASK, REFUSED or NOT_RUNNING. With `ask` macOS puts the question to the person, once and for all, and this
    waits for the answer: never on the main thread. Khubin's Info.plist needs NSAppleEventsUsageDescription for that."""
    lib = C.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
    address, name = _Address(), id_.encode()
    lib.AECreateDesc.argtypes = [C.c_uint32, C.c_char_p, C.c_long, C.POINTER(_Address)]
    lib.AECreateDesc.restype = C.c_int16
    lib.AEDeterminePermissionToAutomateTarget.argtypes = [C.POINTER(_Address), C.c_uint32, C.c_uint32, C.c_ubyte]
    lib.AEDeterminePermissionToAutomateTarget.restype = C.c_int32
    lib.AEDisposeDesc.argtypes = [C.POINTER(_Address)]
    if lib.AECreateDesc(_four("bund"), name, len(name), C.byref(address)):
        return NOT_RUNNING
    try:
        return lib.AEDeterminePermissionToAutomateTarget(C.byref(address), _four("****"), _four("****"), ask)
    finally:
        lib.AEDisposeDesc(C.byref(address))


def newest(devices: Iterable[int]) -> int:
    """The device that something was typed into last. Only a hint, for an experiment: reading a key changes the time of the
    device, so the tab the AI has just typed into should be this one."""
    times = {}
    for name in os.listdir("/dev"):
        if name.startswith("ttys"):
            s = os.stat(f"/dev/{name}")
            if s.st_rdev in devices:
                times[s.st_rdev] = s.st_atime
    return max(times, key=times.get) if times else NO_TTY
