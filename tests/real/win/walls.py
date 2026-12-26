"""Where Windows lets no program through: windows that run as administrator, its own question for a permission, the lock screen.

    python -m tests.real.win.walls out rights uac       from a prompt that runs as administrator, as on GitHub's machines
    python -m tests.real.win.walls out lock             last of all: nobody can unlock it there
"""
from __future__ import annotations

import ctypes as C
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from khubin.driver.win import forward, reach, windows

from .desk import ROOT, Helper, Report, run, until
from .driver import driver, helper, in_front, middle, refused


@contextmanager
def with_ordinary_rights(r: Report, name: str) -> Iterator[Callable[[], bool]]:
    """Runs one of the checks below with the rights that people have: an administrator gets two sets of them at sign-in, and the task scheduler
    starts a program with the smaller one. What is given tells whether it is over."""
    folder = Path(tempfile.gettempdir(), f"khubin-{name}-{os.getpid()}")
    folder.mkdir()                      # not tempfile.mkdtemp: that is only for administrators when an administrator has made it
    start, over, said = folder / "run.py", folder / "over", folder / "said.txt"
    start.write_text(f"""import os, sys
os.environ.update(KHUBIN_REAL_DESKTOP="yes", PYTHONUTF8="1")
os.chdir({str(folder)!r})
sys.path[:0] = {[str(ROOT), *filter(None, sys.path)]!r}
sys.stdout = sys.stderr = open({str(said)!r}, "w", encoding="utf-8", buffering=1)
sys.executable = {sys.executable!r}
from tests.real.win import walls
walls.with_an_answer({name!r}, {str(folder)!r})
""", "utf-8")
    task = f"khubin-{name}-{os.getpid()}"
    schtasks: Callable[..., Any] = lambda *words: subprocess.run(["schtasks", *words], capture_output=True, text=True, errors="replace", timeout=30)
    made = schtasks("/Create", "/F", "/TN", task, "/TR", f'"{Path(sys.executable).with_name("pythonw.exe")}" -X utf8 "{start}"', "/SC", "ONCE", "/ST", "23:59", "/RL", "LIMITED", "/IT")
    r.note("task", (made.stdout + made.stderr + schtasks("/Run", "/TN", task).stdout).strip())
    try:
        yield over.exists
    finally:
        schtasks("/End", "/TN", task)
        schtasks("/Delete", "/F", "/TN", task)
        for line in json.loads(over.read_text("utf-8")) if over.exists() else []:
            r.note(line["what"], line["more"]) if line["good"] is None else r(line["what"], line["good"], line["more"])
        if not over.exists():
            r("it has answered", False, said.read_text("utf-8", "replace")[-3000:] if said.exists() else "nothing")
        for log in folder.glob("*.log"):
            (r.folder / f"{r.name}-{log.name}").write_bytes(log.read_bytes())


def with_an_answer(name: str, folder: str) -> None:
    r = Report(Path(folder), name)
    try:
        ORDINARY[name](r)
    except Exception:
        r("ran to its end", False, traceback.format_exc()[-1500:])
    part = Path(folder, "part")
    part.write_text(json.dumps(r.lines, ensure_ascii=False), "utf-8")
    part.replace(Path(folder, "over"))


# ------------------------------------------------------------------ windows that run as administrator


def rights(r: Report) -> None:
    if reach.our_level() < 0x3000:
        r.note("not tried", "this has to be started as administrator")
        return
    with helper("window", "As administrator", "500x300+40+40") as high, helper("person") as person:
        w = high.said[0]["window"]
        with with_ordinary_rights(r, "low") as over:
            until(lambda: over() or windows.title_of(windows.front()) == "Ordinary", 30)
            for _ in range(3):                          # the person goes on with it, as with the Task Manager
                forward.activate(w)
                time.sleep(4)
                person.ask(do="keys", keys=["Control_L", "Alt_L", "Shift_L", "F11"])
                time.sleep(2)
                if over():
                    break
            until(over, 60)
        r("nothing has reached the window above us", not [m for m in high.said if "pressed" in m or m.get("key") not in (None, "Control_L", "Alt_L", "Shift_L", "F11", "Shift_R")],
          [m for m in high.said if "pressed" in m or "key" in m][:8])


