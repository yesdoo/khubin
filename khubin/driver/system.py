"""What a system has to bring along so that the driver can work on it, and which one this computer has.

The driver itself (service, same, settle, mouse, person, own, apps) knows no system. Whatever touches the screen lives in
linux/, mac/ and win/, always with the names below and the meaning written here. See docs/PLATFORMS.md.

    from .system import here            # loads the folder of this computer
    screen = here.Screen()

All places are px: real pixels of the screen in use, counted from its top left corner, unless a name says "desktop".
"""
from __future__ import annotations

import importlib
import sys
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Any, Callable, Container, NamedTuple, Protocol, Sequence

if TYPE_CHECKING:
    import numpy as np

    from .keys import Combo
    from .own import Own
    from .person import Person
    from .stop import Stop

Rect = tuple[int, int, int, int]            # x, y, width, height


def inside(r: Rect, x: float, y: float) -> bool:
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


class Pointer(NamedTuple):
    x: int
    y: int


class Window(NamedTuple):
    """A window of a program as a person sees it: without an invisible border or a shadow."""
    id: int                                 # X window, CGWindowID, HWND: whatever the system calls it, never 0
    title: str
    app: str                                # what the core, the AI and the list of forbidden programs call it: "Google Chrome"
    pid: int
    rect: Rect
    names: tuple[str, ...] = ()             # for the system itself: what else tells whose window it is, such as a bundle id


class Monitor(NamedTuple):
    """Where a monitor is, in desktop places: as the system counts over all of them."""
    id: int                                 # 0 when it is the only one
    x: float
    y: float
    w: float
    h: float
    scale: float                            # px per css px
    density: float = 1.0                    # px per unit of desktop places: 2 on a Retina Mac, which counts in points

    def px(self, x: float, y: float) -> tuple[int, int]:
        """A desktop place in px of this monitor. It may lie outside of it."""
        return round((x - self.x) * self.density), round((y - self.y) * self.density)

    def desktop(self, x: float, y: float) -> tuple[float, float]:
        return x / self.density + self.x, y / self.density + self.y


class NotHere(RuntimeError):
    """There is no desktop to work on. The text says why, for the log."""


class NotAllowed(RuntimeError):
    """The system has not been told that we may do this. what: "screen" (see it) or "control" (mouse and keyboard)."""

    def __init__(self, what: str):
        super().__init__(f"not allowed: {what}")
        self.what = what


