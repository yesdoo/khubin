"""What a system has to bring along so that the driver can work on it, and which one this computer has.

The driver itself (service, same, settle, mouse, person, own, apps) knows no system. Whatever touches the screen lives in
linux/, mac/ and win/, always with the names below and the meaning written here. See docs/PLATFORMS.md.

    from .system import here
    screen = here.Screen()

All places are px: real pixels of the screen in use, counted from its top left corner, unless a name says "desktop".
"""
from __future__ import annotations

import importlib
import sys
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, Callable, Iterable, NamedTuple, Protocol, Sequence

if TYPE_CHECKING:
    import numpy as np

    from .keys import Combo
    from .own import Own
    from .person import Person
    from .stop import Stop

Rect = tuple[int, int, int, int]            # x, y, width, height


class Pointer(NamedTuple):
    x: int
    y: int
    pressed: bool                           # the left button is down


class Window(NamedTuple):
    """A window of a program as a person sees it: without an invisible border or a shadow."""
    id: int                                 # X window, CGWindowID, HWND: whatever the system calls it, never 0
    title: str
    app: str                                # what the core, the AI and the list of forbidden programs call it: "Google Chrome"
    pid: int
    rect: Rect
    names: tuple[str, ...] = ()             # other words that tell whose window it is: class, bundle id, path of the program


class Monitor(NamedTuple):
    """Where a monitor is, in desktop places."""
    id: int
    x: float
    y: float
    w: float
    h: float
    scale: float                            # px per css px


class NotHere(RuntimeError):
    """There is no desktop to work on. The text says why, for the log."""


class NotAllowed(RuntimeError):
    """The system has not been told that we may do this. what: "screen" (see it) or "control" (mouse and keyboard)."""

    def __init__(self, what: str):
        super().__init__(f"not allowed: {what}")
        self.what = what


class Screen(Protocol):
    """One thread's view of the screen in use: its pictures and its windows. Never shared between threads; all of them follow
    the same choice of a monitor."""

    sees_us: bool                           # our own windows are in the pictures and have to be taken out of them

    def __init__(self, with_us: bool = False) -> None: ...          # with_us: a picture as the person sees it, for the phone
    def close(self) -> None: ...

    # ---- the screen in use
    def choose(self) -> None: ...           # go to the monitor of the program in front, else that of the mouse
    def where(self) -> Monitor: ...
    def size(self) -> tuple[int, int]: ...
    def pointer(self) -> Pointer: ...       # may lie outside, on another monitor
    def px(self, x: float, y: float) -> tuple[int, int]: ...        # from a desktop place
    def desktop(self, x: int, y: int) -> tuple[float, float]: ...   # to a desktop place

    # ---- pictures
    def grab(self) -> np.ndarray:
        """The whole screen as (height, width) uint32 0x??RRGGBB. May be read until the next call. Raises NotAllowed; OSError when
        there is no picture at this moment (the monitor sleeps)."""

    def without(self, own: Own, screen: np.ndarray, scale: float) -> list[Rect]:
        """Take our bar out of this picture and put in what lies below it. Returns the places. sees_us false: nothing to do."""

    def without_drawings(self, own: Own, screen: np.ndarray, part: np.ndarray, rect: Rect) -> None:
        """Take the AI's drawings out of `part`, which is the place `rect` of the picture."""

    def hidden(self, own: Own, rect: Rect) -> np.ndarray:
        """Which pixels of a place, in half size, lie below something of ours, so that nobody can say what is there."""

    def programs(self, own: Own, rect: Rect) -> np.ndarray | None:
        """A place as the programs have drawn it, whatever of ours lies above it. None when nobody can tell."""

    def shows(self, window: int, screen: np.ndarray, scale: float) -> bool:
        """Can a program's new window be seen in this picture as it has drawn itself? Not while it is empty or flying in.
        True when nobody can tell."""

    # ---- the windows of programs
    def clients(self) -> list[int]: ...     # topmost first, ours included. Called 50 times a second
    def windows(self) -> list[Window]: ...  # the same with everything about them
    def describe(self, id: int) -> Window | None: ...               # None when there is no such window, or no longer
    def title_of(self, id: int) -> str: ...
    def is_shown(self, id: int) -> bool: ...                        # not minimised, not on another desktop, on the screen in use
    def active(self) -> int: ...            # which window has the keyboard; 0: the desktop itself, a menu of the system
    def activate(self, id: int, wait: float = 1.0) -> bool: ...     # bring it forward with the keyboard; true once that is so
    def top_at(self, x: int, y: int, skip: Iterable[int] = ()) -> int: ...      # what a click there reaches, menus too; 0: the desktop
    def client_at(self, x: int, y: int) -> int: ...                 # the program's window a click there reaches, 0 for a menu or the desktop
    def is_desktop(self, id: int) -> bool: ...                      # only the icons on the desktop
    def is_splash(self, id: int) -> bool: ...                       # a picture that goes away by itself while a program starts
    def on_dock(self, x: int, y: int) -> bool: ...                  # the bar with the programs: a click there may start one
    def closed_by(self, x: int, y: int, scale: float) -> int: ...   # the window whose close button this most likely is, 0 for none
    def reachable(self, x: int, y: int) -> bool: ...                # false: the program there runs with more rights than we have

    # ---- our own windows
    def keyboard_is_at(self) -> int: ...    # which window gets a key pressed right now, also when the system has not said so yet
    def shape(self, id: int) -> list[Rect]: ...                     # the parts of a window of ours that take the mouse
    def let_through(self, ids: Sequence[int]) -> AbstractContextManager[None]: ...      # clicks fall through these for the length of the block


