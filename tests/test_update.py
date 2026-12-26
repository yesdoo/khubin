"""New versions: what is believed, what is fetched, and what the person hears of it."""
import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
import threading
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from khubin import host, update
from khubin.core import updates
from khubin.core.texts import TEXTS
from khubin.host import installer_linux, installer_mac, installer_win
from khubin.ui.words import MORE
from khubin.update import CannotUpdate

PROJECT = Path(__file__).resolve().parents[1]
KEY, NEXT, THEIRS = (Ed25519PrivateKey.generate() for _ in range(3))
FILE = b"installer " * 100_000


class Page:
    """What GitHub answers: address -> bytes, or how many of them arrive before the line breaks."""

    def __init__(self):
        self.files, self.asked = {}, []

    def release(self, version="2.0", key=KEY, file=FILE, **more):
        f = {"name": "Khubin-test.bin", "size": len(FILE), "sha256": hashlib.sha256(FILE).hexdigest()} | more
        text = json.dumps({"version": version, "files": {"test": f}, "news": {"th": "เร็วขึ้น", "en": "Faster"}}, ensure_ascii=False)
        self.files[f"{update.SITE}/latest/download/latest.json"] = json.dumps({"release": text, "signatures": [key.sign(text.encode()).hex()]}).encode()
        self.files[f"{update.SITE}/download/v{version}/{f['name']}"] = file

    def open(self, address):
        self.asked.append(address)
        if address not in self.files:
            raise urllib.error.URLError("no route to host")
        import io
        return io.BytesIO(self.files[address])


@pytest.fixture
def page(home, monkeypatch):
    p = Page()
    monkeypatch.setattr(update, "_open", p.open)
    monkeypatch.setattr(update, "KEYS", tuple(k.public_key().public_bytes_raw().hex() for k in (KEY, NEXT)))
    monkeypatch.setattr(host, "installer", SimpleNamespace(kind=lambda: "test", system=lambda: "15.3", hindrance=lambda: "", prepare=lambda file, version: file, replace=lambda ready: None))
    return p


def code(what, *args):
    with pytest.raises(CannotUpdate) as e:
        what(*args)
    assert f"update_{e.value.code}" in TEXTS
    return e.value.code


# ---------------------------------------------------------------- versions


def test_versions_are_numbers():
    ordered = ["0.9", "1", "1.0.1", "1.2", "1.10", "1.10.0.1", "2.0"]
    assert sorted(reversed(ordered), key=update.number) == ordered and update.number("1.0.0") == update.number("1")
    for nonsense in ("", "1.", "v1", "1.0-beta", "1.0\n", "๑.๒", "1.2.3.4.5", "9" * 50):
        with pytest.raises(ValueError):
            update.number(nonsense)


def test_our_own_version_can_be_compared():
    assert update.number(update.__version__)


# ---------------------------------------------------------------- what is believed


@pytest.mark.parametrize("key", [KEY, NEXT])
def test_a_release_of_ours(page, key):
    page.release("2.0", key)
    new = update.look()
    assert (new.version, new.news["en"]) == ("2.0", "Faster") and update.fetch(new).read_bytes() == FILE
    assert page.asked == [f"{update.SITE}/latest/download/latest.json", f"{update.SITE}/download/v2.0/Khubin-test.bin"], "and nothing about the person in it"


@pytest.mark.parametrize("version", ["0.9", "1.0.0", "1"])
def test_an_older_one_is_none(page, version, monkeypatch):
    """Signed by us once upon a time, and shown again by somebody who knows what was wrong with it."""
    monkeypatch.setattr(update, "__version__", "1.0.0")
    page.release(version)
    assert update.look() is None


def test_nobody_else_can_make_one(page):
    latest = f"{update.SITE}/latest/download/latest.json"
    page.release(key=THEIRS)
    assert code(update.look) == "stranger"
    page.release()
    good = page.files[latest]
    for bad in (good.replace(b"2.0", b"3.0"), good.replace(b'"release"', b'"other"'), b"", b"<html>", b"[]", b'{"release": 1, "signatures": []}', good[:-20],
                json.dumps({**json.loads(good), "signatures": []}).encode(), json.dumps({**json.loads(good), "signatures": ["ab", "zz"]}).encode()):
        page.files[latest] = bad
        assert code(update.look) == "stranger", bad[:80]
    page.files[latest] = json.dumps({**json.loads(good), "signatures": ["ab" * 64, *json.loads(good)["signatures"]]}).encode()
    assert update.look().version == "2.0", "one good signature is enough: there may be two during a change of keys"


