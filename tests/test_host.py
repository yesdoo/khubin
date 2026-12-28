"""The computer around the screen. What the modules of macOS and Windows say and decide is tested on every system; what they do is tested
where they run."""
import asyncio
import contextlib
import ctypes
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from khubin import host
from khubin.core.brain import Check
from khubin.core.guard import Guard, combos
from khubin.core.settings import HOTKEY, Settings
from khubin.core.texts import TEXTS
from khubin.driver.keys import parse
from khubin.host import linux, mac, secret_service, unix, win, win_pipe, win_processes
from khubin.host.keyfile import KeyFile
from khubin.wire import MAX_LINE
from tests.dial import dial

SYSTEMS = (linux, mac, win)
on_linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="how Linux does it")
on_windows = pytest.mark.skipif(sys.platform != "win32", reason="how Windows does it")
on_unix = pytest.mark.skipif(sys.platform == "win32", reason="how Linux and macOS do it")


# ---------------------------------------------------------------- what every system has to bring along


@pytest.mark.parametrize("system", SYSTEMS)
def test_every_module_keeps_the_contract(system):
    assert all(hasattr(system, name) for name in host.NAMES) and system.__all__ is host.NAMES
    assert set(system.KEYS) == {*host.WAYS, *host.RISKS} and system.COMMAND in ("ctrl", "super") and system.SHELL in ("bash", "zsh", "windows")
    assert set(system.PROMPT) == set(linux.PROMPT) and HOTKEY.match(system.DEFAULTS["hotkey"])
    said = host.__doc__
    assert all(re.search(rf"\b{name}\b", said) for name in host.NAMES), "the contract stands in the docstring"


def test_this_computer_has_one_of_them():
    mine = {"darwin": mac, "win32": win}.get(sys.platform, linux)
    assert all(getattr(host, name) is getattr(mine, name) for name in host.NAMES)


@pytest.mark.parametrize("system", SYSTEMS)
def test_the_keys_of_a_system_are_keys(system):
    for way in host.WAYS[1:]:
        assert len(parse(system.KEYS[way])) == 1, way
    g = Guard(system)
    for risk in host.RISKS:
        assert len(getattr(g.keys, risk)) == len({c for k in system.KEYS[risk].split() for c in combos(k, system.COMMAND)}), risk


@pytest.mark.parametrize("system", SYSTEMS)
def test_every_sentence_is_there_in_two_languages(system):
    for key, both in system.TEXTS.items():
        thai, english = both
        assert not re.search("[ก-๛]", english), key
        if key != "system" and thai != english:
            assert re.search("[ก-๛]", thai), key
        if key.endswith("_sub"):
            assert ": " not in thai + english, "the bar takes what stands behind a colon for a command"
    for why in ("no_screen", *(["wayland"] if system is linux else ["too_old"])):
        assert {why, f"system_{why}", f"system_{why}_fix"} <= set(system.TEXTS)
        assert Check(False, *system.TEXTS[f"system_{why}"], system.TEXTS[f"system_{why}_fix"]).lines(True)[1]
    assert {"system", "a11y_fix", "models_fix"} <= set(system.TEXTS)


def test_the_words_of_this_system_win():
    assert all(TEXTS[key] == both for key, both in host.TEXTS.items())


@pytest.mark.parametrize("system", SYSTEMS)
def test_one_variable_moves_all_folders(system, monkeypatch, tmp_path):
    monkeypatch.delenv("KHUBIN_MODELS", raising=False)
    monkeypatch.setenv("KHUBIN_HOME", str(tmp_path))
    folders = [getattr(system, f"{name}_dir")() for name in ("config", "state", "cache", "models", "runtime")]
    assert folders == [tmp_path / name for name in ("config", "state", "cache", "models", "run")]
    monkeypatch.setenv("KHUBIN_MODELS", str(tmp_path / "elsewhere"))
    assert system.models_dir() == tmp_path / "elsewhere" and system.config_dir() == tmp_path / "config"


