"""The lock screen, against stand-ins for GNOME's services on a bus of our own, and GNOME's own on a virtual desktop."""
import asyncio
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

from bench import desk as desks
from khubin.wire import Child
from tests.test_app import running  # noqa: F401  (a fixture)
from tests.test_locked import follows

SCENE = '''
import sys, threading
from gi.repository import Gio, GLib
SHARED = "org.freedesktop.ScreenSaver"                  # KDE answers there. GNOME and its relatives have somebody there who only says that he does not know
SAVER = SHARED if sys.argv[1] == "kde" else f"org.{sys.argv[1]}.ScreenSaver"
XML = f"""<node><interface name="{SAVER}"><method name="GetActive"><arg type="b" direction="out"/></method></interface>
<interface name="org.gnome.SessionManager"><method name="Inhibit"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="u" direction="out"/></method>
<method name="Uninhibit"><arg type="u" direction="in"/></method></interface></node>"""
bus, told, locked, busy = Gio.bus_get_sync(Gio.BusType.SESSION), [], [False], [False]

def call(_bus, _who, _path, _interface, method, args, answer):
    told.append((method, args.unpack()))
    if not busy[0]:
        answer.return_value({"GetActive": GLib.Variant("(b)", (locked[0],)), "Inhibit": GLib.Variant("(u)", (77,))}.get(method))

for i, path in zip(Gio.DBusNodeInfo.new_for_xml(XML).interfaces, ("/" + SAVER.replace(".", "/"), "/org/gnome/SessionManager")):
    bus.register_object(path, i, call, None, None)
if SAVER != SHARED:
    i = Gio.DBusNodeInfo.new_for_xml(XML.replace(SAVER, SHARED)).interfaces[0]
    bus.register_object("/org/freedesktop/ScreenSaver", i, lambda *a: a[-1].return_dbus_error("org.freedesktop.DBus.Error.NotSupported", "no"), None, None)
    Gio.bus_own_name_on_connection(bus, SHARED, Gio.BusNameOwnerFlags.NONE, None, None)
loop = GLib.MainLoop()
threading.Thread(target=loop.run, daemon=True).start()
from khubin.driver.linux.lock import Awake, Lock
early = Lock()
early.is_on()
for name in (SAVER, "org.gnome.SessionManager"):
    Gio.bus_own_name_on_connection(bus, name, Gio.BusNameOwnerFlags.NONE, None, None)
import time; time.sleep(0.3)
lock, awake = Lock(), Awake()
print(lock.is_on()); locked[0] = True; print(lock.is_on())
awake.set(True); awake.set(True); awake.set(False); awake.set(False)
print([t for t in told if t[0] != "GetActive"])
def answers():
    lock, out = Lock(), []
    for locked[0], busy[0] in ((False, False), (True, True), (True, False), (False, True), (False, False)):
        out.append(lock.is_on())
    return out
print(answers())
locked[0] = True; print(early.is_on())
'''


@pytest.mark.parametrize("desktop", ["gnome", "kde", "cinnamon", "mate", "xfce"])
@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="needs dbus-run-session")
def test_locked_and_kept_awake(tmp_path, desktop):
    (tmp_path / "scene.py").write_text(SCENE)
    r = subprocess.run(["dbus-run-session", "--", sys.executable, str(tmp_path / "scene.py"), desktop], capture_output=True, text=True, timeout=30,
                       env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHONPATH": str(Path(__file__).resolve().parents[3])})
    assert r.stdout.split("\n")[:3] == ["False", "True", "[('Inhibit', ('khubin', 0, 'Working for you', 8)), ('Uninhibit', (77,))]"], r.stderr
    assert r.stdout.split("\n")[3] == "[False, False, True, True, False]", "a desktop that is too busy to answer has neither locked the screen nor unlocked it"
    assert r.stdout.split("\n")[4] == "True", "it was asked right after the login, before the desktop had started the service that knows"


def test_without_a_desktop_nothing_is_locked(monkeypatch):
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nowhere/at/all")
    r = subprocess.run([sys.executable, "-c", "from khubin.driver.linux.lock import Lock, Awake; print(Lock().is_on()); Awake().set(True)"], capture_output=True, text=True, timeout=30,
                       cwd=Path(__file__).resolve().parents[3])
    assert r.stdout == "False\n" and r.returncode == 0, r.stderr


# ---------------------------------------------------------------- GNOME's own

# GNOME can lock the screen only when there is a login screen, and asks the system for that when it starts.
LOGIN = '''
from gi.repository import Gio, GLib
XML = '<node><interface name="org.gnome.DisplayManager.Manager"><property name="Version" type="s" access="read"/></interface></node>'
bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
bus.register_object("/org/gnome/DisplayManager/Manager", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], None, lambda *_: GLib.Variant("s", "46.2"), None)
Gio.bus_own_name_on_connection(bus, "org.gnome.DisplayManager", Gio.BusNameOwnerFlags.NONE, None, None)
print("here", flush=True)
GLib.MainLoop().run()
'''


class Gnome:
    """A virtual desktop of its own, whose screen can be locked."""

    def __init__(self):
        self.desk, _ = desks.start(f"{os.environ.get('KHUBIN_TEST_DESK', 'drvtest')[:18]}-lock", desks.Options(size="1280x720", scale=1), owner=os.getpid())
        self.desk.spawn([sys.executable, "-u", "-c", LOGIN], log="login")
        self.until(lambda: (self.desk.dir / "log/login.log").read_text() == "here\n")
        self.desk.spawn(["gnome-shell", "--x11", "--replace"], log="wm")
        self.until(lambda: self.saver("GetActive") == "(false,)")

    def until(self, what, seconds=20):
        desks._wait("the lock screen", what, seconds)

    def saver(self, method, *args):
        ask = ["gdbus", "call", "--session", "--dest", "org.gnome.ScreenSaver", "--object-path", "/org/gnome/ScreenSaver", "--method", f"org.gnome.ScreenSaver.{method}"]
        return subprocess.run([*ask, *args], env=self.desk.env, capture_output=True, text=True, timeout=15).stdout.strip()

    def driver(self):
        env = {"PYTHONPATH": str(Path(__file__).resolve().parents[3]), "PYTHONDONTWRITEBYTECODE": "1"}
        return self.desk.command([sys.executable, "-m", "khubin.driver"], env)


@pytest.fixture(scope="module")
def gnome():
    g = Gnome()
    yield g
    g.desk.stop()


async def test_the_microphone_goes_with_the_lock_screen_of_gnome(gnome, running, monkeypatch):  # noqa: F811
    took = await follows(running, monkeypatch, gnome.driver(), lambda: gnome.saver("Lock"), lambda: gnome.saver("SetActive", "false"))
    assert min(took) < 50 and max(took) < 500, f"{took} ms for a question"          # on a busy computer one of them may take longer


async def test_a_gnome_that_hangs_behind_its_lock_screen_has_not_unlocked_it(gnome):
    c = Child("driver", gnome.driver())
    await c.start()
    shell = next(pid for pid, name in gnome.desk.processes() if name == "gnome-shell")
    try:
        await c.call("hello", timeout=30)
        for method, args, by in (("GetActive", (), ""), ("Lock", (), "lock"), ("SetActive", ("false",), "")):
            gnome.saver(method, *args)
            assert await c.call("locked") == {"by": by}
            os.kill(shell, signal.SIGSTOP)
            assert await c.call("locked") == {"by": by}, "what it said last"
            os.kill(shell, signal.SIGCONT)
            await asyncio.sleep(0.5)
    finally:
        os.kill(shell, signal.SIGCONT)
        await c.stop()
