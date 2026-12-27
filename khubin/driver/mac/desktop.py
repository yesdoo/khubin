"""All that a Mac brings along for the driver, in one piece: see System in driver/system.py."""
from __future__ import annotations

import os
import sys
from contextlib import suppress
from functools import cached_property
from types import ModuleType
from typing import Any, Callable, Sequence

from ..keys import Combo
from ..system import NotAllowed, NotHere, Program, Window
from . import carbon, hotkey, mainloop, rights, session, whose, windows
from .hand import Hand
from .keyboard import Keyboard
from .keymap import MEDIA, STATES, TYPING, Layout
from .mainloop import on_main
from .screen import Ours, Screen
from .watch import Watch

CMD, SHIFT = "Super_L", "Shift_L"
# macOS takes these without having them in the list of its shortcuts.
KEPT = {((CMD,), "Tab"), ((CMD, SHIFT), "Tab"), (("Alt_L", CMD), "Escape"), (("Control_L", CMD), "q"), ((CMD, SHIFT), "q"), (("Alt_L", CMD, SHIFT), "q")}


class Desktop:
    Screen, Hand, Keyboard, Watch = Screen, Hand, Keyboard, Watch
    READER = "khubin.driver.mac.reader"
    WATCHER = "khubin.driver.mac.watcher"
    NAMES_MS = 140
    COMMAND = "super"
    CLOSES_WINDOW = frozenset({((CMD,), "q"), ((CMD,), "Tab"), ((CMD,), "h"), ((CMD,), "m")})
    MAY_CLOSE_WINDOW = frozenset({*(((CMD,), k) for k in "wnosp,`"), *(((CMD, SHIFT), k) for k in "nspw")})

    def __init__(self) -> None:
        self._awake = session.Awake()

    def prepare(self, aside: Callable[[bool], None]) -> None:
        if not session.is_there():
            raise NotHere("nobody is logged in at the screen of this Mac")
        mainloop.stay_out_of_the_dock()
        Ours.aside = aside

    def run(self, work: Callable[[], None]) -> None:
        def and_close() -> None:
            try:
                work()
            finally:
                if "khubin.driver.mac.camera" in sys.modules:
                    sys.modules["khubin.driver.mac.camera"].leave()
        mainloop.run(and_close)

    def ours_has_keyboard(self, window: int) -> int:
        Ours.has_keyboard = window
        return windows.active() if window else 0

    def about(self) -> dict[str, Any]:
        return {"wm": f"macOS {'.'.join(map(str, rights.version()))}", "layouts": _on_main(carbon.layouts, [])}

    def allowed(self) -> dict[str, bool]:
        return rights.second.told(rights.allowed(), self._first_look)

    def _first_look(self) -> None:
        from . import camera, monitors
        with suppress(camera.NoPicture, NotAllowed):
            camera.camera(False, monitors.monitors()[0]).picture()

    def allow(self, what: str) -> None:
        rights.allow(what)

    def keeps(self, combo: Combo) -> bool:
        mods = tuple(sorted(combo.mods))
        if combo.key in MEDIA or (mods, combo.key) in {(tuple(sorted(m)), k) for m, k in KEPT}:
            return True

        def in_the_list() -> bool:
            found = hotkey.keys_of(combo, Layout(lambda: carbon.translate_layout(STATES, TYPING)))
            return bool(found) and found[:2] in hotkey.of_the_system()
        return _on_main(in_the_list, False)

    # ---- locking, sleeping, the overview

    def locked(self) -> str:
        return "lock" if session.is_locked() else ""

    def stay_awake(self, on: bool) -> None:
        self._awake.set(on)
        from . import camera
        camera.at_work(on)

    def overview_is_open(self) -> bool:
        return session.overview_is_open()

    def leave_overview(self) -> None:
        session.leave_overview()

    # ---- programs

    @cached_property
    def _installed(self) -> ModuleType:
        from . import programs
        return programs

    def programs(self) -> dict[str, Program]:
        return self._installed.programs()

    def default_for(self, what: str) -> str:
        return self._installed.default_for(what)

    def owners(self, window: Window, programs: dict[str, Program]) -> set[str]:
        return self._installed.owners(window, programs)

    def start(self, program: Program, addresses: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None:
        self._installed.start(program, addresses, new, failed)

    def runs_code(self, path: str) -> bool:
        return self._installed.runs_code(path)

    def hides(self, path: str) -> bool:
        """Such as ~/Library: the Finder leaves it out because of a mark on the folder."""
        home = os.path.realpath(os.path.expanduser("~"))
        while path not in ("", "/", home):
            try:
                if os.stat(path).st_flags & 0x8000:     # UF_HIDDEN
                    return True
            except OSError:
                pass
            path = os.path.dirname(path)
        return False

    def is_files(self, window: Window) -> bool:
        return whose.FINDER in window.names

    def is_terminal(self, window: Window) -> bool:
        return self._installed.is_terminal(window)

    def in_front_of_terminal(self, window: Window) -> str | None:
        return self._installed.in_front_of_terminal(window)

    def cpu_seconds(self, pid: int) -> float:
        return self._installed.cpu_seconds(pid)


def _on_main(ask: Callable[[], Any], else_: Any) -> Any:
    try:
        return on_main(ask)
    except TimeoutError as e:
        print(f"driver: {e}", file=sys.stderr, flush=True)
        return else_


system = Desktop()
