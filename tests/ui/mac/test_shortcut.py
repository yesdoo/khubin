"""What the keys of a Mac are called, and which combinations can be a shortcut. All of it is plain Python, so it runs everywhere; that macOS takes
the numbers and tells of the key is seen by tests/real/mac_ui.py."""
import importlib
import plistlib
import sys
import types
from pathlib import Path

import pytest

import khubin.ui
from khubin.ui.panel import ORDER, problem_with


@pytest.fixture(scope="module")
def mac():
    """The modules of khubin/ui/mac that need nothing of macOS, without the __init__.py that loads all the others."""
    name, before = "khubin.ui.mac", dict(sys.modules)
    if sys.platform != "darwin":
        package = types.ModuleType(name)
        package.__path__ = [str(Path(khubin.ui.__file__).parent / "mac")]
        sys.modules[name] = package
    yield types.SimpleNamespace(shortcut=importlib.import_module(name + ".shortcut"), programs=importlib.import_module(name + ".programs"))
    for key in set(sys.modules) - set(before) if sys.platform != "darwin" else ():         # there they are the real ones, and macOS knows their classes for ever
        if key.startswith(name):
            del sys.modules[key]


FRENCH = {0x00: "q", 0x0C: "a", 0x0D: "z", 0x06: "w", 0x29: "m", 0x2E: ",", 0x2B: ";", 0x12: "&", 0x13: "é", 0x26: "j"}


def test_a_key_is_called_by_what_stands_on_it(mac):
    keys = mac.shortcut.names({})
    assert (keys[0x26], keys[0x00], keys[0x24], keys[0x7A], keys[0x35]) == ("j", "a", "enter", "f1", "escape")
    keys = mac.shortcut.names({**mac.shortcut.PLACES, **FRENCH})
    assert (keys[0x00], keys[0x0C], keys[0x26], keys[0x29], keys[0x2E]) == ("q", "a", "j", "m", ",")
    assert keys[0x12] == "1", "the digits need Shift there, but the key is the one with the 1"
    names = [n for code, n in keys.items() if code != 0x4C]
    assert len(names) == len(set(names)), "no two keys have the same name"


def test_what_can_be_registered(mac):
    keys, numbers = mac.shortcut.names({}), mac.shortcut.numbers
    assert numbers("ctrl+super+j", keys) == numbers("super+ctrl+j", keys) == (0x26, 0x1100)
    assert numbers("super+alt+shift+f5", keys) == (0x60, 0x0B00)
    assert numbers("alt+j", keys) is None and numbers("shift+f5", keys) is None, "Option writes characters"
    assert numbers("super+insert", keys) is None, "a Mac has no such key"


def test_the_shortcut_goes_with_its_letter_to_another_layout(mac, monkeypatch):
    """Somebody changes to a French keyboard: the A is another key there. The bar went on opening with the old one, which is a Q now."""
    ours, layout = {}, [{}]

    def register(code, mods, id_, *_):
        if (code, mods) in ours.values():
            return mac.shortcut.EXISTS
        ours[id_.id] = code, mods
        _[-1]._obj.value = id_.id
        return 0
    box = types.SimpleNamespace(RegisterEventHotKey=register, UnregisterEventHotKey=lambda ref: ours.pop(ref.value) and 0, GetEventDispatcherTarget=lambda: 1,
                                InstallEventHandler=lambda *_: 0)
    monkeypatch.setattr(mac.shortcut, "_toolbox", lambda: box)
    monkeypatch.setattr(mac.shortcut, "_symbolic", lambda: {(0x0D, 0x1100)})
    monkeypatch.setattr(mac.shortcut, "keys", lambda: mac.shortcut.names(layout[0]))
    h = mac.shortcut.HotKey()
    assert h.set("ctrl+super+a", lambda: None) == "" and list(ours.values()) == [(0x00, 0x1100)]
    layout[0] = {**mac.shortcut.PLACES, **FRENCH}
    h.other_layout()
    assert list(ours.values()) == [(0x0C, 0x1100)]
    h.rest(True)
    layout[0] = {}
    h.other_layout()                            # while a new one is chosen
    assert not ours
    h.rest(False)
    assert list(ours.values()) == [(0x00, 0x1100)]
    assert h.set("ctrl+super+w", lambda: None) == "taken" and list(ours.values()) == [(0x00, 0x1100)], "that of the system; the one before stays"


def test_the_shortcuts_of_the_system_are_written_as_in_the_settings(mac):
    keys = mac.shortcut.names({})
    assert mac.shortcut.spelled({(0x31, 0x0100), (0x31, 0x0900), (0x7E, 0x1000), (0x65, 0)}, keys) == {"super+space", "super+alt+space"}
    assert all(t.split("+")[:-1] == [m for m in ORDER if m in t.split("+")[:-1]] for t in mac.shortcut.ALWAYS)
    assert not problem_with({"super", "ctrl"}, "j", "super", ("super", "ctrl")), "the shortcut that everybody gets"


def app(at: Path, id_: str, names: dict | None = None, **files: dict) -> None:
    (at / "Contents/Resources").mkdir(parents=True)
    (at / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": id_}) if id_ else b"<plist> damaged")
    if names:
        (at / "Contents/Resources/InfoPlist.loctable").write_bytes(plistlib.dumps(names, fmt=plistlib.FMT_BINARY))
    for language, table in files.items():
        (at / f"Contents/Resources/{language}.lproj").mkdir()
        (at / f"Contents/Resources/{language}.lproj/InfoPlist.strings").write_bytes(plistlib.dumps(table, fmt=plistlib.FMT_BINARY))


def test_programs_have_the_names_that_the_finder_shows(mac, tmp_path):
    app(tmp_path / "Calculator.app", "com.apple.calculator", {"th": {"CFBundleDisplayName": "เครื่องคิดเลข"}, "en": {"CFBundleName": "Calculator"}})
    app(tmp_path / "Utilities/Terminal.app", "com.apple.Terminal", th={"CFBundleName": "เทอร์มินัล"})
    app(tmp_path / "Broken.app", "")
    app(tmp_path / "1Password.app", "com.1password.1password")
    found = {p["id"]: p["name"] for p in mac.programs.programs(["th-TH", "en-TH"], [str(tmp_path)])}
    assert {k: v for k, v in found.items() if k != "Finder"} == {"Calculator": "เครื่องคิดเลข", "Terminal": "เทอร์มินัล", "1Password": "1Password"}
    assert {p["name"] for p in mac.programs.programs(["en-US", "th-TH"], [str(tmp_path)])} >= {"Calculator", "Terminal"}, "the first language counts"


def test_a_program_that_was_chosen_from_the_list_is_kept_out_of(mac, tmp_path, home):
    """The list gave "com.agilebits.onepassword7", and the driver calls its windows "1Password 7": Khubin clicked in there as if nobody had forbidden it."""
    from khubin.core.hands import Hands
    from khubin.core.settings import Settings
    from khubin.driver.mac.apps_files import read
    app(tmp_path / "Tresor.app", "com.example.vault", {"th": {"CFBundleName": "ตู้เซฟ"}})
    chosen = next(p for p in mac.programs.programs(["th"], [str(tmp_path)]) if p["name"] == "ตู้เซฟ")
    settings = Settings()
    settings.set("blocked_apps", [chosen["id"]])
    calls_it = read(str(tmp_path / "Tresor.app")).name          # the same as whose.program, which needs a Mac
    assert Hands(types.SimpleNamespace(settings=settings)).blocked(calls_it)
