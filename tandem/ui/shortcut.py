"""Records a new shortcut: the next combination of keys that the person presses, in the notation of the settings.

GNOME and other programs hold many combinations through the X server, so a window never hears of them. While we record,
the whole keyboard is ours: every key arrives here and starts nothing in GNOME.
"""
from __future__ import annotations

from typing import Callable, Iterator

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, Gtk  # noqa: E402

HELD = {"Control_L": "ctrl", "Control_R": "ctrl", "Alt_L": "alt", "Alt_R": "alt", "Meta_L": "alt", "Meta_R": "alt",
        "Shift_L": "shift", "Shift_R": "shift", "Super_L": "super", "Super_R": "super", "Hyper_L": "super", "Hyper_R": "super"}
ORDER = ("super", "ctrl", "alt", "shift")
NAMED = {"space": "space", "Return": "enter", "KP_Enter": "enter", "Tab": "tab", "ISO_Left_Tab": "tab", "Escape": "escape",
         "Insert": "insert", "Pause": "pause", "Home": "home", "End": "end", "grave": "`", "minus": "-", "equal": "=",
         "bracketleft": "[", "bracketright": "]", "semicolon": ";", "apostrophe": "'", "comma": ",", "period": ".",
         "slash": "/", "backslash": "\\"}


# Where GNOME keeps the shortcuts that work everywhere. The X server does not tell that they are taken: GNOME holds them in
# a newer way than the driver does, and the two do not get in each other's way.
GNOME = ("org.gnome.desktop.wm.keybindings", "org.gnome.mutter.keybindings", "org.gnome.shell.keybindings",
         "org.gnome.shell.extensions.dash-to-dock", "org.gnome.settings-daemon.plugins.media-keys")
OWN = "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding"          # the ones a person has made themselves


def key_name(keyval_names: list[str]) -> str:
    """The key in our notation, from the names it has in all layouts: on a Thai keyboard the J is still a J."""
    for name in keyval_names:
        if name in NAMED:
            return NAMED[name]
        if len(name) == 1 and name.isascii() and name.isalnum():
            return name.lower()
        if name[:1] == "F" and name[1:].isdigit():
            return name.lower()
    return ""


def problem_with(held: set[str], key: str) -> str:
    """Why this combination would be a bad idea (a key of the texts), or "" when it is fine."""
    if not key:
        return "hotkey_bad_key"
    if not held or (held == {"shift"} and not _function_key(key)):
        return "hotkey_alone"                       # it would swallow normal typing
    if held in ({"ctrl"}, {"ctrl", "shift"}) and len(key) == 1 and key.isalpha():
        return "hotkey_common"                      # copy, paste, save, new window: programs need these
    if held == {"alt"} and key in ("tab", "f4", "escape", "space"):
        return "hotkey_common"
    return ""


def written(held: set[str], key: str) -> str:
    """The way the settings write it."""
    return "+".join([*(m for m in ORDER if m in held), key])


def from_gnome(accelerator: str) -> str:
    """"<Super>space" in our notation, "" for anything we could not record anyway."""
    keyval, mods = Gtk.accelerator_parse(accelerator)
    masks = {"super": Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.MOD4_MASK, "ctrl": Gdk.ModifierType.CONTROL_MASK,
             "alt": Gdk.ModifierType.MOD1_MASK, "shift": Gdk.ModifierType.SHIFT_MASK}
    held = {name for name, mask in masks.items() if mods & mask}
    key = key_name([Gdk.keyval_name(keyval) or ""]) if keyval else ""
    return written(held, key) if held and key else ""


def taken_by_gnome() -> set[str]:
    """Every combination that already does something in GNOME."""
    return {combination for text in _accelerators() if (combination := from_gnome(text))}


def _accelerators() -> Iterator[str]:
    source = Gio.SettingsSchemaSource.get_default()
    for name in GNOME:
        schema = source and source.lookup(name, True)
        if not schema:
            continue
        settings = Gio.Settings.new(name)
        for key in schema.list_keys():
            value = settings.get_value(key)
            if key == "custom-keybindings":
                yield from (Gio.Settings.new_with_path(OWN, path).get_string("binding") for path in value.unpack())
            elif value.get_type_string() == "as":
                yield from value.unpack()
            elif value.get_type_string() == "s":
                yield value.unpack()


def _function_key(key: str) -> bool:
    return len(key) > 1 and key[0] == "f" and key[1:].isdigit()


class Recorder:
    """tell(held, done, problem): what is pressed so far; `done` is the finished shortcut, `problem` why there is none.
    Everything empty means that the recording ended without a result."""

    def __init__(self, window: Gdk.Window, tell: Callable[[list[str], str, str], None]):
        self._window, self._tell = window, tell
        self._held: set[str] = set()
        self._taken: set[str] = set()
        self.on = False

    def start(self) -> bool:
        """False when another program holds the keyboard at this moment."""
        self._held, self._taken = set(), taken_by_gnome()
        seat = self._window.get_display().get_default_seat()
        self.on = seat.grab(self._window, Gdk.SeatCapabilities.KEYBOARD, True, None, None, None) == Gdk.GrabStatus.SUCCESS
        return self.on

    def stop(self) -> None:
        if self.on:
            self.on = False
            self._window.get_display().get_default_seat().ungrab()

    def pressed(self, event: Gdk.EventKey) -> None:
        name = Gdk.keyval_name(event.keyval) or ""
        if name in HELD:
            self._held.add(HELD[name])
            self._tell(self._sorted(), "", "")
            return
        if name == "Escape" and not self._held:
            self.stop()
            self._tell([], "", "")
            return
        key = key_name(self._names(event.hardware_keycode))
        combination = written(self._held, key)
        if why := problem_with(self._held, key) or ("hotkey_in_use" if combination in self._taken else ""):
            self._tell(self._sorted() + ([key] if key else []), "", why)
            return
        self.stop()
        self._tell([], combination, "")

    def released(self, event: Gdk.EventKey) -> None:
        self._held.discard(HELD.get(Gdk.keyval_name(event.keyval) or "", ""))

    def _sorted(self) -> list[str]:
        return [m for m in ORDER if m in self._held]

    def _names(self, code: int) -> list[str]:
        """What this key is called without Shift, in every layout, the first layout first."""
        ok, keys, values = Gdk.Keymap.get_for_display(self._window.get_display()).get_entries_for_keycode(code)
        plain = [(k.group, Gdk.keyval_name(v) or "") for k, v in zip(keys, values) if k.level == 0] if ok else []
        return [name for _group, name in sorted(plain)]
