"""Starting together with the Mac: the switch "Open at Login" of System Settings > General > Login Items.

    is_on()             -> True, False
    switch(True)        -> raises ValueError with words for the person when macOS does not take it
    began_with_login()  -> was this start one of those? Then no window is shown, only the shortcut waits.

macOS keeps the setting, and the person may change it there. So it is asked each time and never remembered here. The way by
SMAppService (macOS 13 and later) shows Khubin with its own name and icon. It needs a signed program; AeroSpace does it with a
certificate that its author has made himself. When macOS refuses, a file in ~/Library/LaunchAgents does the same with a less
friendly name in System Settings.
"""
from __future__ import annotations

import os
import plistlib
from pathlib import Path

ID = "app.khubin.Khubin"                # the id of the finished program
NOT_REGISTERED, ENABLED, NEEDS_YES, NOT_FOUND = 0, 1, 2, 3        # SMAppService.Status


def _bundle() -> str:
    """The folder of the finished program, "" when Khubin runs from its source. Then macOS takes the Python for the program, and that lies in
    a Python.app of its own (org.python.python), which must not be started with every login."""
    from Foundation import NSBundle
    bundle = NSBundle.mainBundle()
    return str(bundle.bundlePath()) if bundle.bundleIdentifier() == ID else ""


def _service() -> object:
    from ServiceManagement import SMAppService
    return SMAppService.mainAppService()


def agent() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{ID}.login.plist"


def is_on() -> bool:
    return agent().exists() or bool(_bundle()) and _service().status() == ENABLED


def switch(on: bool) -> None:
    if not on:
        agent().unlink(missing_ok=True)
        if _bundle() and _service().status() in (ENABLED, NEEDS_YES):
            _service().unregisterAndReturnError_(None)
        return
    if not (folder := _bundle()):
        raise ValueError("there is no installed Khubin that could be started")
    if folder.startswith(("/Volumes/", "/private/var/folders/")):          # still on its disk image, or in the place macOS runs it from then
        raise ValueError("Khubin has to be moved to the folder Applications first")
    done, error = _service().registerAndReturnError_(None)
    status = _service().status()
    if status == NEEDS_YES:                     # the person has switched it off there once: only they can switch it on again
        type(_service()).openSystemSettingsLoginItems()
        raise ValueError("please switch on Khubin in the list that has just opened")
    if not done and status != ENABLED:
        print(f"login: macOS does not register Khubin: {error}; using a file instead", flush=True)
        write_agent(folder)


def write_agent(folder: str) -> None:
    """Works from the next login on. It starts the program file itself, because only so it can be told why it was started."""
    from .bundles import read
    b = read(folder)
    runs = f"{folder}/Contents/MacOS/{b.info['CFBundleExecutable'] if b else 'Khubin'}"
    agent().parent.mkdir(parents=True, exist_ok=True)
    with open(agent(), "wb") as f:
        plistlib.dump({"Label": f"{ID}.login", "ProgramArguments": [runs, "background"], "RunAtLoad": True, "ProcessType": "Interactive",
                       "LimitLoadToSessionType": "Aqua", "AssociatedBundleIdentifiers": [ID]}, f)
    os.chmod(agent(), 0o644)


def began_with_login() -> bool:
    """Only to be asked in applicationDidFinishLaunching_, before any other event."""
    from Foundation import NSAppleEventManager
    event = NSAppleEventManager.sharedAppleEventManager().currentAppleEvent()
    if event is None or event.eventID() != _four("oapp"):
        return False
    why = event.paramDescriptorForKeyword_(_four("prdt"))
    return why is not None and why.enumCodeValue() == _four("lgit")        # keyAELaunchedAsLogInItem, AERegistry.h


def _four(letters: str) -> int:
    return int.from_bytes(letters.encode(), "big")
