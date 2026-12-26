"""What a system has to bring along so that our bar, our drawings and our settings window can be shown on it, and which one
this computer has.

The rest of the ui (app, bar, glass, panel, page and web/) knows no system. See docs/PLATFORMS.md.

All places are css px, counted from the top left corner of the screen in use. Everything here is called on the main thread,
except `Kit.soon` and `Kit.quit`, which any thread may call.
"""
from __future__ import annotations

import importlib
import sys
from typing import Any, Callable, NamedTuple, Protocol


class Rect(NamedTuple):
    x: int
    y: int
    w: int
    h: int


class Pointer(NamedTuple):
    x: float
    y: float
    pressed: bool


class Area(NamedTuple):
    whole: Rect                             # the screen in use: x and y are 0
    free: Rect                              # without the panel, menu bar, dock or taskbar of the system


class Timer(Protocol):
    def cancel(self) -> None: ...           # may be called again, or after it has ended


class Kit(Protocol):
    """The main loop, and what is asked of the system around our windows."""

    def __init__(self) -> None: ...         # raises RuntimeError when there is no desktop
    def run(self, begin: Callable[[], None]) -> int: ...            # calls `begin` once on the main thread, and returns after `quit`
    def quit(self) -> None: ...
    def soon(self, f: Callable[[], None]) -> None: ...              # in the order in which they came
    def after(self, ms: int, f: Callable[[], None]) -> Timer: ...
    def every(self, ms: int, f: Callable[[], bool]) -> Timer: ...   # as long as it returns true

    def use(self, monitor: dict[str, Any]) -> None: ...             # {id, x, y, w, h, scale} in desktop places: our windows belong there from now on
    def on_change(self, f: Callable[[], None]) -> None: ...         # resolution, scale, monitors or the free area have changed
    def area(self) -> Area: ...
    def scale(self) -> float: ...                                   # px per css px
    def pointer(self) -> Pointer: ...
    def animates(self) -> bool: ...                                 # false when the person has switched movement off in the system

    def copy(self, text: str) -> None: ...
    def programs(self) -> list[dict[str, str]]: ...                 # [{name, id}]: id is what the driver calls the windows of this program
    def leave_overview(self) -> None: ...                           # nothing where there is none
    def icon(self, words: dict[str, str], act: Callable[[str], None]) -> None: ...  # in the menu bar or notification area; act("open" | "open_settings" | "quit"). Nothing where there is none


class View(Protocol):
    """Shows one of our pages. page.py decides what may be loaded and what the messages are."""

    def __init__(self, name: str, heard: Callable[[str], None], died: Callable[[str], None], *, exact: bool = False, ink: bool = False) -> None: ...
    # heard: a message of the page, as text. died: its process is gone (why); load() may be called again
    # exact: places in the page are places on the screen, so nothing may enlarge it. ink: painted dark before the page is there, else see-through
    def load(self) -> None: ...
    def tell(self, message: str) -> None: ...                       # hand this text to T.receive(...) in the page, as data and never as script
    def close(self) -> None: ...


class BarHost(Protocol):
    """A see-through window of a fixed size that floats above everything, is in no list of windows, and takes the mouse only where it is told to."""
    id: int                                 # for the driver
    focused: bool                           # it has the keyboard

    def __init__(self, kit: Kit, view: View, size: tuple[int, int], on_focus: Callable[[bool, bool], None]) -> None: ...    # on_focus(on, back): see bar.py
    def show(self) -> None: ...
    def hide(self) -> None: ...
    def visible(self) -> bool: ...
    def move(self, x: int, y: int) -> None: ...
    def take_input(self, rects: list[dict]) -> None: ...            # {x, y, w, h, r}: r is the radius of the corners
    def let_through(self, on: bool) -> None: ...                    # the AI is about to click on what lies below. Done when it returns
    def take_focus(self, age: float) -> None: ...                   # the person wants to write; age: they wished for it so many seconds ago
    def drop_focus(self) -> None: ...                               # back to the window that had it


class GlassHost(Protocol):
    """A see-through sheet over the whole screen in use, above the system's own bars. The mouse goes through it, except at `rects`."""
    id: int

    def __init__(self, kit: Kit, view: View) -> None: ...
    def show(self) -> None: ...             # and above whatever came since
    def hide(self) -> None: ...
    def visible(self) -> bool: ...
    def fit(self) -> tuple[int, int]: ...   # to the screen in use. Returns its size
    def take_input(self, rects: list[dict]) -> None: ...
    def below_a_menu(self) -> bool: ...     # a menu that came later lies above us: hide and show brings us up again


class PanelHost(Protocol):
    """An ordinary window for the settings."""
    id: int

    def __init__(self, kit: Kit, size: tuple[int, int], smallest: tuple[int, int], closed: Callable[[], None]) -> None: ...     # closed: the person wants to close it
    def fill(self, view: View | None) -> None: ...
    def title(self, text: str) -> None: ...
    def show(self) -> None: ...             # in front, with the keyboard
    def hide(self) -> None: ...
    def visible(self) -> bool: ...
    def active(self) -> bool: ...           # it has the keyboard


class Keys(Protocol):
    """Hears the whole keyboard while a shortcut is being chosen, also what the system would keep for itself."""

    def __init__(self, kit: Kit, panel: PanelHost, heard: Callable[[str, bool], None]) -> None: ...     # heard(name, down): "ctrl", "super", "j", "f5", "space"; "" for a key without a name
    def start(self) -> bool: ...            # false when another program holds the keyboard
    def stop(self) -> None: ...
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
    if platform not in FOLDERS:
        raise RuntimeError(f"there is no ui for {platform}")
    return importlib.import_module(f"tandem.ui.{FOLDERS[platform]}").system
