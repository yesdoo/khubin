"""All that Windows brings along for the driver, in one piece: see System in driver/system.py."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

from ..keys import Combo
from ..system import NotHere, Window
from . import programs as installed
from . import reach, windows
from .capture.monitors import displays, is_remote
from .forward import Awake, leave
from .hand import Hand
from .keyboard import Keyboard
from .process import Exact, begin
from .screen import Screen
from .send import sender
from .strokes import layouts
from .watch import Watch

FILES = {"CabinetWClass", "ExploreWClass", *windows.ICONS}          # the windows of the Explorer, and the icons on the desktop
HIDDEN, SYSTEM = 0x2, 0x4                                           # FILE_ATTRIBUTE_...


class Desktop:
    Screen, Hand, Keyboard, Watch = Screen, Hand, Keyboard, Watch
    READER = "khubin.driver.win.reader"
    WATCHER = "khubin.driver.win.lookout"       # a thread of the driver has needed up to 824 ms to hear the person
    NAMES_MS = 250         # the picture takes 145 to 175 anyway, and the Explorer is seldom done in 140
    COMMAND = "ctrl"
    CLOSES_WINDOW = frozenset({(("Alt_L",), "F4"), (("Alt_L",), "Tab")})
    MAY_CLOSE_WINDOW = frozenset({*((("Control_L",), k) for k in "wnosp"), (("Control_L",), "F4"), *((("Control_L", "Shift_L"), k) for k in "nsp"),
                                  *((("Super_L",), k) for k in "der")})

    def __init__(self) -> None:
        self._awake, self._exact = Awake(), Exact()

    def prepare(self, aside: Callable[[bool], None]) -> None:
        begin()
        Screen.aside = staticmethod(aside)
        if not displays():
            raise NotHere("there is no monitor here: a service, or a session without a screen")

    def run(self, work: Callable[[], None]) -> None:
        work()

    def ours_has_keyboard(self, window: int) -> None:
        """Windows knows."""

    def about(self) -> dict[str, Any]:
        v = sys.getwindowsversion()
        return {"wm": f"Windows {v.major}.{v.minor}.{v.build}", "layouts": [f"{h & 0xFFFFFFFF:08x}" for h in layouts()],
                "remote": is_remote(), "rights": hex(reach.our_level())}

    def allowed(self) -> dict[str, bool]:
        """Windows asks nobody. What it refuses it refuses for a single window or for a while: `reachable`, `locked`."""
        return {"screen": True, "control": True}

    def allow(self, what: str) -> None:
        pass

    def keeps(self, combo: Combo) -> bool:
        """Win+D, Alt+Tab, Ctrl+Esc, Ctrl+Shift+Esc, Ctrl+Alt+Del, louder, softer."""
        held = {*combo.mods, combo.key}
        return ("Super_L" in held or held >= {"Alt_L", "Tab"} or held >= {"Alt_L", "Escape"} or held >= {"Control_L", "Escape"} or
                held >= {"Control_L", "Alt_L", "Delete"} or combo.key.startswith(("XF86Audio", "XF86Calc", "XF86Mail", "Print")))

    # ---- locking, sleeping, the overview

    def locked(self) -> str:
        return reach.locked()

    def stay_awake(self, on: bool) -> None:
        self._exact.set(on)                     # this is also when short waits have to be short
        self._awake.set(on)

    def overview_is_open(self) -> bool:
        return windows.class_of(windows.front()) in windows.ALL_WINDOWS

    def leave_overview(self) -> None:
        """Start and the search take the keys as well, and lie over what comes."""
        if windows.class_of(windows.front()) in windows.COVERS:
            leave()

    # ---- programs

    def programs(self) -> dict[str, Any]:
        return installed.programs()

    def default_for(self, what: str) -> str:
        return installed.default_for(what)

    def owners(self, window: Window, programs: dict[str, Any]) -> set[str]:
        return installed.owners(window, programs)

    def start(self, program: Any, addresses: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None:
        sender().nudge()                        # Windows lets the new window have the keyboard when the last input came from who has started it
        installed.start(program, addresses, new, failed)

    def runs_code(self, path: str) -> bool:
        return installed.runs_code(path)

    def hides(self, path: str) -> bool:
        """The Explorer shows neither, unless somebody has told it to. What is above their own folder does not matter."""
        home = os.path.realpath(Path.home())
        while path != home:
            try:
                if os.stat(path).st_file_attributes & (HIDDEN | SYSTEM):
                    return True
            except OSError:
                pass
            path, before = os.path.dirname(path), path
            if path == before or not os.path.basename(path):
                return False                    # the root of a drive carries both marks
        return False

    def is_files(self, window: Window) -> bool:
        return windows.class_of(window.id) in FILES

    def is_terminal(self, window: Window) -> bool:
        return installed.is_terminal(window)

    def in_front_of_terminal(self, window: Window) -> str | None:
        return installed.in_front_of_terminal(window)

    def cpu_seconds(self, pid: int) -> float:
        return installed.cpu_seconds(pid)


system = Desktop()