def test_where_things_are_without_it(monkeypatch):
    for name in ("KHUBIN_HOME", "KHUBIN_MODELS", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "APPDATA", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    at = Path.home()
    assert [f.relative_to(at).as_posix() for f in (linux.config_dir(), linux.state_dir(), linux.cache_dir(), linux.models_dir())] == [
        ".config/khubin", ".local/state/khubin", ".cache/khubin", ".local/share/khubin/models"]
    assert [f.relative_to(at).as_posix() for f in (mac.config_dir(), mac.state_dir(), mac.models_dir())] == [
        "Library/Application Support/Khubin", "Library/Logs/Khubin", "Library/Application Support/Khubin/models"]
    assert [f.relative_to(at).as_posix() for f in (win.config_dir(), win.state_dir(), win.models_dir())] == [
        "AppData/Roaming/Khubin", "AppData/Local/Khubin/Logs", "AppData/Local/Khubin/models"]
    assert len(str(Path("/Users/somebody-with-a-long-name") / mac.runtime_dir().relative_to(at) / unix.SOCKET)) < 104, "a Mac takes no longer path for a socket"


@pytest.mark.parametrize("system", SYSTEMS)
def test_no_test_reaches_what_the_person_has(system, home):
    """Neither their keyring nor the list of programs that start with the login."""
    assert system.secret_get("key") is None
    system.secret_put("key", "geheim ก")
    system.secret_put("other", "x")
    assert system.secret_get("key") == "geheim ก"
    system.secret_delete("key")
    assert system.secret_get("key") is None and system.secret_get("other") == "x"
    assert system.login_is_on() is False
    if system is not linux:
        with pytest.raises(ValueError):
            system.login_switch(True)


def test_a_file_with_keys_is_for_nobody_else(tmp_path):
    f = KeyFile(tmp_path / "config")
    f.put("key", "geheim")
    assert f.get("key") == "geheim" and (sys.platform == "win32" or f.path.stat().st_mode & 0o777 == 0o600)
    f.path.write_text("{damaged")
    assert f.get("key") is None
    f.put("key", "neu")
    assert f.get("key") == "neu" and [p.name for p in f.path.parent.iterdir()] == ["keys.json"]


# ---------------------------------------------------------------- the channel


async def test_the_channel_goes_both_ways_and_only_one_can_have_it(home):
    async def echo(r, w):
        while line := await r.readline():
            w.write(line.upper())
        w.close()
    with pytest.raises(host.NotRunning):
        host.connect(1)
    server = await host.serve(echo, MAX_LINE)
    try:
        with pytest.raises(host.AlreadyRunning):
            await host.serve(echo, MAX_LINE)

        def talk():
            line = host.connect(5)
            line.write(b"hello\nworld\n")
            line.flush()
            out = [line.readline(), line.read(3)]
            line.settimeout(0.1)
            line.readline()
            with pytest.raises(OSError):
                line.readline()                 # nobody says anything more
            line.close()
            return out
        assert await asyncio.to_thread(talk) == [b"HELLO\n", b"WOR"]
        r, w = await dial()
        long = b"x" * 1_000_000 + b"\n"
        w.write(long)
        assert len(await asyncio.wait_for(r.readline(), 5)) if len(long) < 2 ** 16 else await asyncio.wait_for(r.readexactly(len(long)), 5) == long.upper()
        w.close()
    finally:
        server.close()
    with pytest.raises(host.NotRunning):
        await asyncio.to_thread(host.connect, 1)
    (await host.serve(echo, MAX_LINE)).close()          # and the place is free for the next one


@on_unix
async def test_the_socket_is_private_and_one_that_a_crash_has_left_is_replaced(home):
    path = host.runtime_dir() / unix.SOCKET
    path.parent.mkdir()
    with contextlib.closing(socket.socket(socket.AF_UNIX)) as s:
        s.bind(str(path))
    server = await host.serve(None, MAX_LINE)
    assert (path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777) == (0o600, 0o700)
    server.close()
    assert not path.exists()


@on_unix
async def test_a_folder_that_somebody_else_has_made_is_not_ours(home, monkeypatch):
    """Without a folder for the session ours lies in /tmp: another person can make one of the same name first, and wait there for our `khubin`."""
    around = host.runtime_dir().parent
    around.mkdir(parents=True, exist_ok=True)
    around.chmod(0o777)                                 # as theirs would have to be, or we could make nothing in it
    host.runtime_dir().mkdir(mode=0o700)
    for ask in (lambda: host.serve(None, MAX_LINE), lambda: asyncio.to_thread(host.connect, 1)):
        with pytest.raises(PermissionError, match="another person"):
            await ask()
    around.chmod(0o755)
    server = await host.serve(None, MAX_LINE)
    server.close()
    monkeypatch.setattr(os, "getuid", lambda: 4711)
    with pytest.raises(PermissionError, match="another person"):
        await host.serve(None, MAX_LINE)


@on_unix
def test_a_place_that_is_not_ours_is_said_and_not_a_crash(home, monkeypatch, capsys):
    from khubin import cli
    told = []
    monkeypatch.setattr(host, "notify", told.append)
    monkeypatch.setattr(cli, "Line", lambda: (_ for _ in ()).throw(PermissionError("belongs to another person")))
    assert cli.run(True) == 1 and told and "another person" in capsys.readouterr().err


def test_a_pipe_of_windows_says_whose_it_is(monkeypatch):
    monkeypatch.setenv("USERNAME", "Somebody")
    monkeypatch.delenv("KHUBIN_HOME", raising=False)
    usual = win.pipe()
    monkeypatch.setenv("KHUBIN_HOME", "C:/a test")
    assert usual == r"\\.\pipe\khubin-Somebody" and win.pipe().startswith(usual + "-") and " " not in win.pipe()


# ---------------------------------------------------------------- helpers


def alive(pid: int) -> bool:
    if sys.platform == "win32":                         # there os.kill(pid, 0) would press Ctrl+C
        return pid in {p for p, _parent, _name in win_processes._all()}
    try:
        os.kill(pid, 0)
        return not sys.platform.startswith("linux") or Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except OSError:
        return False


async def test_a_helper_ends_with_all_that_it_has_started(tmp_path):
    grandchild = "import time; print('up', flush=True); time.sleep(60)"
    child = f"import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', {grandchild!r}]); print(p.pid, flush=True); p.wait()"
    p = await asyncio.create_subprocess_exec(host.python(), "-c", child, stdout=asyncio.subprocess.PIPE, **host.spawn())
    lines = {(await asyncio.wait_for(p.stdout.readline(), 10)).strip() for _ in range(2)}
    pid = int(next(x for x in lines if x != b"up"))
    host.kill_tree(p)
    await asyncio.wait_for(p.wait(), 5)
    for _ in range(100):
        if not alive(pid):
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError("what it has started goes on running")
    host.kill_tree(p)                                   # it has ended already: no harm


def test_what_was_freed_can_be_given_back():
    host.give_back_memory()
    assert host.raised(lambda: "made") == "made"
    assert 1 <= host.fast_processors() <= os.cpu_count()


@on_unix
def test_a_group_in_which_nobody_is_alive_any_more(monkeypatch):
    """A Mac calls that "not permitted"."""
    def killpg(*_):
        raise PermissionError
    monkeypatch.setattr(unix.os, "killpg", killpg)
    unix.kill_tree(type("P", (), {"pid": 2 ** 30}))


# ---------------------------------------------------------------- Linux


@on_linux
def test_the_folders_of_xdg(monkeypatch, tmp_path):
    monkeypatch.delenv("KHUBIN_HOME", raising=False)
    monkeypatch.delenv("KHUBIN_MODELS", raising=False)
    for name in ("CONFIG_HOME", "STATE_HOME", "CACHE_HOME", "DATA_HOME", "RUNTIME_DIR"):
        monkeypatch.setenv(f"XDG_{name}", str(tmp_path / name))
    assert [f.relative_to(tmp_path).as_posix() for f in (linux.config_dir(), linux.state_dir(), linux.cache_dir(), linux.models_dir(), linux.runtime_dir())] == [
        "CONFIG_HOME/khubin", "STATE_HOME/khubin", "CACHE_HOME/khubin", "DATA_HOME/khubin/models", "RUNTIME_DIR/khubin"]


@on_linux
@pytest.mark.parametrize("env,why", [({}, "no_screen"), ({"DISPLAY": ":77", "XDG_SESSION_TYPE": "wayland"}, "wayland"), ({"DISPLAY": ":77", "XDG_SESSION_TYPE": "x11"}, "")])
def test_where_it_cannot_run_it_says_why_and_does_not_begin(home, monkeypatch, capsys, env, why):
    from khubin import cli
    said = []
    for name in ("DISPLAY", "XDG_SESSION_TYPE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(host, "notify", said.append)
    assert linux.trouble() == why
    if why:
        assert cli.run(True) == 2 and capsys.readouterr().err.strip() == TEXTS[why][0]
        assert said == ([TEXTS[why][0]] if why == "wayland" else []), "without a screen nobody can see a notification"


@on_linux
def test_starting_with_the_desktop_is_a_file_that_gnome_reads(tmp_path, monkeypatch):
    monkeypatch.delenv("KHUBIN_HOME", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("KHUBIN_LAUNCHER", raising=False)
    monkeypatch.setattr(linux.shutil, "which", lambda _: None)
    s = Settings(tmp_path / "settings.json")
    with pytest.raises(ValueError):
        s.set("at_login", True)                                 # nothing is installed that could be started
    monkeypatch.setenv("KHUBIN_LAUNCHER", "/home/some one/.local/bin/khubin")
    s.set("at_login", True)
    file = tmp_path / "autostart/khubin.desktop"
    assert s.all()["at_login"] and 'Exec="/home/some one/.local/bin/khubin" background' in file.read_text()
    assert "at_login" not in s._v
    file.write_text(file.read_text().replace("enabled=true", "enabled=false"))      # switched off in GNOME's own list
    assert not s.all()["at_login"]
    s.set("at_login", True)
    s.set("at_login", False)
    assert not s.all()["at_login"] and not file.exists()


@on_linux
def test_whether_the_desktop_is_gone(monkeypatch):
    for display, gone in ((":77", True), (":77.0", True), ("unix:77", True), ("", False), ("10.0.0.5:0", False)):
        monkeypatch.setenv("DISPLAY", display)
        assert linux.desktop_is_gone() is gone, display
    server = socket.socket(socket.AF_UNIX)
    server.bind("\0/tmp/.X11-unix/X77")                 # an X server that waits there
    server.listen()
    monkeypatch.setenv("DISPLAY", ":77")
    assert not linux.desktop_is_gone()
    server.listen(0)
    waiting = [socket.socket(socket.AF_UNIX) for _ in range(3)]
    for w in waiting:                                   # so busy that nobody else gets in
        w.setblocking(False)
        with contextlib.suppress(BlockingIOError):
            w.connect("\0/tmp/.X11-unix/X77")
    assert not linux.desktop_is_gone(), "busy is not gone"
    for w in waiting:
        w.close()
    server.close()
    assert linux.desktop_is_gone()


class FakeKit:
    """RealtimeKit, as far as we use it."""

    def __init__(self, refuse=False):
        self.refuse, self.raised = refuse, {}

    SystemBus = lambda self: self
    get_object = lambda self, *_a, **_k: self
    UInt64 = Int32 = int

    def MakeThreadHighPriority(self, thread, nice, **_k):
        if self.refuse:
            raise RuntimeError("not allowed")
        self.raised[thread] = nice


def start_threads(n, end):
    for _ in range(n):
        threading.Thread(target=end.wait, daemon=True).start()
    return "made"


@on_linux
def test_only_the_new_threads_and_this_one_are_raised(monkeypatch):
    kit, end = FakeKit(), threading.Event()
    monkeypatch.setitem(sys.modules, "dbus", kit)
    start_threads(2, end)
    before = set(map(int, os.listdir("/proc/self/task")))
    assert linux.raised(lambda: start_threads(3, end)) == "made"
    assert threading.get_native_id() in kit.raised and len(kit.raised) == 4
    assert set(kit.raised) & before == {threading.get_native_id()} and set(kit.raised.values()) == {linux.NICE}
    end.set()


@on_linux
def test_without_the_right_to_it_nothing_is_broken(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "dbus", FakeKit(refuse=True))
    assert linux.raised(lambda: "made") == "made"
    monkeypatch.setitem(sys.modules, "dbus", None)          # not installed at all
    assert linux.raised(lambda: "made") == "made"
    assert capsys.readouterr().err.count("no raised priority") == 2


@on_linux
def test_a_notification_that_cannot_be_shown_is_no_reason_to_fail(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    linux.notify("nobody hears this")
    linux.open_page("https://example.com")


# ---------------------------------------------------------------- the keyring, with a real one in a folder of its own

BUS = """<!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN" "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
<busconfig><type>session</type><listen>unix:path={0}/bus</listen><policy context="default">
<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>"""


@pytest.fixture
def keyring(monkeypatch):
    """A session bus and a GNOME keyring that nobody else knows. Returns what it was started with."""
    if not all(map(shutil.which, ("dbus-daemon", "gnome-keyring-daemon"))):
        pytest.skip("needs gnome-keyring")
    folder = Path(tempfile.mkdtemp(prefix="tk", dir="/tmp"))
    (folder / "bus.conf").write_text(BUS.format(folder))
    env = {**os.environ, "HOME": str(folder), "DBUS_SESSION_BUS_ADDRESS": f"unix:path={folder}/bus",
           **{f"XDG_{n}": str(folder / n) for n in ("CONFIG_HOME", "DATA_HOME", "CACHE_HOME", "RUNTIME_DIR")}}
    env.pop("DISPLAY", None)
    (folder / "RUNTIME_DIR").mkdir(mode=0o700)
    running = [subprocess.Popen(["dbus-daemon", f"--config-file={folder}/bus.conf", "--nofork", "--nopidfile"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)]

    def start(password: bytes | None) -> None:
        """With a password it is open, as after a login; without one it stays locked."""
        for old in running[1:]:
            old.kill()
            old.wait()
            running.remove(old)
        p = subprocess.Popen(["gnome-keyring-daemon", "--foreground", "--components=secrets", *(["--unlock"] if password else [])], env=env,
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        running.append(p)
        if password:
            p.stdin.write(password)
        p.stdin.close()
        time.sleep(0.7)
    for name in ("HOME", "DBUS_SESSION_BUS_ADDRESS", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, env[name])
    assert secret_service.bus() == f"unix:path={folder}/bus", "this would be the person's own keyring"
    monkeypatch.delenv("KHUBIN_HOME", raising=False)
    for _ in range(100):
        if (folder / "bus").exists():
            break
        time.sleep(0.05)
    yield folder, start
    for p in reversed(running):
        p.kill()
        p.wait()
    shutil.rmtree(folder, ignore_errors=True)


@on_linux
def test_a_key_is_kept_in_the_keyring_and_nowhere_else(keyring):
    folder, start = keyring
    asked = []
    linux.raised(lambda: asked.append(1))                       # libdbus has been used before in this program, and knows another bus
    file = folder / "CONFIG_HOME/khubin/keys.json"
    linux.secret_put("anthropic", "from a time without a keyring")
    assert file.stat().st_mode & 0o777 == 0o600 and linux.secret_get("anthropic") == "from a time without a keyring"
    start(b"login")
    linux.secret_put("anthropic", "sk-1")
    linux.secret_put("anthropic", "sk-ก")
    linux.secret_put("other", "2")
    assert linux.secret_get("anthropic") == "sk-ก" and linux.secret_get("other") == "2" and linux.secret_get("unknown") is None
    assert "sk-" not in file.read_text() and "from a time" not in file.read_text()
    linux.secret_delete("anthropic")
    assert linux.secret_get("anthropic") is None and linux.secret_get("other") == "2"


@on_linux
@pytest.mark.parametrize("address", [None, "", "unix:path=/run/user/1000/bus"])
def test_no_test_gets_as_far_as_the_keyring_of_the_person(monkeypatch, tmp_path, address):
    """Not even one that forgets every rule: without KHUBIN_HOME, with the bus of the desktop."""
    assert os.environ["DBUS_SESSION_BUS_ADDRESS"].endswith("/no-bus"), "this is what a program gets that a test starts"
    monkeypatch.delenv("KHUBIN_HOME")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    monkeypatch.delenv("DBUS_SESSION_BUS_ADDRESS") if address is None else monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", address)
    for touch in (lambda: linux.secret_put("test", "x"), lambda: linux.secret_get("test"), lambda: linux.secret_delete("test")):
        with pytest.raises(pytest.fail.Exception, match="own keyring"):
            touch()


@on_linux
def test_what_was_changed_while_the_keyring_was_locked_counts_afterwards(keyring):
    folder, start = keyring
    start(b"login")
    for name in ("changed", "removed", "kept"):
        linux.secret_put(name, "old")
    start(None)
    linux.secret_put("changed", "new")
    linux.secret_delete("removed")
    assert linux.secret_get("removed") is None
    start(b"login")                                             # they have opened it
    assert [linux.secret_get(n) for n in ("changed", "removed", "kept")] == ["new", None, "old"]
    linux.secret_put("changed", "newer")
    linux.secret_put("removed", "again")
    assert [linux.secret_get(n) for n in ("changed", "removed")] == ["newer", "again"]
    assert json.loads((folder / "CONFIG_HOME/khubin/keys.json").read_text()) == {}, "and the keyring has them all again"


@on_linux
def test_a_keyring_that_is_locked_is_none(keyring, caplog, monkeypatch):
    """Whoever logs in without a password would be asked for one that they do not know they have."""
    folder, start = keyring
    caplog.set_level("INFO", "khubin")
    monkeypatch.setattr(linux, "_said", set())
    start(b"login")
    linux.secret_put("anthropic", "sk-1")
    start(None)
    assert linux.secret_get("anthropic") is None
    linux.secret_put("anthropic", "sk-2")
    assert linux.secret_get("anthropic") == "sk-2" and json.loads((folder / "CONFIG_HOME/khubin/keys.json").read_text()) == {"anthropic": "sk-2"}
    before = len(caplog.messages)
    for _ in range(3):
        linux.secret_get("other")                               # as in every request
    assert before and len(caplog.messages) == before == len(set(caplog.messages)), "the log says why, once"


# ---------------------------------------------------------------- macOS and Windows, as far as it can be tested here


def test_too_old(monkeypatch):
    monkeypatch.setattr(mac.platform, "mac_ver", lambda: ("13.6.1", ("", "", ""), "arm64"))
    assert mac.trouble() == "too_old"
    build = type("V", (), {"build": 19044})
    monkeypatch.setattr(win.sys, "getwindowsversion", lambda: build, raising=False)
    monkeypatch.setattr(win, "_can_be_seen", lambda: False)
    monkeypatch.setattr(win, "_webview2", lambda: 0)
    assert win.trouble() == "too_old"
    build.build = 26100
    assert win.trouble() == "no_screen"
    monkeypatch.setattr(win, "_can_be_seen", lambda: True)
    assert win.trouble() == "no_webview2"
    monkeypatch.setattr(win, "_webview2", lambda: 131)
    assert win.trouble() == ""


def lets_in(pipe: str) -> str:
    """Whose this pipe is and who may open it, in the words of Windows: O:<owner>D:P(A;;FA;;;<who may do everything>)."""
    import _winapi
    a, k, descriptor, words = ctypes.WinDLL("advapi32"), ctypes.WinDLL("kernel32"), ctypes.c_void_p(), ctypes.c_void_p()
    handle = _winapi.CreateFile(pipe, _winapi.GENERIC_READ, 0, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        assert a.GetSecurityInfo(ctypes.c_void_p(handle), 6, 1 | 4, None, None, None, None, ctypes.byref(descriptor)) == 0     # of a kernel object: owner and list
        assert a.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, 1 | 4, ctypes.byref(words), None)
        return ctypes.wstring_at(words.value)
    finally:
        _winapi.CloseHandle(handle)
        k.LocalFree(descriptor), k.LocalFree(words)


@on_windows
async def test_nobody_else_on_this_computer_can_open_our_pipe(home):
    """A pipe that is made without saying whose it is can be read by everybody, and that is how asyncio makes them."""
    import _winapi
    plain = _winapi.CreateNamedPipe(win.pipe() + "-plain", _winapi.PIPE_ACCESS_DUPLEX, 0, 1, 512, 512, 0, 0)
    server = await host.serve(None, MAX_LINE)
    try:
        assert ";;;WD)" in lets_in(win.pipe() + "-plain"), "this is how the world would stand there"
        owner, who = re.fullmatch(r"O:(\S+?)D:P\(A;;FA;;;(\S+?)\)", lets_in(win.pipe())).groups()
        assert owner == who and who in (win_pipe.me(), "LA"), "LA: how Windows abbreviates its first administrator, whom GitHub's machines use"
        assert win_pipe.me().endswith("-500") == (who == "LA")
    finally:
        server.close()
        _winapi.CloseHandle(plain)


@on_windows
def test_a_pipe_that_somebody_else_has_put_there_gets_nothing(home, monkeypatch):
    import _winapi
    strange = _winapi.CreateNamedPipe(win.pipe(), _winapi.PIPE_ACCESS_DUPLEX, 0, 1, 512, 512, 0, 0)
    monkeypatch.setattr(win_pipe, "me", lambda: "S-1-5-21-1-1-1-1001")
    try:
        with pytest.raises(OSError, match="another person"):
            host.connect(1)
    finally:
        _winapi.CloseHandle(strange)


@on_windows
def test_whoever_has_ended_hard_takes_the_helpers_along_but_no_program_of_the_person(tmp_path):
    """The core is killed and can do nothing more. Its helper hangs and does not notice; what that has opened for the person stays."""
    helper = tmp_path / "stand_in.py"
    helper.write_text("import sys; sys.orig_argv.append('khubin.ears'); import subprocess, time, khubin\n"        # as `python -m khubin.ears` would have it
                      "p = subprocess.Popen(['ping', '-n', '60', '127.0.0.1'], stdout=subprocess.DEVNULL); print(p.pid, flush=True); time.sleep(60)")
    core = ("import subprocess, sys, time; from khubin import host; o = host.spawn(); "
            f"p = subprocess.Popen([sys.executable, {str(helper)!r}], stdout=subprocess.PIPE, **o); print(p.pid, int(p.stdout.readline()), flush=True); time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-c", core], stdout=subprocess.PIPE, cwd=Path(__file__).parents[1], env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])})
    ours, theirs = map(int, p.stdout.readline().split())
    assert alive(ours) and alive(theirs)
    p.kill()
    p.wait()
    end = time.monotonic() + 5
    while alive(ours) and time.monotonic() < end:
        time.sleep(0.05)
    assert not alive(ours) and alive(theirs)
    os.kill(theirs, 9)


@on_windows
def test_the_person_s_own_places_in_windows(monkeypatch, tmp_path):
    """The Credential Manager and the list of programs that start with the login: under names that are only there for this test."""
    from khubin.host import win_secrets
    monkeypatch.delenv("KHUBIN_HOME")
    monkeypatch.setattr(win_secrets, "_target", lambda name: f"Khubin-test/{name}")
    try:
        assert win.secret_get("key") is None
        win.secret_put("key", "geheim ก")
        assert win.secret_get("key") == "geheim ก"
        with pytest.raises(OSError) as e:
            win.secret_put("key", "x" * 3000)
        assert "xxx" not in str(e.value)
    finally:
        win.secret_delete("key")
    win.secret_delete("key")
    assert win.secret_get("key") is None
    if win._noted(win.RUN):
        pytest.skip("Khubin is installed here")
    with pytest.raises(ValueError):
        win.login_switch(True)
    monkeypatch.setattr(win, "installed", lambda: r"C:\Some where\Khubin.exe")
    import winreg
    try:
        win.login_switch(True)
        assert win.login_is_on() and win._noted(win.RUN) == r'"C:\Some where\Khubin.exe" background'
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, win.APPROVED, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "Khubin", 0, winreg.REG_BINARY, bytes([3] + [0] * 11))               # as the Task Manager does it
        assert not win.login_is_on()
        win.login_switch(True)
        assert win.login_is_on()
    finally:
        win.login_switch(False)
    assert not win.login_is_on() and win._noted(win.RUN) is None


@on_windows
def test_how_old_we_are():
    out = subprocess.run([sys.executable, "-c", "import time; time.sleep(1); from khubin import host; print(host.our_age())"], capture_output=True, text=True,
                         cwd=Path(__file__).parents[1], check=True).stdout
    assert 1 <= float(out) < 10


def test_a_windows_program_without_a_console_can_print_and_one_with_a_pipe_can_print_thai(monkeypatch, tmp_path):
    pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr(sys, "stderr", None)
    monkeypatch.setattr(sys, "stdout", pipe)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Khubin.exe"))
    monkeypatch.setenv("PYTHONUTF8", "")
    monkeypatch.chdir(tmp_path)
    for _ in range(2):
        win.prepare()
    print("✓ พร้อมใช้งาน")
    print("nobody hears this", file=sys.stderr)
    pipe.flush()
    assert sys.stdin.read() == "" and pipe.buffer.getvalue().decode().rstrip() == "✓ พร้อมใช้งาน"
    assert Path.cwd() == Path.home() and os.environ["PYTHONUTF8"] == "1"
    sys.stdin.close()
    sys.stderr.close()


def test_what_the_mac_says_is_no_script(monkeypatch):
    ran = []
    monkeypatch.setattr(mac.subprocess, "run", lambda command, **_: ran.append(command))
    mac.notify('it said "quit" & more')
    assert ran[0][-1] == 'it said "quit" & more' and not any("quit" in part for part in ran[0][:-1])


def test_where_tailscale_is(monkeypatch, tmp_path):
    monkeypatch.setattr(linux.shutil, "which", lambda name, path=None: None)
    assert linux.tailscale() == ("", "sudo tailscale") and mac.tailscale()[0] in ("", "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    assert win.tailscale() == ("", "tailscale")
    (tmp_path / "Tailscale").mkdir()
    (tmp_path / "Tailscale/tailscale.exe").touch()
    assert win.tailscale()[0].endswith("tailscale.exe")
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "nowhere"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tailscale.exe").touch()
    monkeypatch.setattr(win.shutil, "which", lambda name, path=None: r"./tailscale.exe")
    assert win.tailscale()[0] == "", "Windows looks into the folder one happens to be in first: that is where downloads lie"