def low(r: Report) -> None:
    """The part of `rights` with ordinary rights."""
    from khubin.driver.win.api import MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    from khubin.driver.win.send import mouse, moved, sender
    r("ordinary rights", reach.our_level() == 0x2000, hex(reach.our_level()))
    with driver(r) as d, helper("window", "Ordinary", "420x360+560+300") as w:
        d.call("hello")
        d.call("hotkey", open="ctrl+alt+shift+f11")
        d.new()
        ordinary = w.said[0]["window"]
        in_front(d, ordinary)
        high = until(lambda: next((h for h in windows.clients() if windows.title_of(h) == "As administrator"), 0), 20)
        until(lambda: windows.active() == high, 20)
        r("a window above us is in front", windows.active() == high and reach.beyond(high), hex(reach.level_of(windows.process_of(high))))
        p, parts = d.look(), w.said[0]["parts"]
        at = lambda name: dict(zip("xy", p.at(*middle(parts[name]))))
        r("its keys", refused(lambda: d.act("key", text="a")) == "out_of_reach")
        r("text for it", refused(lambda: d.act("type", text="abc")) == "out_of_reach")
        r("a click on it", refused(lambda: d.act("click", p.r["frame"], x=p.at(100, 120)[0], y=p.at(100, 120)[1])) == "out_of_reach")
        r("the wheel over it", refused(lambda: d.act("scroll", direction="down", n=2)) == "out_of_reach")
        code = refused(lambda: d.act("click", p.r["frame"], **at("Save")))
        r("a click elsewhere, while it is in front", code == "out_of_reach", code)
        w.said.clear()                                  # is that true, or are we too careful?
        still = windows.active() == high
        sender().send(moved(*middle(parts["Send"])), mouse(MOUSEEVENTF_LEFTDOWN), mouse(MOUSEEVENTF_LEFTUP))
        time.sleep(0.7)
        r.note("a click that is sent all the same reaches an ordinary window", {"it was in front": still, "came": [m for m in w.said if "pressed" in m], "front": windows.title_of(windows.front())})
        r("our shortcut is heard there", d.heard("hotkey", 12) is not None)
        r("a program can be brought forward from there", forward.activate(ordinary), windows.title_of(windows.front()))
        d.new()
        p = d.look()
        r("a click on an ordinary one", not (code := refused(lambda: d.act("click", p.r["frame"], **at("Save")))) and until(lambda: [m for m in w.said if m.get("pressed") == "Save"]), code)
        r("and still none on the other", refused(lambda: d.act("click", p.r["frame"], x=p.at(100, 120)[0], y=p.at(100, 120)[1])) == "out_of_reach")


# ------------------------------------------------------------------ Windows asks for a permission


def uac(r: Report) -> None:
    """GitHub's machines let administrators through without a question. That is a setting, which is made stricter here and put back afterwards."""
    import winreg
    if reach.our_level() < 0x3000:
        r.note("not tried", "this has to be started as administrator")
        return
    place, wish, before = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System", {"ConsentPromptBehaviorAdmin": 2, "PromptOnSecureDesktop": 1}, {}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, place, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        for name, value in wish.items():
            try:
                before[name] = winreg.QueryValueEx(key, name)[0]
            except FileNotFoundError:
                before[name] = None
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)
        close: Callable[[], Any] = lambda: subprocess.run(["taskkill", "/F", "/IM", "consent.exe"], capture_output=True, timeout=20)
        try:
            with with_ordinary_rights(r, "asks") as over:
                until(over, 25)                         # by then it has looked around; whoever closes the question says no
                close()
                until(over, 40)
        finally:
            close()
            for name, value in before.items():
                winreg.DeleteValue(key, name) if value is None else winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, value)


def asks(r: Report) -> None:
    """The part of `uac` with ordinary rights: starts something that needs an administrator."""
    shell = C.WinDLL("shell32")
    shell.ShellExecuteW.argtypes, shell.ShellExecuteW.restype = [C.c_void_p, C.c_wchar_p, C.c_wchar_p, C.c_wchar_p, C.c_wchar_p, C.c_int32], C.c_ssize_t
    with driver(r) as d, helper("window", "Text", "640x360+120+140", "text") as w:
        d.call("hello")
        in_front(d, w.said[0]["window"])
        d.new()
        d.act("type", text="before ")
        asking = threading.Thread(target=lambda: shell.ShellExecuteW(None, "runas", "cmd.exe", "/c exit", None, 0), daemon=True)
        asking.start()
        r("the question of Windows is noticed", until(lambda: reach.locked() == "uac", 15), reach.locked())
        for what, do in (("look", d.look), ("type", lambda: d.act("type", text="x"))):
            try:
                do()
                r(what, False, "was done")
            except Exception as e:
                r(what, getattr(e, "code", "") == "locked" and e.details.get("by") == "uac", repr(e))
        asking.join(40)
        r("it is over", until(lambda: reach.locked() == "", 10), reach.locked())
        in_front(d, w.said[0]["window"])
        d.new()
        code = refused(lambda: d.act("type", text="after"))
        r("and it goes on", not code and until(lambda: w.said[-1].get("text") == "before after", 3), [code, w.said[-1]])


ORDINARY = {"low": low, "asks": asks}


# ------------------------------------------------------------------ the lock screen


def lock(r: Report) -> None:
    with driver(r) as d:
        d.call("hello")
        d.new()
        d.look()
        r.note("asked", C.windll.user32.LockWorkStation())
        seen = until(lambda: reach.locked(), 6)
        r("locked", seen == "lock", {"locked": reach.locked(), "front": windows.class_of(windows.front())})
        time.sleep(1)
        if not reach.locked():
            r.note("this account has no lock to speak of", "it is open again")
            return
        for what, do in (("look", d.look), ("key", lambda: d.act("key", text="a"))):
            try:
                do()
                r(what, False, "was done")
            except Exception as e:
                r(what, getattr(e, "code", "") == "locked" and e.details.get("by") == "lock", repr(e))


if __name__ == "__main__":
    raise SystemExit(run("tests.real.win.walls", {"rights": (rights, 150), "uac": (uac, 120), "lock": (lock, 40)}))
