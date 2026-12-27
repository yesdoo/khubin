"""Putting a new version in the place of this one, on Windows: its Setup (packaging/win, Inno Setup) does that, and starts it afterwards.

What we have fetched ourselves has no "mark of the web", so SmartScreen does not ask about it. Smart App Control may refuse a Setup without a certificate
that Windows knows: that is an OSError, and nothing has changed."""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

# Only a bar with the progress. UPDATE=1 is ours: Setup then starts Khubin again when it has finished.
SETUP = ("/SILENT", "/SP-", "/SUPPRESSMSGBOXES", "/NORESTART", "/UPDATE=1")
DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP, CREATE_BREAKAWAY_FROM_JOB = 0x8, 0x200, 0x1000000


def kind() -> str:
    """Setup leaves its uninstaller in our folder. There khubinw.exe lies beside it, and khubin.exe, for terminals, in bin."""
    if not any((folder / "unins000.exe").is_file() for folder in Path(sys.executable).parents[:2]):
        return ""
    return "win-arm64" if _arm() else "win-x64"


def _arm() -> bool:
    """The real processor: on one with ARM we may run translated, and the next version should not."""
    k, ours, real = ctypes.WinDLL("kernel32"), ctypes.c_ushort(), ctypes.c_ushort()
    k.IsWow64Process2.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    return bool(k.IsWow64Process2(ctypes.c_void_p(-1), ctypes.byref(ours), ctypes.byref(real))) and real.value == 0xAA64


def system() -> str:
    v = sys.getwindowsversion()
    return f"{v.major}.{v.minor}.{v.build}"


def hindrance() -> str:
    return ""


def prepare(file: Path, version: str) -> Path:
    return file


def replace(ready: Path) -> None:
    """Setup waits until we have ended. It must not end with us, as our helpers do: so out of the job that they are in, if we are in one that lets go."""
    import subprocess
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    for more in (CREATE_BREAKAWAY_FROM_JOB, 0):
        try:
            subprocess.Popen([ready, *SETUP], cwd=ready.parent, creationflags=flags | more, close_fds=True)
            return
        except PermissionError:
            if not more:
                raise
