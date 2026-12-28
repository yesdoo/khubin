"""What a system has to bring along so that our bar, our drawings and our settings window can be shown on it, and which one
this computer has.

The rest of the ui (app, bar, glass, panel, page and web/) knows no system. See docs/PLATFORMS.md; tests/ui/pretend.py is a
system in memory, and the tests beside it show how all of this is used.

All places are css px, counted from the top left corner of the screen in use. Everything here is called on the main thread,
except `Kit.soon` and `Kit.quit`, which any thread may call. Whatever of ours a system calls may fail: that goes to the log, and
nothing else stops.
"""
from __future__ import annotations

import importlib
import sys
from typing import Any, Callable, NamedTuple, Protocol

INK = "#12151C"                             # the colour of our pages, for a window that is there before its page


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int


class Pointer(NamedTuple):
    x: float
    y: float
    pressed: bool                           # the left button is down


class Area(NamedTuple):
    whole: Rect                             # the screen in use: x and y are 0. Whole numbers, also at 125 %
    free: Rect                              # without the panel, menu bar, dock or taskbar of the system


class Timer(Protocol):
    def cancel(self) -> None: ...           # may be called again, or after it has ended


class Kit(Protocol):
    """The main loop, and what is asked of the system around our windows. `soon`, `after` and `every` go on while a menu is open or
    the person moves a window, although some systems have a loop of their own for that. What glides asks for 16 ms: a coarser clock
    rings rather a little early than only every second time."""
    others: list[int]                       # further windows that this system needs for all this, so that the driver knows that they are ours

    def __init__(self) -> None: ...         # raises RuntimeError when there is no desktop, or nothing that could show our pages
    def run(self, begin: Callable[[], None]) -> int: ...            # calls `begin` once on the main thread (what fails in it ends us), returns after `quit`
    def quit(self) -> None: ...             # after what `soon` was given before
    def soon(self, f: Callable[[], None]) -> None: ...              # in the order in which they came
    def after(self, ms: int, f: Callable[[], None]) -> Timer: ...
    def every(self, ms: int, f: Callable[[], bool]) -> Timer: ...   # as long as it returns true, for the first time after `ms`

    # {id, x, y, w, h, scale} in desktop places: from now on all places are meant on this monitor, and on the main one once it has been unplugged.
    # Look for it by its place: `id` is 0 when it is the only one. The caller moves the windows there
    def use(self, monitor: dict[str, Any]) -> None: ...
    # Resolution, scale, monitors or the free area have changed. Once is enough, too often does no harm: we look again a little later by ourselves
    def on_change(self, f: Callable[[], None]) -> None: ...
    def area(self) -> Area: ...             # always an answer: the last one while there is no monitor for a moment
    def scale(self) -> float: ...           # px per css px
    def pointer(self) -> Pointer: ...       # outside of the screen in use as well
    def animates(self) -> bool: ...         # false when the person has switched movement off in the system

    def copy(self, text: str) -> None: ...
    # tell([{name, id}]) at once, or later when finding them takes a while. id: what the driver calls the windows of this program
    def programs(self, tell: Callable[[list[dict[str, str]]], None]) -> None: ...
    def leave_overview(self) -> None: ...                           # nothing where there is none
    # In the menu bar or notification area, with a menu of these {name: words}, for instance {"quit": "Quit Khubin"}: then act("quit").
    # Asked for again when the language changes. Nothing where there is no such place. What the system itself wants of us comes the same way:
    # act("open") when they start Khubin once more, act("quit") when we are to leave
    def icon(self, words: dict[str, str], act: Callable[[str], None]) -> None: ...
    # The shortcut that opens the bar, where it belongs to the ui: on a Mac only a program with windows hears of one. "", or why it is not ours: "taken" by
    # another program, "bad"; then the one before stays. Where the driver hears it (Watch.set_hotkey) this is always "", and nothing is ever pressed
    def hotkey(self, text: str, pressed: Callable[[], None]) -> str: ...


class View(Protocol):
    """Shows one of our pages. page.py decides what may be loaded and what the messages are; what else a View has to see to
    stands in docs/PLATFORMS.md."""

    # heard: a message of the page, as text. died: its process is gone (why); load() may be called again
    # exact: places in the page are places on the screen, so nothing may enlarge it. ink: painted dark before the page is there, else see-through
    def __init__(self, name: str, heard: Callable[[str], None], died: Callable[[str], None], *, exact: bool = False, ink: bool = False) -> None: ...
    def load(self) -> None: ...             # also before it is in a window
    def tell(self, message: str) -> None: ...                       # hand this text to T.receive(...) in the page, as data and never as script
    def close(self) -> None: ...            # throw it away: nothing is heard of it any more


