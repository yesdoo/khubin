"""The settings: an ordinary window that can be moved, resized and closed. And choosing a new shortcut in it.

Its page is loaded when the window opens and thrown away when it closes, because it is rarely needed and a page takes tens
of megabytes. The window itself exists from the start, so that its id never changes: the driver has to know which windows
are ours.
"""
from __future__ import annotations

from typing import Callable

from .page import Page
from .system import Kit, System, Timer

LAST_WORDS = 250                            # ms the page has to hand over what is typed but not saved yet
LOOK = 100                                  # ms between two looks whether this window is still in front, while a shortcut is recorded
ON_THEIR_WAY = 400                          # ms: the keys of the new shortcut are still on their way to the core
ORDER = ("super", "ctrl", "alt", "shift")


def problem_with(held: set[str], key: str, command: str = "ctrl", hold: tuple[str, ...] = ORDER) -> str:
    """Why this combination would be a bad idea (a key of the texts), or "" when it is fine. command, hold: see Keys in system.py."""
    if not key:
        return "hotkey_bad_key"
    enough = held & set(hold)
    if not enough or (enough == {"shift"} and not _function_key(key)):
        return "hotkey_alone"                       # it would swallow normal typing
    if held in ({command}, {command, "shift"}, {"ctrl"}, {"ctrl", "shift"}) and len(key) == 1 and key.isalpha():
        return "hotkey_common"                      # copy, paste, save, new window: programs need these
    if held == {"alt"} and key in ("tab", "f4", "escape", "space"):
        return "hotkey_common"
    return ""


def written(held: set[str], key: str) -> str:
    """The way the settings write it."""
    return "+".join([*(m for m in ORDER if m in held), key])


def _function_key(key: str) -> bool:
    return len(key) > 1 and key[0] == "f" and key[1:].isdigit()


class Panel:
    SIZE, SMALLEST = (900, 680), (520, 420)

    def __init__(self, kit: Kit, system: System, receive: Callable[[str, dict], None], fill: Callable[[], None]):
        """receive: what the page says. fill: called when the page is there and has to be told everything."""
        self._kit, self._system, self._receive, self._fill = kit, system, receive, fill
        self.page: Page | None = None
        self._leaving: Timer | None = None  # ends the page after the window was closed
        self.host = system.PanelHost(kit, self.SIZE, self.SMALLEST, self.close)
        self._keys = system.Keys(kit, self.host, self._heard)
        self.recording = False              # every key is ours now, until there is a shortcut
        self.own = ""                       # the shortcut that is ours already: whoever looks which ones are taken finds it too
        self._held: set[str] = set()
        self._taken: set[str] = set()

    def send(self, event: str, /, **p: object) -> None:
        """Nothing to do when the window is closed: the page is told everything when it opens again."""
        if self.page:
            self.page.send(event, **p)

    def open(self, title: str) -> None:
        self.host.title(title)
        if self._leaving:
            self._leaving.cancel()
            self._leaving = None
        if self.page is None:
            self.page = Page(self._kit, self._system.View, "settings", self._receive, self._fill, ink=True)
            self.host.fill(self.page.view)
            self._fill()
        self.host.show()

    def close(self) -> None:
        self._stop()
        self._tell_core()
        self.send("closing")
        self.host.hide()
        if self.page and not self._leaving:
            self._leaving = self._kit.after(LAST_WORDS, self._forget)

    def _forget(self) -> None:
        self._leaving = None
        if self.page:
            self.host.fill(None)
            self.page.view.close()
            self.page = None

    # ---- recording a shortcut: the next combination of keys that the person presses, in the notation of the settings

    def record(self, on: bool) -> None:
        if not on:
            self._stop()
        elif self._start():
            self._kit.every(LOOK, self._still_here)
        else:
            self._recorded([], "", "hotkey_busy")
        self._tell_core()

    def _start(self) -> bool:
        """False when another program holds the keyboard at this moment."""
        self._held, self._taken = set(), self._keys.taken() - {self.own}
        self.recording = self._keys.start()
        return self.recording

    def _stop(self) -> None:
        if self.recording:
            self.recording = False
            self._keys.stop()

    def _still_here(self) -> bool:
        """While we hold the keyboard nobody tells us that the person has gone to another window, and what they write there
        would vanish."""
        if self.recording and not self.host.active():
            self._stop()
            self._recorded([], "", "")
            self._tell_core()
        return self.recording

    def _tell_core(self) -> None:
        """The driver hears the keys too: while we record they are no wish to open the bar."""
        self._receive("recording", {"on": self.recording})

    def _recorded(self, held: list[str], done: str, problem: str) -> None:
        """What is pressed so far; `done` is the finished shortcut, `problem` why there is none. Everything empty means that the
        recording ended without a result."""
        self.send("recorded", held=held, done=done, problem=problem, on=self.recording)

    def _heard(self, name: str, down: bool) -> None:
        if not self.recording:
            return
        if not down:
            self._held.discard(name)
            return
        self._pressed(name)
        if not self.recording:
            self._kit.after(ON_THEIR_WAY, self._tell_core)

    def _pressed(self, key: str) -> None:
        if key in ORDER:
            self._held.add(key)
            self._recorded(self._sorted(), "", "")
            return
        if key == "escape" and not self._held:
            self._stop()
            self._recorded([], "", "")
            return
        combination = written(self._held, key)
        if why := problem_with(self._held, key, self._keys.COMMAND, self._keys.HOLD) or ("hotkey_in_use" if combination in self._taken else ""):
            self._recorded(self._sorted() + ([key] if key else []), "", why)
            return
        self._stop()
        self._recorded([], combination, "")

    def _sorted(self) -> list[str]:
        return [m for m in ORDER if m in self._held]
