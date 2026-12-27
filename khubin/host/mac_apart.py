"""python -m khubin.host.mac_apart PROGRAM [words]: becomes that program, with none of the permissions that the person has given to Khubin.

A Mac lends them to whatever a program starts. The programs of others that we bring along (tied.py) lie in a folder where every other program of the person
could exchange them, and that one would see the screen and press keys in our name. So macOS is told that this one answers for itself. The call is not
documented; browsers use it for the programs that they start. Without it nothing is started at all: this file could be used to borrow our permissions."""
from __future__ import annotations

import ctypes as C
import os
import signal
import sys

SETEXEC = 0x40                          # POSIX_SPAWN_SETEXEC: in the place of this process, with its number and its pipes


def become(command: list[str]) -> str:
    """Comes back only when it has failed, with the reason."""
    system, how = C.CDLL(None), C.c_void_p()
    if not hasattr(system, "responsibility_spawnattrs_setdisclaim"):
        return "this macOS cannot start a program without lending it our permissions"
    for ignored in (signal.SIGPIPE, signal.SIGXFSZ):                    # by Python, and it would be handed on
        signal.signal(ignored, signal.SIG_DFL)
    words = (C.c_char_p * (len(command) + 1))(*map(os.fsencode, command))
    surroundings = (C.c_char_p * (len(os.environ) + 1))(*(os.fsencode(f"{k}={v}") for k, v in os.environ.items()))
    system.posix_spawnattr_setflags.argtypes = C.POINTER(C.c_void_p), C.c_short
    wrong = system.posix_spawnattr_init(C.byref(how)) or system.posix_spawnattr_setflags(C.byref(how), SETEXEC) or \
        system.responsibility_spawnattrs_setdisclaim(C.byref(how), 1) or system.posix_spawn(None, words[0], None, C.byref(how), words, surroundings)
    return os.strerror(wrong)


if __name__ == "__main__":
    sys.exit(f"{sys.argv[1]}: {become(sys.argv[1:])}")
