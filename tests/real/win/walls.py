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
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from khubin.driver.win import forward, reach, windows
from khubin.driver.win.api import user32

from .desk import ROOT, Report, run, start_as_people_do, until
from .driver import driver, helper, in_front, middle, refused


@contextmanager
def with_ordinary_rights(r: Report, name: str) -> Iterator[Path]:
    """Runs one of the checks below with the rights that people have. The file that is given is there when it is over."""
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
    subprocess.run(["icacls", str(folder), "/grant", "*S-1-5-32-545:(OI)(CI)M", "/Q"], capture_output=True, timeout=20)
    pid = start_as_people_do([str(Path(sys.executable).with_name("pythonw.exe")), "-X", "utf8", str(start)])
    try:
        yield over
    finally:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=20)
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
    for h in windows.clients():
        user32.ShowWindowAsync(h, 6)                    # nothing lies over the windows of this check
    with helper("window", "As administrator", "500x300+40+40") as high, helper("person") as person:
        w = high.said[0]["window"]
        with with_ordinary_rights(r, "low") as over:
            until(over.with_name("ready").exists, 30)
            forward.activate(w)                         # the person goes on with it, as with the Task Manager
            time.sleep(5)
            person.ask(do="keys", keys=["Control_L", "Alt_L", "Shift_L", "F11"])
            time.sleep(4)
            user32.ShowWindowAsync(w, 6)                # and does what the card says: minimises it
            time.sleep(1)
            user32.ShowWindowAsync(w, 4)                # it is there again, but without the keyboard
            until(over.exists, 60)
        got = [m for m in high.said if "pressed" in m or "key" in m]
        r("nothing has reached the window above us", all(m.get("key") in ("Control_L", "Alt_L", "Shift_L", "F11") for m in got), got[:8])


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
        Path("ready").touch()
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
        came = [m for m in w.said if "pressed" in m]
        r("a click that is sent all the same does not reach an ordinary window", still and not came, {"it was in front": still, "came": came})
        r("our shortcut is heard there", d.heard("hotkey", 12) is not None)
        r.note("a program can be brought forward from there", forward.activate(ordinary))
        until(lambda: windows.active() != high, 20)
        in_front(d, ordinary)
        time.sleep(3)
        r("the other one lies behind it", windows.active() == ordinary and windows.is_shown(high))
        d.new()
        p = d.look()
        code = refused(lambda: d.act("click", p.r["frame"], **at("Save")))
        r("a click on an ordinary one", not code and until(lambda: [m for m in w.said if m.get("pressed") == "Save"]), code)
        x, y, wide, tall = windows.visible_rect(high)
        spot = next((s for s in ((x + i, y + j) for j in range(40, tall, 40) for i in range(20, wide, 40)) if windows.top_at(*s) == high), None)
        r("and still none on the other", spot and refused(lambda: d.act("click", p.r["frame"], **dict(zip("xy", p.at(*spot))))) == "out_of_reach", spot)


# ------------------------------------------------------------------ Windows asks for a permission


def uac(r: Report) -> None:
    """GitHub's machines let administrators through without a question. But what a question does can be done without one: another desktop gets the
    screen, the mouse and the keyboard, and ours nothing until it is over."""
    u = C.WinDLL("user32", use_last_error=True)
    u.CreateDesktopW.argtypes, u.CreateDesktopW.restype = [C.c_wchar_p, C.c_void_p, C.c_void_p, C.c_uint32, C.c_uint32, C.c_void_p], C.c_void_p
    u.OpenInputDesktop.restype, u.SwitchDesktop.argtypes = C.c_void_p, [C.c_void_p]
    with driver(r) as d, helper("window", "Text", "640x360+120+140", "text") as w:
        d.call("hello")
        in_front(d, w.said[0]["window"])
        d.new()
        d.act("type", text="before ")
        ours, other = u.OpenInputDesktop(0, 0, 0x01FF), u.CreateDesktopW("Khubin.Test", None, None, 0, 0x01FF, None)
        n = d.begin("act", gen=d.gen, frame=None, speed="slow", a={"verb": "type", "text": "x" * 300, "n": 1, "mods": []})
        time.sleep(0.5)
        r.note("switched", u.SwitchDesktop(other))
        try:
            r("the text that was being typed stops", (code := refused(lambda: d.answer(n, 8))) in ("locked", "blind", "stale", "person"), code)
            r("the question is noticed", until(lambda: reach.locked() == "uac", 5), reach.locked())
            for what, do in (("look", d.look), ("type", lambda: d.act("type", text="x"))):
                try:
                    do()
                    r(what, False, "was done")
                except Exception as e:
                    r(what, getattr(e, "code", "") == "locked" and e.details.get("by") == "uac", repr(e))
        finally:
            r.note("and back", u.SwitchDesktop(ours))
        r("it is over", until(lambda: reach.locked() == "", 10), reach.locked())
        in_front(d, w.said[0]["window"])
        d.new()
        p = d.look()
        r("a picture again", p.pixels.std() > 5)
        r.note("the keyboard is in", [windows.class_of(windows.front()), windows.class_of(windows.focus())])
        code = refused(lambda: d.act("type", text=" after"))
        r("and it goes on", not code and until(lambda: w.said[-1].get("text", "").endswith("x after"), 3), [code, w.said[-1]])


ORDINARY = {"low": low}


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
    raise SystemExit(run("tests.real.win.walls", {"rights": (rights, 150), "uac": (uac, 60), "lock": (lock, 40)}))
