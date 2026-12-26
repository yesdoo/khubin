"""What the guard has to hear from a real Windows before it can ask: what a file is really called, that a window runs commands, and what is pasted into an old
terminal. Every check goes the whole way: the driver says what is there, and the guard decides.

    python -m tests.real.win.unasked out [names]
"""
from __future__ import annotations

import ctypes as C
import os
import shutil
import subprocess
import time
import winreg
from pathlib import Path

from khubin.core.actions import parse_line
from khubin.core.guard import Ask, Focus, Guard, Spot
from khubin.driver.win import forward, names_com, names_files, system, windows

from .desk import Report, run, until
from .driver import driver, in_front, middle

ADVANCED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"


def comes(before: set[int], title: str = "") -> int:
    return until(lambda: next((h for h in windows.clients() if h not in before and title in windows.title_of(h)), 0), 25)


def spot_of(found: dict) -> Spot:
    """As core/hands.py makes it."""
    return Spot(found.get("name", ""), "", "", found.get("role", ""), bool(found.get("password")), False, found.get("app", ""), found.get("file", ""))


def focus_of(f: dict) -> Focus:
    return Focus(f.get("app", ""), f.get("window", ""), f.get("role", ""), f.get("name", ""), bool(f.get("password")), bool(f.get("editable")), f.get("runs"),
                 f.get("file", ""), f.get("default", ""), bool(f.get("commands")))


def files(r: Report) -> None:
    """Windows shows "invoice.pdf" for invoice.pdf.exe, unless somebody has switched that off; GitHub has."""
    folder, desktop = Path.home() / "Papers for Khubin", Path.home() / "Desktop"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()
    shutil.copy(r"C:\Windows\System32\cmd.exe", folder / "invoice.pdf.exe")
    (folder / "letter.txt").write_text("hello")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, ADVANCED, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "HideFileExt", 0, winreg.REG_DWORD, 1)
    before = set(windows.clients())
    subprocess.Popen(["explorer.exe", str(folder)])
    h = comes(before)
    r("a window of the Explorer", bool(h), windows.title_of(h) if h else "")
    with driver(r) as d:
        d.call("hello")
        d.new()
        in_front(d, h)
        d.act("key", text="ctrl+shift+6")                       # as a list with columns
        time.sleep(2)
        for _ in range(8):                                      # the first reading of a program that has just started takes longer
            p = d.look(elements=True)
            if any("letter" in e["name"] for e in p.r["elements"]):
                break
            time.sleep(1)
        (r.folder / "files.jpg").write_bytes(p.data)
        r.note("things in it", [(e["role"], e["name"]) for e in p.r["elements"]])
        shown = {e["name"]: e for e in p.r["elements"] if e["role"] in ("list item", "row", "cell", "tree item")}
        r("the end of the name is not shown", "invoice.pdf" in shown and "invoice.pdf.exe" not in shown, list(shown))
        e = shown.get("invoice.pdf") or shown.get("invoice.pdf.exe")
        x, y = middle([e[k] for k in "xywh"])
        begun = time.monotonic()
        found = d.call("point", frame=p.r["frame"], x=x, y=y)
        r("the driver knows it", found.get("file") == "invoice.pdf.exe", {**found, "ms": round((time.monotonic() - begun) * 1000)})
        r("so the guard asks", Guard().before_click(parse_line(f'double {x} {y} "invoice.pdf"'), spot_of(found)) == Ask("account", "invoice.pdf.exe"))
        other = shown.get("letter") or shown.get("letter.txt")
        found = d.call("point", frame=p.r["frame"], x=middle([other[k] for k in "xywh"])[0], y=middle([other[k] for k in "xywh"])[1])
        r("and not about a letter", Guard().before_click(parse_line('double 5 5 "letter"'), spot_of(found)) is None and found.get("file") == "letter.txt", found)
        d.act("click", frame=p.r["frame"], x=x, y=y)
        time.sleep(0.5)
        f = d.call("focused")
        r("with the keyboard too", Guard().before_key(parse_line("key enter"), focus_of(f)) == Ask("account", "invoice.pdf.exe"), f)
        d.act("key", text="alt+d")
        time.sleep(0.7)
        f = d.call("focused")
        g, line = Guard(), parse_line(f'type "{str(folder / "invoice.pdf.exe").replace(chr(92), chr(92) * 2)}\\n"')
        r("and in the address bar", isinstance(g.before_type(line, focus_of(f)), Ask), f)
        d.act("key", text="escape")
    names_com.begin()
    took = []
    for _ in range(10):
        names_files._known.clear()
        begun = time.monotonic()
        names_files.real_name(h, "invoice.pdf", begun + 1)
        took.append(round((time.monotonic() - begun) * 1000, 1))
    r("it does not take long, ms", sorted(took)[5] < 60, took)
    shutil.copy(folder / "invoice.pdf.exe", desktop / "photo.jpg.exe")
    progman = C.WinDLL("user32").FindWindowExW(None, None, "Progman", None)
    r("on the desktop", names_files.real_name(progman, "photo.jpg", time.monotonic() + 1) == "photo.jpg.exe", names_files.folders_of(progman))
    (desktop / "photo.jpg.exe").unlink()


def run_box(r: Report) -> None:
    with driver(r) as d:
        d.call("hello")
        d.new()
        d.act("key", text="win+r")
        until(lambda: windows.title_of(windows.front()) == "Run", 8)
        time.sleep(0.5)
        f = d.call("focused")
        (r.folder / "run.jpg").write_bytes(d.look().data)
        r("the window Run says what it is", f.get("commands") is True, {**f, "class": windows.class_of(windows.front())})
        f["window"] = "Ausführen"
        r("so in any language", Guard().before_type(parse_line('type "notepad\\n"'), focus_of(f)) == Ask("command", "notepad"))
        d.act("key", text="escape")
        time.sleep(0.5)
        r("and nothing else is", "commands" not in d.call("focused"))


def pasted(r: Report) -> None:
    """Does an old window of a terminal run what is pasted, before anybody presses Enter? What the guard asks about rests on this."""
    folder = r.folder.resolve()
    for name, command, keys, runs in (("cmd", ["conhost.exe", "cmd.exe"], "ctrl+v", True), ("powershell", ["conhost.exe", "powershell.exe", "-NoProfile"], "ctrl+v", False)):
        mark = folder / f"ran-{name}.txt"
        mark.unlink(missing_ok=True)
        before = set(windows.clients())
        subprocess.Popen(command, cwd=folder, creationflags=0x10)
        h = comes(before)
        time.sleep(3)
        with driver(r, name) as d:
            d.call("hello")
            d.new()
            in_front(d, h)
            put_text(f"echo ran > {mark.name}\r\necho second\r\n")
            f = d.call("focused")
            asks = Guard().before_key(parse_line(f"key {keys}"), focus_of(f))
            d.act("key", text=keys)
            time.sleep(2)
            (r.folder / f"pasted-{name}.jpg").write_bytes(d.look().data)
            ran = mark.exists()
            r(f"{name}: what runs at once is asked about", bool(asks) or not ran, {"asks": repr(asks), "ran": ran, "expected": runs, **f})
            forward.activate(h)
            d.act("key", text="alt+f4")


def put_text(text: str) -> None:
    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $env:WHAT"], env={**os.environ, "WHAT": text}, timeout=30)


CHECKS = {"files": (files, 120), "run_box": (run_box, 60), "pasted": (pasted, 120)}

if __name__ == "__main__":
    system.leave_overview()
    raise SystemExit(run("tests.real.win.unasked", CHECKS))
