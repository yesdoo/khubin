"""Starting together with Windows: one line in the person's own part of the registry, which needs no administrator.

The counterpart of core/login.py, and like there the entry itself is the setting: the person may also switch it off in Windows (Settings,
Apps, Startup, or the Task Manager). Windows then leaves the line where it is and notes beside it that it is off.
"""
from __future__ import annotations

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"        # not documented; Electron and others rely on it
NAME = "Tandem"


def _read(where: str) -> object:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, where) as key:
            return winreg.QueryValueEx(key, NAME)[0]
    except OSError:
        return None


def is_on() -> bool:
    """The note is 12 bytes; the first one is 2 when it is on and 3 when it is off, and there is none as long as nobody has touched it."""
    note = _read(APPROVED)
    return bool(_read(RUN)) and not (isinstance(note, bytes) and note[:1] and note[0] & 1)


def switch(on: bool, program: str = "") -> None:
    """`program`: the full path of the installed Tandem.exe. Its description and its icon are what the person sees in the list of Windows, so it
    must not be pythonw.exe. Raises ValueError when there is none, for instance when Tandem runs from its source folder."""
    import winreg
    if on and not program:
        raise ValueError("there is no installed Tandem that could be started")
    for where in (RUN, APPROVED):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, where, 0, winreg.KEY_SET_VALUE) as key:
            if on and where == RUN:
                winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, f'"{program}" background')       # without the quotes a path with a space is cut in two
                continue
            try:
                winreg.DeleteValue(key, NAME)               # also the note that it is off: the person has just switched it on
            except FileNotFoundError:
                pass
