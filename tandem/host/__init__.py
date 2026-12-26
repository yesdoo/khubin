"""The computer around the screen: folders, processes, the channel for the `tandem` command, secrets, the login, notifications.

    from .. import host
    host.config_dir()

Each system has a module with all of these names; shared code uses them through here and never asks where it runs.

Folders (TANDEM_HOME moves all of them below one folder, for tests):
    config_dir() state_dir() cache_dir() models_dir() runtime_dir()  -> Path
Words and habits:
    NAME                "linux", "mac" or "win": for the log and for reports, never for a decision
    PROMPT              str: what the AI has to know about this system, a few lines (see core/prompt.py)
    DEFAULTS            dict: settings that differ from those in core/settings.py (hotkey, blocked_apps)
    COMMAND             "ctrl" or "super": the key that copies, pastes and closes a tab here (Super is Cmd on a Mac)
Starting:
    trouble()           -> str: "" or the text (a key of core/texts.py) that says why Tandem cannot run here: no_screen, wayland, too_old
    our_age()           -> float: seconds since somebody started this program
    desktop_is_gone()   -> bool: the person has logged out
    on_end(loop, f)     call f when the system wants us to leave: Ctrl+C, logout, shutdown
    renice()            the ears and eyes ask to be less important than the program in front
Helpers:
    spawn()             -> dict: options for asyncio.create_subprocess_exec: a group of its own, no black window, low chance to outlive us
    kill_tree(process)  end a helper and all that it has started, at once
    python()            -> str: the program that runs `-m tandem.driver` and the like (inside an app this is not always sys.executable)
The channel (same framing as wire.py):
    await serve(handler) -> an object with close(). Raises AlreadyRunning when another Tandem answers. handler(reader, writer) as asyncio has it
    connect(timeout)    -> a binary stream (read, readline, write, flush, close, settimeout) to the running Tandem, for the command line. Raises NotRunning
Telling and opening:
    notify(text)        a notification of the desktop, for when there is no bar to say it with
    open_page(address)  one of our own pages ("where to get a key") in the person's browser
    open_folder(path)
Starting with the login:
    login_is_on()       -> bool
    login_switch(on)    raises ValueError when Tandem is not installed, for instance when it runs from its source folder
Secrets (the key for the AI):
    secret_get(name)    -> str | None
    secret_put(name, value)   raises OSError with a text for the log, never with the value
    secret_delete(name)
    SECRET_PLACE        str: where that is, in words: "Keychain"
"""
from __future__ import annotations

import sys


class AlreadyRunning(Exception):
    """Another Tandem of this person is there."""


class NotRunning(Exception):
    """There is no Tandem to talk to."""


if sys.platform == "darwin":
    from .mac import *  # noqa: F401,F403
elif sys.platform == "win32":
    from .win import *  # noqa: F401,F403
else:
    from .linux import *  # noqa: F401,F403
