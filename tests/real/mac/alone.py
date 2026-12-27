"""python alone.py PROGRAM ...: becomes this program, and one that macOS holds responsible for itself. Whatever a job on GitHub's machines starts has all the
permissions of the agent that runs the job; a program that is on its own has none, like a Khubin that somebody has just installed."""
import ctypes as C
import os
import sys

SETEXEC = 0x40                  # POSIX_SPAWN_SETEXEC: in the place of this process
lib = C.CDLL("/usr/lib/libSystem.B.dylib")
attributes = C.c_void_p()
lib.posix_spawnattr_init(C.byref(attributes))
lib.posix_spawnattr_setflags(C.byref(attributes), C.c_short(SETEXEC))
lib.responsibility_spawnattrs_setdisclaim(C.byref(attributes), 1)
words = [w.encode() for w in sys.argv[1:]]
argv = (C.c_char_p * (len(words) + 1))(*words, None)
settings = [f"{k}={v}".encode() for k, v in os.environ.items()]
envp = (C.c_char_p * (len(settings) + 1))(*settings, None)
wrong = lib.posix_spawn(C.byref(C.c_int()), argv[0], None, C.byref(attributes), argv, envp)
sys.exit(f"posix_spawn: {os.strerror(wrong)}")
