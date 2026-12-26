"""The processes of this Mac, asked from the kernel: which one has the keyboard in a terminal, how much of the processor one has used, and
which file one runs from. That needs no permission, and it works for the processes of every user: `login`, which stands between
Terminal and its shell, belongs to root.
"""
from __future__ import annotations

import ctypes as C
import os
import re
import struct
from functools import lru_cache
from typing import NamedTuple

from .. import terminals
from ..terminals import Process

LOOKS = re.compile(r"terminal|iterm|ghostty|alacritty|kitty|wezterm|warp|hyper|tabby", re.I)        # the name of a program; not Console, which shows logs
# iTerm hands its shells to servers that live on when iTerm ends, and which are not its children. Their name has a version behind it.
SERVERS = {"iTerm2": "iTermServer"}

IN_AN_APP = re.compile(r"\.app/", re.I)
KERN, PROC, EVERY, ARGUMENTS = 1, 14, 0, 49     # CTL_KERN, KERN_PROC, KERN_PROC_ALL, KERN_PROCARGS2 of sys/sysctl.h
SIZE = 648                      # struct kinfo_proc on 64 bits
AT_PID, AT_NAME, AT_PARENT, AT_GROUP, AT_TTY, AT_FRONT, AT_FLAGS = 40, 243, 560, 564, 572, 576, 612
LEADER = 2                      # EPROC_SLEADER: it leads the session on its terminal
LONGEST_PATH = 4096             # PROC_PIDPATHINFO_MAXSIZE
LONGEST_LINE = 1 << 20          # ARG_MAX: the kernel does not say how much there is, so there has to be room for all of it


class Usage(C.Structure):
    """rusage_info_v0"""
    _fields_ = [("uuid", C.c_uint8 * 16), ("user", C.c_uint64), ("system", C.c_uint64), ("more", C.c_uint64 * 8)]


class Timebase(C.Structure):
    _fields_ = [("numer", C.c_uint32), ("denom", C.c_uint32)]


class Known(NamedTuple):
    """One line of the kernel's list. It cannot be asked for the session, only who leads one."""
    pid: int
    name: str                   # at most 16 letters
    leader: bool
    process: Process


@lru_cache(1)
def _system() -> C.CDLL:
    lib = C.CDLL("/usr/lib/libSystem.B.dylib")
    lib.sysctl.argtypes = [C.POINTER(C.c_int), C.c_uint, C.c_void_p, C.POINTER(C.c_size_t), C.c_void_p, C.c_size_t]
    lib.proc_pidpath.argtypes = [C.c_int, C.c_void_p, C.c_uint32]
    lib.proc_pid_rusage.argtypes = [C.c_int, C.c_int, C.c_void_p]
    lib.mach_timebase_info.argtypes = [C.POINTER(Timebase)]
    return lib


# ------------------------------------------------------------------ what one process is


def path(pid: int) -> str:
    """The file it runs from, "" when it has ended. Some seconds after its start Chrome makes a copy of itself (code_sign_clone), so that an update
    cannot disturb it, and from then on the kernel names that one. It still knows what the process was started with."""
    buffer = C.create_string_buffer(LONGEST_PATH)
    length = _system().proc_pidpath(pid, buffer, LONGEST_PATH) if pid > 0 else 0
    now = buffer.raw[:length].decode(errors="replace") if length > 0 else ""
    if IN_AN_APP.search(now):
        return now
    first = started_as(_arguments(pid))
    return first if not now or IN_AN_APP.search(first) else now


def cpu_seconds(pid: int) -> float:
    """0 also for a process of somebody else."""
    used = Usage()
    if pid <= 0 or _system().proc_pid_rusage(pid, 0, C.byref(used)):
        return 0.0
    return (used.user + used.system) * _tick()


@lru_cache(1)
def _tick() -> float:
    """These times count in ticks of the processor's clock and not in nanoseconds: 24 million a second on Apple silicon."""
    base = Timebase()
    _system().mach_timebase_info(C.byref(base))
    return base.numer / base.denom / 1e9


def _arguments(pid: int) -> bytes:
    """b"" for a process of somebody else."""
    buffer, size = C.create_string_buffer(LONGEST_LINE), C.c_size_t(LONGEST_LINE)
    return b"" if pid <= 0 or _system().sysctl((C.c_int * 3)(KERN, ARGUMENTS, pid), 3, buffer, C.byref(size), None, 0) else buffer.raw[:size.value]


def started_as(raw: bytes) -> str:
    return raw[4:].partition(b"\0")[0].decode(errors="replace")


def arguments(raw: bytes) -> list[str]:
    """The kernel's answer: how many words, the path of the program, zeros up to an even place, the words, and then the
    environment, which may hold secrets and is not looked at."""
    if len(raw) < 4:
        return []
    count = max(0, struct.unpack_from("<i", raw)[0])
    rest = raw[4:].partition(b"\0")[2].lstrip(b"\0")
    return [w.decode(errors="replace") for w in rest.split(b"\0", count)[:count]]


# ------------------------------------------------------------------ all of them


def _every() -> list[Known]:
    """Takes some 2 ms."""
    name, room = (C.c_int * 3)(KERN, PROC, EVERY), C.c_size_t(0)
    _system().sysctl(name, 3, None, C.byref(room), None, 0)
    for _ in range(4):                          # programs start in the meantime
        size = C.c_size_t(room.value + 64 * SIZE)
        buffer = C.create_string_buffer(size.value)
        if not _system().sysctl(name, 3, buffer, C.byref(size), None, 0):
            return parsed(buffer.raw[:size.value])
        room.value *= 2
    return []


def parsed(raw: bytes) -> list[Known]:
    out = []
    for at in range(0, len(raw) - SIZE + 1, SIZE):
        pid, parent, group, tty, front, flags = (struct.unpack_from("<i", raw, at + n)[0] for n in (AT_PID, AT_PARENT, AT_GROUP, AT_TTY, AT_FRONT, AT_FLAGS))
        name = raw[at + AT_NAME:at + AT_NAME + 17].split(b"\0", 1)[0].decode(errors="replace")
        leads = bool(flags & LEADER)
        out.append(Known(pid, name, leads, Process(parent, group, pid if leads else 0, 0 if tty == -1 else tty, front)))
    return out


def arranged(found: list[Known], window: int, program: str) -> dict[int, Process]:
    """As terminals.in_front wants them: the shell leads its terminal, and is somewhere below the program that has the window."""
    server = SERVERS.get(program)
    by_pid = {k.pid: k for k in found}
    out = {}
    for k in found:
        above, p = by_pid.get(k.process.parent), k.process
        if k.name == "login" and k.leader:
            p = p._replace(session=0, tty=0)            # it only waits, in a group of its own, until the shell has ended
        elif above and above.name == "login" and above.leader and p.tty == above.process.tty:
            p = p._replace(session=k.pid)
        elif server and k.name.startswith(server):
            p = p._replace(parent=window)
        out[k.pid] = p
    return out


def in_front(window: int) -> str | None:
    """See terminals.in_front. window: the process that it belongs to."""
    found = _every()
    names = {k.pid: k.name for k in found}

    def name(pid: int) -> str:
        return terminals.called(os.path.basename(path(pid)) or names[pid].lstrip("-"), arguments(_arguments(pid)))
    return terminals.in_front(window, arranged(found, window, names.get(window, "")), name)