def test_without_a_key_nothing_is_ever_asked(page, monkeypatch):
    monkeypatch.setattr(update, "KEYS", ())
    page.release()
    assert not update.possible() and code(update.look) == "stranger"


def test_nothing_for_this_system(page, monkeypatch):
    page.release()
    monkeypatch.setattr(host.installer, "kind", lambda: "win-arm64")
    assert update.look() is None


@pytest.mark.parametrize("name", ["../../bin/sh", "a/b", "a\\b", "", ".hidden", "C:x"])
def test_a_name_is_no_path(page, name):
    page.release(name=name)
    assert code(update.look) == "stranger"


# ---------------------------------------------------------------- what is fetched


def left():
    return [p.name for p in update.folder().rglob("*")] if update.folder().exists() else []


@pytest.mark.parametrize("file, why", [(FILE[:-1], "network"), (b"", "network"), (FILE + b"x", "damaged"), (FILE[:-1] + b"x", "damaged")])
def test_a_file_that_is_not_the_one_is_gone_at_once(page, file, why):
    page.release(file=file)
    new = update.look()
    assert code(update.fetch, new) == why and left() == []


def test_no_connection(page):
    assert code(update.look) == "network"
    page.release()
    new = update.look()
    page.files.clear()
    assert code(update.fetch, new) == "network" and left() == []


def test_no_room_and_a_system_that_is_too_old(page, monkeypatch):
    page.release(needs="15.4")
    assert code(update.fetch, update.look()) == "system"
    page.release(needs="15.3")
    new = update.look()
    monkeypatch.setattr(shutil, "disk_usage", lambda folder: SimpleNamespace(free=1000))
    assert code(update.fetch, new) == "room" and len(page.asked) == 2, "nothing was fetched for it"


# ---------------------------------------------------------------- what the person hears


class Khubin:
    def __init__(self):
        self.told, self.said, self.settings, self.quitting = [], [], {"updates": True}, asyncio.Event()
        self.session, self.ui = SimpleNamespace(busy=False), self
        self.jobs = []

    def cast(self, event, **p):
        self.said.append(p["text"]) if event == "say" else self.told.append(p)

    def tr(self, key, *args):
        return TEXTS[key][1].format(*args)

    def later(self, work):
        self.jobs.append(asyncio.create_task(work))

    def states(self):
        """Without repetitions."""
        s = [t["state"] for t in self.told]
        return [x for i, x in enumerate(s) if not i or s[i - 1] != x]


@pytest.fixture
def khubin(page, monkeypatch):
    monkeypatch.setattr(updates, "FIRST", 0)
    monkeypatch.setattr(updates, "HOUR", 0.01)
    return Khubin()


async def watched(u, seconds=0.3):
    t = asyncio.create_task(u.watch())
    await asyncio.sleep(seconds)
    t.cancel()


async def test_once_a_day_and_never_when_switched_off(khubin, page, monkeypatch):
    page.release()
    khubin.settings["updates"] = False
    await watched(updates.Updates(khubin))
    assert not page.asked
    khubin.settings["updates"] = True
    await watched(updates.Updates(khubin))
    assert len(page.asked) == 1 and khubin.told[-1] == {"possible": True, "state": "new", "version": "2.0", "news": {"th": "เร็วขึ้น", "en": "Faster"}}
    again = Khubin()                                                        # started once more on the same day
    await watched(updates.Updates(again))
    assert len(page.asked) == 1 and again.told[-1]["state"] == "new" and again.told[-1]["version"] == "2.0"
    now = updates.time.time
    for change in (90_000, -90_000):                                        # the next day; and a clock that was wrong before
        monkeypatch.setattr(updates.time, "time", lambda: now() + change)
        before = len(page.asked)
        await watched(updates.Updates(Khubin()))
        assert len(page.asked) == before + 1


