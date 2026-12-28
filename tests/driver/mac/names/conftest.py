"""The reader of buttons and the programs of a Mac, on a pretended one: they run on every computer."""
import importlib
import plistlib
import sys
from types import SimpleNamespace

import pytest

from . import world

PARTS = ("a11y_api", "a11y_windows", "a11y_tree", "a11y_names", "a11y_one", "reader", "apps_files", "terminals", "programs")


@pytest.fixture(scope="package")
def modules():
    """khubin.driver.mac with stand-ins for the frameworks. Nobody else gets to see it so."""
    ours = lambda: [m for m in sys.modules if m.startswith("khubin.driver.mac.") or m in world.stand_ins]
    package = importlib.import_module("khubin.driver.mac")

    def out() -> dict:
        """Also from the package: "from . import terminals" takes what it finds there, and on a Mac that would be the real one, which another test has loaded."""
        gone = {m: sys.modules.pop(m) for m in ours()}
        for m in gone:
            vars(package).pop(m.removeprefix("khubin.driver.mac."), None)
        return gone
    kept = out()
    sys.modules.update(world.stand_ins)
    yield SimpleNamespace(**{p: importlib.import_module(f"khubin.driver.mac.{p}") for p in PARTS})
    out()
    sys.modules.update(kept)
    vars(package).update({m.removeprefix("khubin.driver.mac."): module for m, module in kept.items() if m.startswith("khubin.driver.mac.")})


@pytest.fixture
def mac(modules, monkeypatch):
    """A Mac without programs. In the end nothing may have been asked that must not be asked."""
    world.reset()
    modules.a11y_windows._program.cache_clear()
    monkeypatch.setattr(modules.terminals, "path", lambda pid: world.paths.get(pid, ""))
    monkeypatch.setattr(modules.a11y_windows, "_function", lambda *a: None)          # on a real Mac the real window server would answer
    modules.front = 1
    monkeypatch.setattr(modules.a11y_windows, "front_pid", lambda: modules.front)
    monkeypatch.setattr(modules.a11y_windows, "keyboard_pid", lambda: modules.front)
    yield modules
    assert world.sins == [], "asked for something that must not be asked for"


@pytest.fixture
def bundle(tmp_path):
    """bundle("Safari", "com.apple.Safari") makes the folder of a program and returns the path of the file it runs from."""
    def make(name: str, id_: str, below: str = "", tables: dict | None = None, **info: object) -> str:
        path = tmp_path / below / f"{name}.app"
        (path / "Contents/Resources").mkdir(parents=True, exist_ok=True)
        (path / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleIdentifier": id_, "CFBundleName": name, "CFBundleExecutable": name,
                                                                   "CFBundlePackageType": "APPL", **info}, fmt=plistlib.FMT_BINARY))
        for file, content in (tables or {}).items():
            (path / "Contents/Resources" / file).parent.mkdir(exist_ok=True)
            (path / "Contents/Resources" / file).write_bytes(content)
        return f"{path}/Contents/MacOS/{name}"
    return make

