"""The settings write a shortcut with the names that the ui gives to keys, and the driver reads them with its own tables: both have to mean the same key."""
import importlib
import sys
import types
from pathlib import Path

import khubin.ui
from khubin.driver import keys
from khubin.ui.panel import written

from .mac import standin


def test_a_mac(monkeypatch):
    if sys.platform != "darwin":
        package = types.ModuleType("khubin.ui.mac")
        package.__path__ = [str(Path(khubin.ui.__file__).parent / "mac")]
        monkeypatch.setitem(sys.modules, "khubin.ui.mac", package)
    ui = importlib.import_module("khubin.ui.mac.shortcut")
    with standin.macos() as m:
        layout = m.keymap.Layout(lambda: {"plain": {code: name for code, name in ui.PLACES.items()}})
        for code, name in ui.names({}).items():
            if code != 0x4C:                                    # Enter on the number pad has the name of the other one
                text = written({"ctrl", "super"}, name)
                combo, = keys.parse(text, "super")
                assert m.hotkey.keys_of(combo, layout)[:2] == ui.numbers(text, ui.names({})) == (code, 0x1100), name


def test_windows(monkeypatch):
    from khubin.driver.win import strokes
    from khubin.ui.win.keys import HELD, key_name
    monkeypatch.setattr(strokes, "layouts", lambda: [])          # an American keyboard
    for code in range(0x08, 0xE0):
        if code not in HELD and (name := key_name(code)):
            combo, = keys.parse(written({"ctrl", "alt"}, name), "ctrl")
            assert strokes.stroke(combo.key, 0).vk == code, name
