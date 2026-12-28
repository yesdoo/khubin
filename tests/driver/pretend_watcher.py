"""Watches the person on the desktop of pretend.py from a process of its own, like the WATCHER of a real system: see khubin/driver/lookout.py.

What happens there stands in the file that KHUBIN_PRETEND_WATCH names, one line for each thing, together with what a Screen would have
said at that moment. The desk writes it in tell()."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from khubin.driver.lookout import main
from khubin.driver.system import Pointer

from .pretend_system import Watch as Nearby


class Screen:
    now: dict[str, Any] = {"active": 0, "top": 0, "client": 0, "pointer": [0, 0]}

    def __init__(self, with_us: bool = False): ...

    def use(self, monitor: Any) -> None:
        System.used.append(monitor)

    def active(self) -> int:
        return System.ours or self.now["active"]

    def top_at(self, x: int, y: int, skip: Any = ()) -> int:
        return self.now["top"] if self.now["top"] not in skip else 0

    def client_at(self, x: int, y: int) -> int:
        return self.now["client"]

    def pointer(self) -> Pointer:
        return Pointer(*self.now["pointer"])

    def frame(self, id: int) -> int:
        return id


class Watch(Nearby):
    """Judges as the one of pretend_system.py does, but has to read what happens, and to tell by itself who has done it."""

    desk = SimpleNamespace(taken=set(), tells_shortcut=False)       # type: ignore[assignment]

    def __init__(self, person: Any, own: Any, layout_changed: Any):
        threading.Thread.__init__(self, daemon=True)
        self._person, self._layout_changed, self.hotkey = person, layout_changed, None
        self._ends, self._rests, self._deaf = threading.Event(), False, True       # deaf until it listens

    def sees(self) -> bool:
        return self.is_alive() and not self._rests and not self._deaf

    def rest(self, on: bool) -> None:
        if self._rests and not on:
            self._person.gaps += 1
        self._rests = on

    def end(self) -> None:
        self._ends.set()

    def run(self) -> None:
        file = Path(os.environ["KHUBIN_PRETEND_WATCH"])
        with file.open(encoding="utf-8") as f:
            f.seek(0, 2)                                # what was before that nobody has heard
            self._deaf = False
            while not self._ends.is_set():
                line = f.readline()
                if not line:
                    time.sleep(0.001)
                    f.seek(f.tell())                    # Wine takes the end of a file for the end of everything
                    continue
                m = json.loads(line)
                Screen.now = m["now"]
                what, *about = m["event"]
                self._person.turned_to(Screen.now["active"])
                if what == "deaf":
                    self._deaf = True
                elif what == "dies":
                    os._exit(3)
                elif what == "monitor":                 # answers which one it was told
                    self._person._tell("monitor", ids=[u.id for u in System.used])
                elif m["by"] != self._person.driver and not self._rests:
                    getattr(self, "_" + what)(*about)

    def _button(self, name: str, pressed: bool, at: Any) -> None:
        if pressed:
            self._person.button(self.NUMBERS[name], *Screen.now["pointer"])


class Keyless:
    """What only the driver itself has of a system."""


class System:
    ours = 0
    used: list[Any] = []
    Screen, Watch = Screen, Watch
    Hand = Keyboard = Keyless

    def prepare(self, aside: Any) -> None: ...

    def run(self, work: Any) -> None:
        """The main thread stays here, as on a Mac."""
        other = threading.Thread(target=work)
        other.start()
        other.join()

    def ours_has_keyboard(self, window: int) -> None:
        System.ours = window


if __name__ == "__main__":
    raise SystemExit(main(System()))        # type: ignore[arg-type]