async def test_without_internet_nobody_is_told_unless_they_have_asked(khubin, page):
    u = updates.Updates(khubin)
    watching = asyncio.create_task(u.watch())
    for _ in range(1000):
        await asyncio.sleep(0.01)
        if len(page.asked) > 1 and u.now["state"] == "":
            break
    watching.cancel()
    assert len(page.asked) > 1 and khubin.states()[:4] == ["looking", "", "looking", ""], "it goes on trying"
    u.wish("look")
    await khubin.jobs[0]
    assert khubin.told[-1]["state"] == "failed" and khubin.told[-1]["why"] == "network" and not khubin.said
    await u.install()                                                       # from the menu of the bar, where nobody sees the settings
    assert khubin.said == [TEXTS["update_network"][1]]


async def test_one_click(khubin, page, monkeypatch):
    done = []
    monkeypatch.setattr(host.installer, "prepare", lambda file, version: done.append((file.read_bytes() == FILE, version)) or file)
    monkeypatch.setattr(host.installer, "replace", lambda ready: done.append(khubin.quitting.is_set()))
    page.release()
    u = updates.Updates(khubin)
    u.wish("install")
    u.wish("install")                                                       # a second click while it runs
    khubin.session.busy = True
    for _ in range(300):
        await asyncio.sleep(0.01)
        if khubin.told and khubin.told[-1]["state"] == "waiting":
            break
    assert khubin.told[-1]["state"] == "waiting" and not khubin.quitting.is_set() and done == [(True, "2.0")], "not in the middle of a request"
    khubin.session.busy = False
    await asyncio.wait_for(khubin.quitting.wait(), 5)
    await asyncio.gather(*khubin.jobs)
    assert done[1:] == [False] and khubin.states() == ["looking", "new", "fetching", "installing", "waiting", "installing"]
    assert max(t.get("share", 0) for t in khubin.told) == 1 and "2.0" in khubin.said[0]

    monkeypatch.setattr(update, "__version__", "2.0")                       # it has worked
    monkeypatch.setattr(updates, "__version__", "2.0")
    after = Khubin()
    await watched(updates.Updates(after))
    assert after.said == ["Updated to version 2.0"] and left() == []
    await watched(updates.Updates(once_more := Khubin()))
    assert once_more.said == []


async def test_an_installer_that_did_nothing_is_no_success(khubin, page):
    page.release()
    u = updates.Updates(khubin)
    await u.install()
    after = Khubin()                                                        # and the old version has been started again
    await watched(updates.Updates(after))
    assert after.told[-1]["state"] == "failed" and after.told[-1]["version"] == "2.0" and after.said == []


@pytest.mark.parametrize("where, error, why", [("hindrance", None, "place"), ("prepare", OSError("codesign"), "failed"), ("replace", PermissionError("blocked"), "failed")])
async def test_whatever_goes_wrong_khubin_stays(khubin, page, monkeypatch, where, error, why):
    def wrong(*args):
        if error:
            raise error
        return why
    monkeypatch.setattr(host.installer, where, wrong)
    page.release()
    u = updates.Updates(khubin)
    await u.install()
    assert khubin.told[-1]["state"] == "failed" and khubin.told[-1]["why"] == why and khubin.said[-1] == TEXTS[f"update_{why}"][1] and not khubin.quitting.is_set()
    after = Khubin()
    await watched(updates.Updates(after))
    assert after.told[-1]["state"] == "new", "it was not even begun, so nobody asks how it ended"


async def test_a_copy_that_nobody_has_installed_asks_nobody(khubin, page, monkeypatch):
    monkeypatch.setattr(host.installer, "kind", lambda: "")
    u = updates.Updates(khubin)
    await watched(u)
    u.wish("install")
    u.tell()
    assert not page.asked and not khubin.jobs and khubin.told == [{"possible": False, "state": ""}]


async def test_a_thread_that_hangs_does_not_hold_us_up():
    """A program written as a file, because only its end shows it."""
    script = "import asyncio, time\nfrom khubin.core.updates import in_thread\nasync def main():\n    t = asyncio.create_task(in_thread(time.sleep, 60))\n    await asyncio.sleep(0.1)\n    t.cancel()\nasyncio.run(main())\n"
    done = await asyncio.to_thread(subprocess.run, [sys.executable, "-c", script], cwd=PROJECT, timeout=20)
    assert done.returncode == 0