class Screen(Protocol):
    """One thread's view of the screen in use: its pictures and its windows. Never shared between threads, but the one that uses it need
    not be the one that has made it. Many are made for a single question, so whatever takes time, such as getting ready for pictures,
    waits until somebody wants one."""

    sees_us: bool                           # our own windows are in the pictures and have to be taken out. If not: see own.Unseen
    first_click_is_lost: bool               # a click into a window behind only brings it forward, and its button takes no notice of it

    def __init__(self, with_us: bool = False) -> None: ...          # with_us: a picture as the person sees it, for the phone
    def close(self) -> None: ...

    # ---- the screen in use
    def monitors(self) -> list[Monitor]: ...                        # as they are now, the main one first
    def use(self, monitor: Monitor) -> None: ...                    # one of those: from now on for every Screen, Hand and Watch of this process
    def where(self) -> Monitor: ...         # the one that was given to `use` last, by whatever Screen. Costs nothing
    def size(self) -> tuple[int, int]: ...  # right now: it may have got another resolution
    def pointer(self) -> Pointer: ...       # may lie outside, on another monitor

    # ---- pictures
    def grab(self) -> np.ndarray:
        """The whole screen as (height, width) uint32 0x??RRGGBB, without the arrow of the mouse. May be read until the next call.
        Raises NotAllowed; OSError when there is no picture at this moment (the monitor sleeps)."""

    def part(self, rect: Rect) -> np.ndarray:
        """A place on the screen as it is right now, as a copy: a click is decided by it, so whatever is still under way has to be
        waited for. It lies on the screen as a whole."""

    def catch_up(self) -> bool:
        """For pictures that the system sends some time after a program has drawn: wait until all that has been drawn by now is in the next
        `grab`. True when it had to be waited for. False, at once, when `grab` shows what is there at that very moment. Asked before anybody
        believes that the screen is at rest."""

    def with_drawings(self, own: Own) -> np.ndarray | None:
        """For the AI, when the pictures are without everything of ours: the one of this moment with its drawings, circles and notes, but
        without the bar. None when nothing worth it is drawn; its arrowhead is not. Not asked where `sees_us`."""

    def without(self, own: Own, picture: np.ndarray, scale: float) -> list[Rect]:
        """Take our bar out of this picture and put in what lies below it. Returns the places."""

    def without_drawings(self, own: Own, picture: np.ndarray, part: np.ndarray, rect: Rect) -> None:
        """Take the AI's drawings out of `part`, which is the place `rect` of the picture."""

    def hidden(self, own: Own, rect: Rect) -> np.ndarray:
        """Which pixels of a place, in half size, lie below something of ours, so that nobody can say what is there."""

    def programs(self, own: Own, rect: Rect) -> np.ndarray | None:
        """A place as the programs have drawn it, whatever of ours lies above it. None when nobody can tell."""

    def shows(self, id: int, picture: np.ndarray, scale: float) -> bool:
        """Can a program's new window be seen in this picture as it has drawn itself? Not while it is empty or flying in.
        True when nobody can tell."""

    # ---- the windows of programs
    def clients(self) -> list[int]: ...     # topmost first, ours included. Called 50 times a second
    def windows(self) -> list[Window]: ...  # the same with everything about them
    def describe(self, id: int) -> Window | None: ...               # also a menu that `top_at` has found. None when there is no such window, or no longer
    def title_of(self, id: int) -> str: ...
    def is_shown(self, id: int) -> bool: ...                        # not minimised and not on another desktop; on which monitor does not matter
    def active(self) -> int: ...            # which window has the keyboard, ours included; 0: the desktop itself, a menu of the system
    def activate(self, id: int, wait: float = 1.0) -> bool: ...     # bring it forward with the keyboard; true once that is so.
    # Also when it is in front, but one of ours has the keyboard: where only our own ui can give that back, `aside` asks for it
    def top_at(self, x: int, y: int, skip: Container[int] = ()) -> int: ...     # what a click there reaches, menus too; 0: the desktop.
    # As if the windows in `skip` were not there. Ours count only where they take the mouse
    def client_at(self, x: int, y: int) -> int: ...                 # the program's window that a click there reaches, 0 for a menu or the desktop
    def frame(self, id: int) -> int: ...    # what `top_at` calls this window: itself, unless the system has put a frame around it
    def is_desktop(self, id: int) -> bool: ...                      # only the icons on the desktop
    def is_splash(self, id: int) -> bool: ...                       # a picture that goes away by itself while a program starts
    def on_dock(self, x: int, y: int) -> bool: ...                  # the bar with the programs: a click there may start one
    def closed_by(self, x: int, y: int, scale: float) -> int: ...   # the window whose close button this most likely is, 0 for none
    def reachable(self, id: int) -> bool: ...                       # false: its program runs with more rights than we have, and hears nothing of us

    # ---- our own windows
    def gets_keys(self, ids: Container[int]) -> bool: ...           # does one of these get a key pressed right now, even if `active` does not say so yet?
    def shape(self, id: int) -> list[Rect]: ...                     # the places where a window of ours takes the mouse; none while it is hidden
    def let_through(self, ids: Sequence[int]) -> AbstractContextManager[None]: ...      # clicks fall through these for the length of the block;
    # `top_at` knows it. A button is let go after it: that has to go to the window that was pressed, as it does by itself on most systems


class Hand(Protocol):
    """Moves and presses. Everything it sends is known to the Watch as ours. Used by one thread only. What it does has been delivered
    when it returns."""

    def __init__(self, screen: Screen) -> None: ...
    def to(self, x: int, y: int) -> None: ...                       # in one step. With a button down it drags
    def button(self, name: str, pressed: bool, at: tuple[int, int] | None = None, count: int = 1) -> None: ...
    # name: left, right, middle. at: go there first, in the same breath, for a hand may be pushing the mouse at this very moment;
    # None: where the mouse is. count: 2 for the second click of a double click
    def wheel(self, direction: str, notches: int) -> None: ...      # up, down, left, right: as the person would call it
    def alone(self) -> AbstractContextManager[None]: ...            # nobody else's input gets in between, as far as the system can do that


