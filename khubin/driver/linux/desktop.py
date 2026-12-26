"""All that a Linux desktop on Xorg brings along for the driver, in one piece: see System in driver/system.py."""
from __future__ import annotations

import re
from typing import Any, Callable, Sequence

from ..keys import Combo
from . import apps_files, lock, terminals
from . import programs as installed
from .apps_files import Program
from .hand import Hand
from .keyboard import Keyboard
from .screen import Screen
from .watch import Watch
from .windows import Window
from .x11 import Display

FILES = re.compile(r"\b(?:nautilus|nemo|thunar|pcmanfm|dolphin|caja|ding|gjs|desktop icons)\b", re.I)          # ding draws the icons on Ubuntu's desktop


class Desktop:
    Screen, Hand, Keyboard, Watch = Screen, Hand, Keyboard, Watch
    READER = "khubin.driver.linux.a11y_worker"
    WATCHER = ""                                # hearing the person takes a millisecond here, whatever else goes on
    NAMES_MS = 140
    COMMAND = "ctrl"
    CLOSES_WINDOW = frozenset({(("Alt_L",), "F4"), (("Alt_L",), "Tab"), (("Control_L",), "q")})
    MAY_CLOSE_WINDOW = frozenset({*((("Control_L",), k) for k in "wnosp"), *((("Control_L", "Shift_L"), k) for k in "nsp")})

    def __init__(self) -> None:
        self._lock, self._awake = lock.Lock(), lock.Awake()

    def prepare(self, aside: Callable[[bool], None]) -> None:
        """Nothing: the first Screen finds out whether there is an X server, and that lets us do all we need."""

    def run(self, work: Callable[[], None]) -> None:
        work()

    def ours_has_keyboard(self, window: int) -> None:
        """The X server knows."""

    def about(self) -> dict[str, Any]:
        d = Display()
        try:
            return {"wm": _window_manager(d), "layouts": _layouts(d)}
        finally:
            d.close()

    def allowed(self) -> dict[str, bool]:
        return {"screen": True, "control": True}

    def allow(self, what: str) -> None:
        pass

    def keeps(self, combo: Combo) -> bool:
        """GNOME does with Super+D, Ctrl+Alt+T, Alt+F2, louder, softer."""
        held = {*combo.mods, combo.key}
        return "Super_L" in held or held >= {"Control_L", "Alt_L"} or held == {"Alt_L", "F2"} or combo.key.startswith(("XF86", "Print"))

    # ---- locking, sleeping, the overview

    def locked(self) -> str:
        return "lock" if self._lock.is_on() else ""

    def stay_awake(self, on: bool) -> None:
        self._awake.set(on)

    def overview_is_open(self) -> bool:
        return lock.overview_is_open()

    def leave_overview(self) -> None:
        lock.leave_overview()

    # ---- programs

    def programs(self) -> dict[str, Program]:
        return apps_files.programs()

    def default_for(self, what: str) -> str:
        return installed.default_for(what)

    def owners(self, window: Window, programs: dict[str, Program]) -> set[str]:
        return installed.owners(window, programs)

    def start(self, program: Program, addresses: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None:
        installed.start(program, addresses, new, failed)

    def runs_code(self, path: str) -> bool:
        return installed.runs_code(path)

    def hides(self, path: str) -> bool:
        return False

    def is_files(self, window: Window) -> bool:
        return bool(FILES.search(f"{window.instance} {window.cls} {window.title}"))

    def is_terminal(self, window: Window) -> bool:
        return bool(terminals.LOOKS.search(f"{window.cls} {window.instance}"))

    def in_front_of_terminal(self, window: Window) -> str | None:
        return terminals.in_front(window.pid)

    def cpu_seconds(self, pid: int) -> float:
        return terminals.cpu_seconds(pid)


def _window_manager(d: Display) -> str:
    check = d.numbers(d.root, "_NET_SUPPORTING_WM_CHECK")
    return d.text(check[0], "_NET_WM_NAME") if check else ""


def _layouts(d: Display) -> list[str]:
    parts = d.text(d.root, "_XKB_RULES_NAMES").split("\0")
    return [p for p in dict.fromkeys(parts[2].split(",")) if p] if len(parts) > 2 else []


system = Desktop()
