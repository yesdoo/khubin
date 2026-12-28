"""The keyboard while the person chooses a new shortcut, and which ones GNOME uses itself.

GNOME and other programs hold many combinations through the X server, so a window never hears of them. While we record,
the whole keyboard is ours: every key arrives here and starts nothing in GNOME.
"""
from __future__ import annotations

from typing import Callable, Iterator

from gi.repository import Gdk, Gio, Gtk

from ..panel import written
from .kit import Kit
from .panel import PanelHost

HELD = {"Control_L": "ctrl", "Control_R": "ctrl", "Alt_L": "alt", "Alt_R": "alt", "Meta_L": "alt", "Meta_R": "alt",
        "Shift_L": "shift", "Shift_R": "shift", "Super_L": "super", "Super_R": "super", "Hyper_L": "super", "Hyper_R": "super"}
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


class Keys:
    COMMAND, FREE, HOLD = "ctrl", "super", ("super", "ctrl", "alt", "shift")
    NAMES: dict[str, str] = {}              # the pages say what stands on the keys of a PC with Linux

    def __init__(self, kit: Kit, panel: PanelHost, heard: Callable[[str, bool], None]):
        self._panel, self._heard = panel, heard
        self._on = False
        panel.window.connect("key-press-event", self._on_key, True)
        panel.window.connect("key-release-event", self._on_key, False)

    def start(self) -> bool:
        window = self._panel.window.get_window()
        seat = window.get_display().get_default_seat()
        self._on = seat.grab(window, Gdk.SeatCapabilities.KEYBOARD, True, None, None, None) == Gdk.GrabStatus.SUCCESS
        return self._on

    def stop(self) -> None:
        if self._on:
            self._on = False
            self._panel.window.get_display().get_default_seat().ungrab()

    def taken(self) -> set[str]:
        return taken_by_gnome()

    def _on_key(self, _w: Gtk.Window, event: Gdk.EventKey, down: bool) -> bool:
        if not self._on:
            return False
        name = Gdk.keyval_name(event.keyval) or ""
        self._heard(HELD.get(name) or ("escape" if name == "Escape" else key_name(self._names(event.hardware_keycode))), down)
        return True

    def _names(self, code: int) -> list[str]:
        """What this key is called without Shift, in every layout, the first layout first."""
        ok, keys, values = Gdk.Keymap.get_for_display(self._panel.window.get_display()).get_entries_for_keycode(code)
        plain = [(k.group, Gdk.keyval_name(v) or "") for k, v in zip(keys, values) if k.level == 0] if ok else []
        return [name for _group, name in sorted(plain)]