class Keyboard(Protocol):
    """Types text and presses combinations. Used by one thread only. Asks `stop.check(generation)` right before anything goes out. What it
    cannot do it refuses with a code of the Driver API: `blind` while the system hides the person's keys from us, so that they could
    not stop the writing."""

    def __init__(self, screen: Screen, stop: Stop, modifier_at: Callable[[], float]) -> None: ...
    # modifier_at: when the person last pressed Ctrl or the like, see person.wait_for_modifiers
    def type(self, text: str, speed: str, generation: int, window: int, same_place: Callable[[], None], check: Callable[[], None] | None = None) -> None: ...
    # At the pace of keys.PACES and no faster than the window can follow. same_place is asked before every piece, check as late as
    # possible: both raise when the keyboard has gone elsewhere
    def press(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> None: ...
    def hold(self, combo: Combo, generation: int, check: Callable[[], None] | None = None) -> AbstractContextManager[None]: ...
    def modifiers(self, names: Sequence[str], generation: int) -> AbstractContextManager[None]: ...     # held around a click
    def free(self, generation: int) -> None: ...                    # nobody holds Ctrl or the like any more, or we let go of it for them
    def release(self) -> None: ...                                  # let go of everything we hold
    def tidy(self) -> float | None: ...                             # give back what was borrowed; seconds until there is more to do
    def layout_changed(self) -> None: ...                           # from another thread
    def close(self) -> None: ...


class Watch(Protocol):
    """A thread that hears all input, leaves out what Hand and Keyboard have sent, and tells `person` about the rest, see person.py.
    `person.screen` is a view for this very thread. With a WATCHER it runs in a process of its own: then Hand and Keyboard are in the
    process `person.driver`, and nothing but what is given here says what they send."""

    def __init__(self, person: Person, own: Own, layout_changed: Callable[[], None]) -> None: ...
    def start(self) -> None: ...
    def end(self) -> None: ...
    def set_hotkey(self, combo: Combo) -> str: ...                  # "" or what is wrong: "bad", "taken". The shortcut never reaches a program
    def sees(self) -> bool: ...             # would the person be noticed right now? If not, nothing is pressed. Quick: asked before every step
    def rest(self, on: bool) -> None: ...   # nobody uses us (or somebody does again), so there is nothing to hear but the shortcut. For a
    # system that shows a mark for as long as somebody listens; then `sees` says no, and `person.gaps` counts one more when it is over


class Program(Protocol):
    """An installed program. A system may know more about it for itself."""
    id: str
    name: str                               # as the menu shows it
    names: tuple[str, ...]                  # the same and what else it is called, such as its name in the person's language
    kinds: tuple[str, ...]                  # what sort of program it says it is: "Web Browser"
    keywords: tuple[str, ...]
    categories: frozenset[str]              # in the words of the freedesktop menu: "WebBrowser", "TerminalEmulator"; see KINDS in apps_names.py
    technical: tuple[str, ...]              # what means only this one: the name of its file, of its windows
    exec: str                               # what is started. The list of forbidden programs is compared with it too
    hidden: bool                            # not in the menu, but good for opening files and addresses
    terminal: bool                          # it has no window of its own and runs inside a terminal


class System(Protocol):
    """The folder of one system. Its methods are called from any thread, and from several at once. The main thread belongs to the
    system, see `run`. What is said about programs is also asked in the process of the ears, without `prepare` and `run`."""
    Screen: type[Screen]
    Hand: type[Hand]
    Keyboard: type[Keyboard]
    Watch: type[Watch]
    READER: str                             # the module that reads the names of buttons, a process of its own: see a11y.py
    WATCHER: str                            # "", or the module that watches the person in a process of its own: see lookout.py. Needed where threads
    # that compute hold up another one for more than some milliseconds
    NAMES_MS: int                           # how long the reader may take for one look; what it does not have by then the AI does not get
    COMMAND: str                            # "ctrl" or "super": the key that copies, pastes and closes a tab here (Super is Cmd on a Mac)
    CLOSES_WINDOW: frozenset[tuple[tuple[str, ...], str]]           # keys after which a window goes or another comes: alt+F4
    MAY_CLOSE_WINDOW: frozenset[tuple[tuple[str, ...], str]]        # and those after which that happens now and then: ctrl+S

    def prepare(self, aside: Callable[[bool], None]) -> None:
        """Before anything else, in the main thread. Raises NotHere. aside(True) has our own ui let clicks through and give the keyboard
        back, and aside(False) ends that; both return when it is so. For the `let_through` and `activate` of a system that lets nobody
        else do this. It raises Refused when the ui does not move."""

    def run(self, work: Callable[[], None]) -> None:
        """The main thread, for as long as the driver lives. `work` does everything else, on whatever thread, and this returns when it
        does. A system with an event loop that has to turn in the main thread gives `work` to another one."""

    def ours_has_keyboard(self, window: int) -> int | None:
        """Our own ui says that this window of ours has the keyboard, or with 0 that none has any more. For a system where that cannot be
        seen from outside: there `active` and `gets_keys` go by it, and it answers which window of a program is in front behind ours, 0 for none."""

    def about(self) -> dict[str, Any]: ...  # for hello: wm, layouts, and what else the log should know
    # {"screen", "control"}, without asking the person. Asked before every step, and every 2 s while the pages of the first start are open.
    # And "why", when a plain no does not tell the whole story, for those pages: {"screen": "asking"} macOS waits for the answer to its second
    # question; {"control": "some"} from 27.3 on they took "Choose Apps": macOS says that we are trusted, and lets no click through
    def allowed(self) -> dict[str, Any]: ...
    def allow(self, what: str) -> None: ... # let the system ask, or open the page where it is switched on
    def keeps(self, combo: Combo) -> bool: ...                      # the system takes this combination, so that no window ever gets it

    # ---- locking, sleeping, the overview of all windows
    def locked(self) -> str: ...            # "", "lock" or "uac"
    def stay_awake(self, on: bool) -> None: ...
    def overview_is_open(self) -> bool: ... # it takes every key, although a window still seems to have the keyboard
    def leave_overview(self) -> None: ...

    # ---- programs
    def programs(self) -> dict[str, Program]: ...                   # by id; the same object as long as nothing was installed or removed
    def default_for(self, what: str) -> str: ...                    # the id of the person's own choice, "" for none. what: "https", "mailto",
    # a sort of file such as "text/plain", or the path of one
    def owners(self, window: Window, programs: dict[str, Program]) -> set[str]: ...     # the ids of those that this window can belong to
    def start(self, program: Program, addresses: Sequence[str] = (), new: bool = False, failed: Callable[[], None] = lambda: None) -> None: ...
    # Returns at once. new: one more window. Raises OSError; failed() when it turns out only later that nothing will come of it
    def runs_code(self, path: str) -> bool: ...                     # opening this file would run something
    def hides(self, path: str) -> bool: ... # this file, or a folder it is in, is not shown to the person although its name does not begin with a dot
    def is_files(self, window: Window) -> bool: ...                 # the file manager or the desktop: a double click in there may start a program
    def is_terminal(self, window: Window) -> bool: ...
    def in_front_of_terminal(self, window: Window) -> str | None: ...           # what has the keyboard there: "nano"; "": the shell, waiting;
    # None: nobody can tell
    def cpu_seconds(self, pid: int) -> float: ...                   # what this process has used so far; 0 when it is gone


FOLDERS = {"linux": "linux", "darwin": "mac", "win32": "win"}


def load(platform: str = sys.platform) -> System:
    if platform not in FOLDERS:
        raise NotHere(f"there is no driver for {platform}")
    return importlib.import_module(f"khubin.driver.{FOLDERS[platform]}").system


here: System


def __getattr__(name: str) -> System:
    """`here` is loaded when somebody asks for it, so that everything shared can be read on a computer without any desktop."""
    if name != "here":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()["here"] = found = load()
    return found
