"""The computer around the screen: folders, processes, the channel for the `khubin` command, secrets, the login, notifications, and
the words in which the person and the AI speak of it.

    from .. import host
    host.config_dir()

Each system has a module with all of these names (linux.py, mac.py, win.py); shared code uses them through here and never asks where it
runs. What Linux and macOS share is in unix.py. Each of these modules can be imported on every computer, so that what it says and decides
can be tested there: what only its own system has, it imports inside the function that needs it.

Folders (KHUBIN_HOME moves all of them below one folder, for tests; see `moved`):
    config_dir() state_dir() cache_dir() models_dir() runtime_dir()  -> Path
Words and habits:
    NAME                "linux", "mac" or "win": for the log, for reports and for the words of the first start, never for a decision
    DEFAULTS            dict: hotkey; second_hotkey where another program may well have the first; and blocked_apps, programs of the system itself that
                        keep passwords, in addition to those in core/settings.py
    TEXTS               dict: sentences for the person that are different here, (Thai, English). They win over those in core/texts.py
    PROMPT              dict: what the AI has to know about this system. It fills the gaps in core/prompt.py
    COMMAND             "ctrl" or "super": the key that copies, pastes and closes a tab here (Super is Cmd on a Mac)
    KEYS                dict: keys that are not the same everywhere, as the AI and people write them, see `KEYS` below
    SHELL               "bash", "zsh" or "windows" (PowerShell and cmd): whose commands core/commands.py finds harmless in a terminal
    MIC_SETTINGS        the address, for open_page, of the settings in which somebody lets programs use the microphone; "" where there are none
    LAN_REFUSED         int: the error with which the system ends every connection to another computer in the local network at once, as long as the person has
                        not allowed it (macOS). 0 where nobody has to
    machine()           -> str: system, version and processor as people call them, "Windows 11, build 26200, AMD64". For reports
    version()           -> (int, int): of macOS, whose settings change their names from version to version. (0, 0) elsewhere
    language()          -> str: "th" or "en", the language of this desktop: for the very first page that somebody sees
Starting:
    prepare()           the first thing that every process of ours does, helpers too: khubin/__init__.py calls it. What this system needs before anything
                        else is imported. It may be called twice, takes no time, and never raises
    trouble()           -> str: "" or why Khubin cannot run here: no_screen, wayland, too_old, no_webview2. TEXTS has the words for it, also those of `khubin doctor`
    away()              -> bool: we run from a place where nothing lasts, neither what the person allows nor an update: a Mac does that with a download that
                        nobody has moved to Applications. They have to do that first
    guarded()           -> bool: the system has given this program permissions that other programs of the person do not have: macOS writes them down for the
                        app. Then it runs no code that lies outside of it, or any program could have them by leaving a file for us
    our_age()           -> float: seconds since somebody started this program
    desktop_is_gone()   -> bool: the person has logged out
    on_end(loop, f)     call f when the system wants us to leave: Ctrl+C, logout, shutdown. Always in the thread of the loop, whoever brings the news
    check_in(loop, again, leave) -> bool: tell the system that we are open. For macOS, which talks to the process that it has started: it starts nothing when
                        somebody opens Khubin once more, but says so (again), and asks to go at the end of the session (leave). True when the login has
                        started us and nobody said so on the command line: then the bar stays away. Once, in the main thread, by the core
    raised(make)        -> what make() returns. This thread and those that it starts meanwhile are served before ordinary programs, as far as the system lets us
    give_back_memory()  hand what we have freed back to the system, not only to ourselves
    fast_processors()   -> int: how many there are for long calculations: no second threads of the same processor, and not the slow ones of a Mac
Helpers:
    spawn()             -> dict: options for asyncio.create_subprocess_exec: a group of its own, no black window, low chance to outlive us
    kill_tree(process)  end a helper and all that it has started for itself, at once, and do not wait for it. process: what asyncio returned for one that was
                        started with spawn(). It may have ended already; what it had started may still run then, and has to end too
    python()            -> str: the program that runs `-m khubin.driver` and the like (inside an app this is the app itself, and it runs nothing else)
The channel (same framing as wire.py):
    await serve(handler, limit) -> an object with close(). Raises AlreadyRunning when another Khubin answers. handler(reader, writer) as asyncio
                        has it; limit: bytes in the longest line. Nobody but this person gets in, also when several are logged in. What a Khubin that
                        has crashed left behind is no reason not to start
    connect(timeout)    -> a binary stream (read, readline, write, flush, close, settimeout) to the running Khubin, for the command line. Raises NotRunning
Telling and opening:
    notify(text)        a notification of the desktop, or a box, for when there is no bar to say it with. Never raises. It may take seconds: call it in a thread
    open_page(address)  one of our own pages ("where to get a key") in the person's browser
    open_folder(path)
    tailscale()         -> (program, typed): "" when it is not installed; and what a person types in a terminal to change its settings
Starting with the login:
    login_is_on()       -> bool
    login_switch(on)    raises ValueError when Khubin is not installed, for instance when it runs from its source folder
Secrets (the key for the AI). With KHUBIN_HOME they are in a file below it (keyfile.py), and never in the person's own keyring. A keyring may take
seconds to answer: call these in a thread. Never do they show a question for a password:
    secret_get(name)    -> str | None
    secret_put(name, value)   raises OSError with a text for the log, never with the value
    secret_delete(name)       afterwards secret_get says None, also when the place where it was cannot be opened just now
    SECRET_PLACE        where that is, for the person, (Thai, English)

And a module of its own for each system, `installer`: how a new version takes the place of this one. khubin/update.py fetches and checks it before.
    installer.kind()        -> str: which file of a release belongs on this computer: linux, mac, win-x64, win-arm64. "" when we run from a source folder
    installer.system()      -> str: the version of the system, like "15.8.3", or "" when the installer itself looks whether it is new enough
    installer.hindrance()   -> str: "" or why it cannot be done here: place (nobody has moved the download to where programs belong), rights
    installer.prepare(file, version) -> Path: all that can be done while we go on running. May take minutes. Raises OSError; nothing has changed then
    installer.replace(ready)    begins what has to happen without us and returns at once; ready: what prepare has returned. Then we have to leave, and
                            Khubin comes back by itself
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

NAMES = """config_dir state_dir cache_dir models_dir runtime_dir NAME DEFAULTS TEXTS PROMPT COMMAND KEYS SHELL MIC_SETTINGS LAN_REFUSED machine version language prepare trouble away guarded our_age desktop_is_gone on_end
    raised give_back_memory fast_processors spawn kill_tree python serve connect notify open_page open_folder tailscale login_is_on login_switch secret_get secret_put
    secret_delete SECRET_PLACE check_in""".split()

# What stands in KEYS. For the plain commands (core/quick.py) and the prompt: the word for COMMAND, and one combination each.
WAYS = ("command", "top", "bottom", "back", "forward", "reload", "full_screen")
# And for the guard, any number of them, separated by spaces: send a mail; delete without the trash; sign out or shut down, the second ones only
# when no window is in front; open a box in which Enter runs a command; open the system's own search, which is no window.
RISKS = ("sends", "deletes", "leaves", "ends", "runs", "searches")


# The mode for a new folder that only this person may open. On Windows theirs are private by themselves, and with 0o700 Python would lock them to
# their owner: for a Khubin that was started once "as administrator" that is the group of administrators, and the ordinary one could never start again.
PRIVATE = 0o777 if sys.platform == "win32" else 0o700


class AlreadyRunning(Exception):
    """Another Khubin of this person is there."""


class NotRunning(Exception):
    """There is no Khubin to talk to."""


def moved(folder: str) -> Path | None:
    """Where KHUBIN_HOME, or KHUBIN_MODELS for the models alone, puts one of our folders: config, state, cache, models, run. None: where
    this system usually has it."""
    if folder == "models" and (models := os.environ.get("KHUBIN_MODELS")):
        return Path(models)
    home = os.environ.get("KHUBIN_HOME")
    return Path(home) / folder if home else None


# Each module takes NAMES as its __all__: one that lacks something cannot be loaded.
if sys.platform == "darwin":
    from . import installer_mac as installer  # noqa: F401
    from .mac import *  # noqa: F401,F403
elif sys.platform == "win32":
    from . import installer_win as installer  # noqa: F401
    from .win import *  # noqa: F401,F403
else:
    from . import installer_linux as installer  # noqa: F401
    from .linux import *  # noqa: F401,F403
