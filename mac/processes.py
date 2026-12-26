"""The processes of this Mac, asked from the kernel. That needs no permission and no AppKit, and it works for the processes of
every user: `login`, which stands between Terminal and its shell, belongs to root.

    every()      -> {pid: Process(parent, group, tty, front, leader, name)}
    path(pid)    -> "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "" when it has ended
    words(pid)   -> ["bash", "deploy.sh"], only for the person's own processes, else []
"""
from __future__ import annotations

import ctypes as C
import struct
from functools import lru_cache
from typing import NamedTuple

SYSTEM = "/usr/lib/libSystem.B.dylib"
KERN, PROC, EVERY, ARGUMENTS = 1, 14, 0, 49     # CTL_KERN, KERN_PROC, KERN_PROC_ALL, KERN_PROCARGS2 of sys/sysctl.h
SIZE = 648                      # struct kinfo_proc on 64 bits, on Apple's and on Intel's processors; Go has the same number
AT_PID, AT_NAME, AT_PARENT, AT_GROUP, AT_TTY, AT_FRONT, AT_FLAGS = 40, 243, 560, 564, 572, 576, 612
LEADER = 2                      # EPROC_SLEADER
NO_TTY = -1
LONGEST_PATH = 4096             # PROC_PIDPATHINFO_MAXSIZE
LONGEST_LINE = 1 << 20          # ARG_MAX: the kernel does not say how much there is, so there has to be room for all of it


class Process(NamedTuple):
    parent: int
    group: int
    tty: int                    # the number of its terminal, the st_rdev of /dev/ttys003; -1 for none
    front: int                  # the group that its terminal listens to
    leader: bool                # it leads the session on that terminal
    name: str                   # at most 16 letters


@lru_cache(1)
def _system() -> C.CDLL:
    lib = C.CDLL(SYSTEM, use_errno=True)
    lib.sysctl.argtypes = [C.POINTER(C.c_int), C.c_uint, C.c_void_p, C.POINTER(C.c_size_t), C.c_void_p, C.c_size_t]
    lib.proc_pidpath.argtypes = [C.c_int, C.c_void_p, C.c_uint32]
    return lib


def _sysctl(*name: int, room: int) -> bytes | None:
    """None when the kernel refuses, also because there was too little room."""
    buffer, size = C.create_string_buffer(room), C.c_size_t(room)
    if _system().sysctl((C.c_int * len(name))(*name), len(name), buffer, C.byref(size), None, 0):
        return None
    return buffer.raw[:size.value]


def every() -> dict[int, Process]:
    room = C.c_size_t(0)
    name = (C.c_int * 3)(KERN, PROC, EVERY)
    _system().sysctl(name, 3, None, C.byref(room), None, 0)
    for _ in range(4):                          # programs start in the meantime
        size = room.value + 64 * SIZE
        if (raw := _sysctl(KERN, PROC, EVERY, room=size)) is not None:
            return parsed(raw)
        room.value = size * 2
    return {}


def parsed(raw: bytes) -> dict[int, Process]:
    out = {}
    for at in range(0, len(raw) - SIZE + 1, SIZE):
        number = lambda offset: struct.unpack_from("<i", raw, at + offset)[0]
        name = raw[at + AT_NAME:at + AT_NAME + 17].split(b"\0", 1)[0].decode(errors="replace")
        out[number(AT_PID)] = Process(number(AT_PARENT), number(AT_GROUP), number(AT_TTY), number(AT_FRONT),
                                      bool(number(AT_FLAGS) & LEADER), name)
    return out


def path(pid: int) -> str:
    buffer = C.create_string_buffer(LONGEST_PATH)
    length = _system().proc_pidpath(pid, buffer, LONGEST_PATH) if pid > 0 else 0
    return buffer.raw[:length].decode(errors="replace") if length > 0 else ""


def words(pid: int) -> list[str]:
    return arguments(_sysctl(KERN, ARGUMENTS, pid, room=LONGEST_LINE) or b"")


def arguments(raw: bytes) -> list[str]:
    """The kernel's answer: how many words, the path of the program, zeros up to an even place, the words, and then the
    environment, which may hold secrets and is not looked at."""
    if len(raw) < 4:
        return []
    count, = struct.unpack_from("<i", raw)
    rest = raw[4:]
    rest = rest[rest.find(b"\0"):].lstrip(b"\0") if b"\0" in rest else b""
    return [w.decode(errors="replace") for w in rest.split(b"\0", max(0, count))[:max(0, count)]]
