"""No test may touch what the person at this computer has: their settings, the keys in their keyring, the Khubin that they are using."""
import os
import shutil
import socket
import sys
import tempfile
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

import pytest

from khubin import host
from khubin.host import secret_service

collect_ignore = [] if os.environ.get("KHUBIN_REAL_DESKTOP") == "yes" else ["real"]     # they would take the mouse and the keyboard of this computer
SHORT = None if sys.platform == "win32" else "/tmp"     # the path of a socket may have some hundred letters; on a Mac pytest's own folder has more
if not sys.platform.startswith("linux"):
    collect_ignore_glob = ["test_bench_*.py", "test_install.py", "test_ears_microphone.py"]     # the bench, install.sh and PipeWire belong to Linux
os.environ.setdefault("KHUBIN_MODELS", str(host.models_dir()))          # the models that are installed here are only read
HOME = os.environ["KHUBIN_HOME"] = tempfile.mkdtemp(prefix="tests", dir=SHORT)

# Their keyring answers on the session bus of their desktop, and their notifications are shown by it. No test finds that bus, nor does any
# program that a test starts: a second lock, for the day on which somebody forgets the first. A test that needs a bus brings its own.
THEIRS = tuple(filter(None, (os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "unix:path=/run/user/")))
os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={HOME}/no-bus"
_address = secret_service.bus
socket.getfqdn = lambda name="": name or "localhost"         # http.server asks for the name of 127.0.0.1; on GitHub's Macs the answer takes 35 s


def _only_a_bus_of_our_own() -> str:
    address = _address()
    if address.startswith(THEIRS):
        pytest.fail("this test would have gone to the person's own keyring")
    return address


secret_service.bus = _only_a_bus_of_our_own


def pytest_unconfigure():
    shutil.rmtree(HOME, ignore_errors=True)


if not find_spec("khubin.core.hearing"):                     # it is built at the same time as those who ask it (second.py, app.py)
    sys.modules["khubin.core.hearing"] = import_module("tests.stub_hearing")


@pytest.fixture
def as_on_linux(monkeypatch):
    """For tests that speak of the keys of Linux: Ctrl copies, and Shift+Delete deletes for good. What is different elsewhere is tested everywhere
    in test_other_systems.py, with the system as an argument."""
    from khubin.core import quick
    from khubin.host import linux
    for name in ("KEYS", "COMMAND", "SHELL", "DEFAULTS"):
        monkeypatch.setattr(host, name, getattr(linux, name))
    monkeypatch.setattr(quick, "_TABLE", quick.table(linux))
    monkeypatch.setattr(quick.match, "__defaults__", ("", quick._TABLE))


@pytest.fixture
def home(monkeypatch):
    """A folder for everything that Khubin keeps, for this test alone. Of somebody who has the first start behind them."""
    folder = Path(tempfile.mkdtemp(prefix="td", dir=SHORT))
    (folder / "config").mkdir(mode=0o700)
    (folder / "config/settings.json").write_text('{"first": {"agreed": 1, "past": [], "done": true}, "ai": {"way": "", "of": {}, "agreed": []}}')
    monkeypatch.setenv("KHUBIN_HOME", str(folder))
    from khubin.core import ways                        # it remembers the settings that it follows, and keys that could not be saved
    monkeypatch.setattr(ways, "_settings", None)
    monkeypatch.setattr(ways.keys, "_unsaved", {})
    yield folder
    shutil.rmtree(folder, ignore_errors=True)
