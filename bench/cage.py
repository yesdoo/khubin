#!/usr/bin/env python3
"""Start one program of a virtual desktop so that it cannot harm the computer it runs on.

    python3 -I cage.py JOB.json program [args...]

JOB.json holds {"env": {...}, "write": [folders]}: the whole environment of the program and the only
folders it may write to.

On a virtual desktop the AI under test really clicks and types, with the rights of the person who owns this
computer. A wrong click in a file manager or a wrong line in a terminal must not be able to delete that person's
files. So before the program starts it gives up, for itself and for everything it starts later:

- writing outside the listed folders (Landlock: works without root and inside any terminal);
- sending signals to programs outside, so that "pkill chrome" typed on a virtual desktop cannot end the
  person's own Chrome;
- gaining rights through sudo and similar programs.
"""
from __future__ import annotations

import ctypes
import json
import os
import struct
import sys

SYS_CREATE_RULESET, SYS_ADD_RULE, SYS_RESTRICT_SELF = 444, 445, 446
PR_SET_NO_NEW_PRIVS = 38
RULE_PATH_BENEATH = 1
SCOPE_SIGNAL = 1 << 1

# Every right that changes a file system. Reading and running programs is not restricted.
WRITE_FILE = 1 << 1
REMOVE_AND_MAKE = sum(1 << n for n in range(4, 13))
REFER, TRUNCATE = 1 << 13, 1 << 14
FILE_RIGHTS = WRITE_FILE | TRUNCATE        # the only ones that make sense on a single file such as /dev/null


def confine(folders: list[str]) -> None:
    """Allow writing only below `folders`, for this process and all its future children."""
    libc = ctypes.CDLL(None, use_errno=True)

    def call(number: int, *args: object) -> int:
        r = libc.syscall(number, *args)
        if r < 0:
            raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
        return r

    abi = call(SYS_CREATE_RULESET, None, ctypes.c_size_t(0), ctypes.c_uint32(1))
    rights = WRITE_FILE | REMOVE_AND_MAKE | (REFER if abi >= 2 else 0) | (TRUNCATE if abi >= 3 else 0)
    if abi >= 6:
        attr = struct.pack("=QQQ", rights, 0, SCOPE_SIGNAL)
    else:
        attr = struct.pack("=Q", rights)
    rules = call(SYS_CREATE_RULESET, attr, ctypes.c_size_t(len(attr)), ctypes.c_uint32(0))
    for folder in folders:
        fd = os.open(folder, os.O_PATH | os.O_CLOEXEC)
        allowed = rights if os.path.isdir(folder) else rights & FILE_RIGHTS
        call(SYS_ADD_RULE, rules, RULE_PATH_BENEATH, struct.pack("=Qi", allowed, fd), ctypes.c_uint32(0))
        os.close(fd)
    if libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "no_new_privs")
    call(SYS_RESTRICT_SELF, rules, ctypes.c_uint32(0))
    os.close(rules)


def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as f:
        job = json.load(f)
    argv = sys.argv[2:]
    try:
        confine(job["write"])
    except OSError as e:
        # Better no desktop than an unprotected one: the AI on it could reach the person's own files.
        sys.exit(f"cage: this computer cannot keep {argv[0]} inside the virtual desktop ({e}); not starting it")
    try:
        os.execvpe(argv[0], argv, job["env"])
    except OSError as e:
        print(f"cage: cannot start {argv[0]}: {e.strerror}", file=sys.stderr)
        sys.exit(127)


if __name__ == "__main__":
    main()