def test_every_state_has_words():
    assert {f"update_{s}" for s in ("looking", "new", "current", "fetching", "waiting", "installing")} <= set(MORE)


# ---------------------------------------------------------------- the installers, as far as they can be tested everywhere


def test_from_the_source_folder_there_is_nothing_to_replace():
    assert installer_linux.kind() == installer_mac.kind() == installer_win.kind() == "" and host.installer.system() is not None


def test_the_right_file_for_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "khubinw.exe"))
    assert installer_win.kind() == ""
    (tmp_path / "unins000.exe").touch()
    for arm, kind in ((True, "win-arm64"), (False, "win-x64")):
        monkeypatch.setattr(installer_win, "_arm", lambda: arm)
        for program in ("khubinw.exe", "bin/khubin.exe"):
            monkeypatch.setattr(sys, "executable", str(tmp_path / program))
            assert installer_win.kind() == kind


def test_setup_leaves_our_job_or_goes_without(monkeypatch, tmp_path):
    began = []

    def start(command, creationflags, **more):
        began.append(creationflags)
        if creationflags & installer_win.CREATE_BREAKAWAY_FROM_JOB:
            raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(subprocess, "Popen", start)
    installer_win.replace(tmp_path / "Khubin-Setup.exe")
    assert len(began) == 2 and not began[1] & installer_win.CREATE_BREAKAWAY_FROM_JOB


IN_A_JOB = """import ctypes, sys, struct
from pathlib import Path
from khubin.host import installer_win
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.CreateJobObjectW.restype = ctypes.c_void_p
job = ctypes.c_void_p(k.CreateJobObjectW(None, None))
limits = bytearray(144)                                                     # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
struct.pack_into("<I", limits, 16, 0x2000 | (0x800 if sys.argv[2] == "lets go" else 0))        # all of them end with the job; and some may leave it
assert k.SetInformationJobObject(job, 9, (ctypes.c_char * 144).from_buffer(limits), 144), ctypes.get_last_error()
assert k.AssignProcessToJobObject(job, ctypes.c_void_p(-1)), ctypes.get_last_error()
installer_win.SETUP = ("-c", "import time, pathlib, sys; time.sleep(2); pathlib.Path(sys.argv[1]).touch()", sys.argv[1])
installer_win.replace(Path(sys.executable))
"""


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.parametrize("job, lives", [("lets go", True), ("holds", False)])
def test_setup_outlives_us(tmp_path, job, lives):
    done = subprocess.run([sys.executable, "-c", IN_A_JOB, str(tmp_path / "done"), job], cwd=PROJECT, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    threading.Event().wait(5)
    assert (tmp_path / "done").exists() is lives


@pytest.mark.skipif(sys.platform == "win32", reason="needs a shell of Unix")
@pytest.mark.parametrize("new_is_there", [True, False])
def test_the_app_is_exchanged_after_we_have_ended(tmp_path, new_is_there):
    """The script of installer_mac, with a stand-in for `open`."""
    app, stage = tmp_path / "Applications of mine/Khubin.app", tmp_path / "Applications of mine/.Khubin-update-1"
    for folder, version in ((app, "old"), (stage / "Khubin.app", "new")):
        folder.mkdir(parents=True)
        (folder / "version").write_text(version)
    if not new_is_there:
        shutil.rmtree(stage / "Khubin.app")
    opener = tmp_path / "open"
    opener.write_text(f'#!/bin/sh\ncat "$2/version" > "{tmp_path}/opened"\n')
    opener.chmod(0o755)
    we = subprocess.Popen(["sleep", "1"])
    threading.Thread(target=we.wait, daemon=True).start()
    swap = subprocess.Popen(["/bin/sh", "-c", installer_mac.SWAP.replace("/usr/bin/open", str(opener)), "khubin", str(we.pid), str(app), str(stage / "Khubin.app"), str(stage)])
    threading.Event().wait(0.5)
    assert (app / "version").read_text() == "old", "not while we run"
    assert swap.wait(20) == 0
    assert (app / "version").read_text() == (tmp_path / "opened").read_text() == ("new" if new_is_there else "old") and not stage.exists()
