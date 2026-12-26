"""Tests of the shared part of the driver, on the desktop of pretend.py. What needs a real one lies in a folder for its system."""
import importlib.util
import sys

import pytest

from khubin.driver import system

from .pretend import Desk
from .talk import Talk

# All of it needs X11 and the virtual desktops of bench/, and most of it cannot even be read elsewhere. The folder of another system may
# hold tests that run here as well, against stand-ins: it decides by itself.
collect_ignore = [] if sys.platform == "linux" else ["linux"]


def real():
    """The folder of this computer, or a reason to skip."""
    folder = system.FOLDERS.get(sys.platform)
    if not folder or importlib.util.find_spec(f"khubin.driver.{folder}") is None:
        pytest.skip(f"there is no driver for {sys.platform}")
    return system.load()


@pytest.fixture(params=["pretend", "real"])
def here(request):
    """A test with this runs twice: on the desktop of pretend.py and with the folder of this computer, as far as that needs no screen."""
    return Desk().system if request.param == "pretend" else real()


@pytest.fixture
def desk():
    return Desk()


@pytest.fixture
def talk(tmp_path, monkeypatch):
    """talk(desk) starts a driver on that desk and is the core's end of it."""
    open_ones = []

    def start(desk: Desk) -> Talk:
        desk.reader_file = tmp_path / "pretend.json"
        monkeypatch.setenv("KHUBIN_PRETEND", str(desk.reader_file))
        if desk.watched_apart:
            desk.watch_file = tmp_path / "watch.jsonl"
            desk.watch_file.touch()
            monkeypatch.setenv("KHUBIN_PRETEND_WATCH", str(desk.watch_file))
        desk.write_down()
        open_ones.append(Talk(desk))
        return open_ones[-1]
    yield start
    for t in open_ones:
        t.close()