class Hand(Protocol):
    """Moves and presses. Everything it sends is known to the Watch as ours. Used by one thread only."""

    def __init__(self, screen: Screen) -> None: ...
    def to(self, x: int, y: int) -> None: ...                       # in one step; delivered when it returns
    def button(self, name: str, pressed: bool, x: int, y: int, count: int = 1) -> None: ...     # left, right, middle; count: 2 for the second click of a double click
    def wheel(self, direction: str, notches: int) -> None: ...      # up, down, left, right: as the person would call it
    def alone(self) -> AbstractContextManager[None]: ...            # nobody else's input gets in between, as far as the system can do that


class Keyboard(Protocol):
    """Types text and presses combinations. Used by one thread only."""

    def __init__(self, screen: Screen, stop: Stop, modifier_at: Callable[[], float]) -> None: ...   # modifier_at: when the person last pressed Ctrl or the like
    def type(self, text: str, speed: str, generation: int, window: int, same_place: Callable[[], None], check: Callable[[], None] | None = None) -> None: ...
    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None: ...
    def hold(self, combo: Combo, generation: int, tap: bool = False, check: Callable[[], None] | None = None) -> AbstractContextManager[None]: ...
    def modifiers(self, names: Sequence[str], generation: int) -> AbstractContextManager[None]: ...     # held around a click
    def free(self, generation: int) -> None: ...                    # nobody holds Ctrl or the like any more, or we let go of it for them
    def release(self) -> None: ...                                  # let go of everything we hold
    def tidy(self) -> float | None: ...                             # give back what was borrowed; seconds until there is more to do
    def layout_changed(self) -> None: ...                           # from another thread
    def close(self) -> None: ...


class Watch(Protocol):
    """A thread that hears all input, leaves out what Hand and Keyboard have sent, and tells `person` about the rest."""

    def __init__(self, person: Person, own: Own, layout_changed: Callable[[], None]) -> None: ...
    def start(self) -> None: ...
    def end(self) -> None: ...
    def set_hotkey(self, combo: Combo) -> str: ...                  # "" or what is wrong: "bad", "taken". The shortcut never reaches a program


class Program(Protocol):
    """An installed program. `names`: what a person may call it, their language first."""
    id: str
    name: str
    names: tuple[str, ...]
    keywords: tuple[str, ...]
    generic: tuple[str, ...]
    categories: tuple[str, ...]


class System(Protocol):
    """The folder of one system."""
    Screen: type[Screen]
    Hand: type[Hand]
    Keyboard: type[Keyboard]
    Watch: type[Watch]
    READER: str                             # the module that reads the names of buttons, started by a11y.py as a process of its own
    CLOSES_WINDOW: frozenset[tuple[tuple[str, ...], str]]           # keys after which a window goes or another comes: alt+F4
    MAY_CLOSE_WINDOW: frozenset[tuple[tuple[str, ...], str]]        # and those after which that happens now and then: ctrl+S

    def prepare(self) -> None: ...          # before anything else, in the main thread. Raises NotHere
    def about(self) -> dict[str, Any]: ...  # for hello: wm, layouts, version of the system
    def allowed(self) -> dict[str, bool]: ...                       # {"screen", "control"}, without asking the person
    def allow(self, what: str) -> None: ... # let the system ask, or open the page where it is switched on
    def keeps(self, combo: Combo) -> bool: ...                      # the system takes this combination, so that no window ever gets it

    # locking, sleeping, the overview of all windows
    def locked(self) -> str: ...            # "", "lock" or "uac"
    def stay_awake(self, on: bool) -> None: ...
    def overview_is_open(self) -> bool: ... # it takes every key, although a window still seems to have the keyboard
    def leave_overview(self) -> None: ...

    # programs
    def programs(self) -> dict[str, Program]: ...                   # by id; the same object as long as nothing was installed or removed
    def is_browser(self, program: Program) -> bool: ...
    def default_for(self, what: str) -> str: ...                    # the id for "https", "mailto", or a file; "" when there is none
    def owners(self, window: Window) -> set[str]: ...               # the ids of the programs that this window can belong to
    def start(self, program: Program, addresses: tuple[str, ...] = (), new: bool = False) -> None: ...  # raises OSError
    def runs_code(self, path: str) -> bool: ...                     # opening this file would run something
    def in_front_of_terminal(self, window: Window) -> str | None: ...   # what has the keyboard there: "nano", "" for the waiting shell, None: unknown
    def is_terminal(self, window: Window) -> bool: ...
    def cpu_seconds(self, pid: int) -> float: ...                   # what this process has used so far; 0 when it is gone


FOLDERS = {"linux": "linux", "darwin": "mac", "win32": "win"}


def load(platform: str = sys.platform) -> System:
    if platform not in FOLDERS:
        raise NotHere(f"there is no driver for {platform}")
    return importlib.import_module(f"tandem.driver.{FOLDERS[platform]}").system


here: System = load()
