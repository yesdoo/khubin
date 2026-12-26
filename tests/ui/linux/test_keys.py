"""Shortcuts as GNOME writes them, and what the keys are called."""
import pytest

from khubin.ui.linux import keys, kit

PRIMARY = pytest.param("<Primary><Shift>Escape", "ctrl+shift+escape", marks=pytest.mark.skipif(kit.Gdk.Display.get_default() is None, reason="only a display knows what <Primary> is"))


@pytest.mark.parametrize("names,key", [(["j"], "j"), (["Thai_maiek", "j"], "j"), (["J"], "j"), (["Return"], "enter"), (["grave"], "`"), (["F12"], "f12"),
                                       (["7"], "7"), (["Delete"], ""), (["Left"], ""), ([], "")])
def test_keys_have_the_names_the_settings_know(names, key):
    assert keys.key_name(names) == key


@pytest.mark.parametrize("gnome,ours", [("<Super>space", "super+space"), PRIMARY, ("<Alt>F2", "alt+f2"), ("<Super>l", "super+l"),
                                        ("<Control><Alt>t", "ctrl+alt+t"), ("XF86Keyboard", ""), ("Print", ""), ("<Super>Left", ""), ("", ""), ("FOCUS_APPLICATION_WINDOWS", "")])
def test_gnomes_own_shortcuts_are_understood(gnome, ours):
    assert keys.from_gnome(gnome) == ours