class BarHost(Protocol):
    """A see-through window of a fixed size that floats above everything, on every workspace, and is in no list of windows. Nobody but us
    closes or hides it. It takes the mouse only where it is told to. A click there counts at once, although another program has the keyboard and keeps it."""
    id: int                                 # for the driver; there from the start and always the same
    focused: bool                           # it has the keyboard

    # on_focus(on, back): it has the keyboard now; or no longer, or was not given it. back: only for a moment, it comes back by itself
    def __init__(self, kit: Kit, view: View, size: tuple[int, int], on_focus: Callable[[bool, bool], None]) -> None: ...
    def show(self) -> None: ...             # never takes the keyboard
    def hide(self) -> None: ...
    def visible(self) -> bool: ...
    def move(self, x: int, y: int) -> None: ...                     # also after every change of the monitor or its scale, when `size` is another one in px
    def take_input(self, rects: list[dict]) -> None: ...            # {x, y, w, h, r} in the window; r: how round the corners are, see rounded() in bar.py
    # The AI is about to click on what lies below: we stay in sight, but nothing of us takes the mouse, whatever take_input says. It is so when this returns
    def let_through(self, on: bool) -> None: ...
    # The bar asks something that the person may answer with the mouse. Where the menu of a program takes every click for itself as long as it is open,
    # one on us counts all the same
    def asks(self, on: bool) -> None: ...
    # The person wants to write, perhaps before `show`. age: they wished for it so many seconds ago, with a click or a key; whoever has used these
    # again since goes on where they are. When it comes to nothing: on_focus(False, False) within two seconds, or the page waits for letters for ever
    def take_focus(self, age: float) -> None: ...
    def drop_focus(self) -> None: ...       # back to the window that had it; on_focus(False, False) when it has really gone


class GlassHost(Protocol):
    """A see-through sheet over the whole screen in use, above everything: the system's own bars, and ours. The mouse goes through it,
    except at `rects`."""
    id: int

    def __init__(self, kit: Kit, view: View) -> None: ...
    def show(self) -> None: ...             # and above whatever came since
    def hide(self) -> None: ...
    def visible(self) -> bool: ...
    def fit(self) -> tuple[int, int]: ...   # to the screen in use. Returns its size
    def take_input(self, rects: list[dict]) -> None: ...            # it is so when this returns
    def below_a_menu(self) -> bool: ...     # a menu that came later lies above us, and only hide and show bring us up again. False where `show` alone does


class PanelHost(Protocol):
    """An ordinary window for the settings, in the middle of the screen in use."""
    id: int                                 # there from the start and always the same, although the window is seldom shown

    # closed: the person wants to close it; hide() follows
    def __init__(self, kit: Kit, size: tuple[int, int], smallest: tuple[int, int], closed: Callable[[], None]) -> None: ...
    def fill(self, view: View | None) -> None: ...
    def title(self, text: str) -> None: ...
    def show(self) -> None: ...             # in front, with the keyboard, also when it was minimised or behind another one
    def hide(self) -> None: ...             # the program that was in front before is it again, or the next keys go nowhere
    def visible(self) -> bool: ...
    def active(self) -> bool: ...           # it has the keyboard: this window, and not the bar


class Keys(Protocol):
    """Hears the whole keyboard while a shortcut is being chosen, also what the system would keep for itself."""
    COMMAND: str                            # "ctrl" or "super": together with a letter it copies, pastes and saves (Super is Cmd on a Mac)
    FREE: str                               # "super", "ctrl" or "alt": the one to add when programs use a combination already
    # One of these has to be held, or the key would write something, or the system would not tell us of it: "super", "ctrl", "alt"; and "shift"
    # where that is enough for F1 to F24
    HOLD: tuple[str, ...]
    NAMES: dict[str, str]                   # what stands on the keys here, where it is not what web/common.js says: {"super": "Cmd"}

    # heard(name, down): "ctrl", "super", "alt", "shift", "j", "f5", "space", "escape"; "" for a key that the settings have no name for. It returns at once,
    # so a hook of the system may call it
    def __init__(self, kit: Kit, panel: PanelHost, heard: Callable[[str, bool], None]) -> None: ...
    def start(self) -> bool: ...            # false when another program holds the keyboard. From here on no key starts anything
    def stop(self) -> None: ...             # may be called from `heard`, and when it is not listening
    def taken(self) -> set[str]: ...        # what the system uses itself, written like in the settings: "super+l"


class System(Protocol):
    Kit: type[Kit]
    View: type[View]
    BarHost: type[BarHost]
    GlassHost: type[GlassHost]
    PanelHost: type[PanelHost]
    Keys: type[Keys]


FOLDERS = {"linux": "linux", "darwin": "mac", "win32": "win"}


def load(platform: str = sys.platform) -> System:
    """The folder of this computer. Only __main__.py asks for it, so that everything else can be used and tested without a screen."""
    if platform not in FOLDERS:
        raise RuntimeError(f"there is no ui for {platform}")
    return importlib.import_module(f"khubin.ui.{FOLDERS[platform]}").system


def log(text: str) -> None:
    """The core writes into the log what its helpers print here."""
    print(f"ui: {text}", file=sys.stderr, flush=True)
