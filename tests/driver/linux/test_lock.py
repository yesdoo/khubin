"""The lock screen, against stand-ins for GNOME's services on a bus of our own."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCENE = '''
import sys, threading
from gi.repository import Gio, GLib
XML = """<node><interface name="org.gnome.ScreenSaver"><method name="GetActive"><arg type="b" direction="out"/></method></interface>
<interface name="org.gnome.SessionManager"><method name="Inhibit"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="u" direction="out"/></method>
<method name="Uninhibit"><arg type="u" direction="in"/></method></interface></node>"""
bus, told, locked, busy = Gio.bus_get_sync(Gio.BusType.SESSION), [], [False], [False]

def call(_bus, _who, _path, _interface, method, args, answer):
    told.append((method, args.unpack()))
    if not busy[0]:
        answer.return_value({"GetActive": GLib.Variant("(b)", (locked[0],)), "Inhibit": GLib.Variant("(u)", (77,))}.get(method))

for i, path in zip(Gio.DBusNodeInfo.new_for_xml(XML).interfaces, ("/org/gnome/ScreenSaver", "/org/gnome/SessionManager")):
    bus.register_object(path, i, call, None, None)
loop = GLib.MainLoop()
for name in ("org.gnome.ScreenSaver", "org.gnome.SessionManager"):
    Gio.bus_own_name_on_connection(bus, name, Gio.BusNameOwnerFlags.NONE, None, None)
threading.Thread(target=loop.run, daemon=True).start()
import time; time.sleep(0.3)
from khubin.driver.linux.lock import Awake, Lock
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
'''


@pytest.mark.skipif(not shutil.which("dbus-run-session"), reason="needs dbus-run-session")
def test_locked_and_kept_awake(tmp_path):
    (tmp_path / "scene.py").write_text(SCENE)
    r = subprocess.run(["dbus-run-session", "--", sys.executable, str(tmp_path / "scene.py")], capture_output=True, text=True, timeout=30,
                       env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "PYTHONPATH": str(Path(__file__).resolve().parents[3])})
    assert r.stdout.split("\n")[:3] == ["False", "True", "[('Inhibit', ('khubin', 0, 'Working for you', 8)), ('Uninhibit', (77,))]"], r.stderr
    assert r.stdout.split("\n")[3] == "[False, False, True, True, False]", "a desktop that is too busy to answer has neither locked the screen nor unlocked it"


def test_without_a_desktop_nothing_is_locked(monkeypatch):
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nowhere/at/all")
    r = subprocess.run([sys.executable, "-c", "from khubin.driver.linux.lock import Lock, Awake; print(Lock().is_on()); Awake().set(True)"], capture_output=True, text=True, timeout=30,
                       cwd=Path(__file__).resolve().parents[3])
    assert r.stdout == "False\n" and r.returncode == 0, r.stderr
