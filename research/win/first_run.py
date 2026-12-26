"""What only a real Windows can answer. Run it in the folder with the other files, on a machine where nobody works:

    python first_run.py [first_run.json] [--electron] [names of experiments]          (Python 3.13 or later, 64 bit; nothing to install)

It starts Notepad, the Explorer, consoles and the browsers it finds, asks them what Tandem will ask, and closes them again. Every
experiment stands alone: one that fails or hangs says so and the others go on, and the file is written after each of them. With
`--electron` it also fetches two versions of Electron with npx and tries those; otherwise nothing goes over the network.

What a machine of GitHub cannot tell, because everything there runs as administrator and on one screen of 100 %: the windows of other
administrators' programs, several screens, and whether Windows asks the person anything.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zlib
from pathlib import Path
from typing import Any, Callable

import apps_win
import com
import login_win
import programs_win
import terminals_win
import toast_win
import uia
import uia_worker
import windows_win
from winapi import INPUT, MOUSEINPUT, kernel32, user32, winmm

out: dict[str, Any] = {}
RESULT = Path(next((a for a in sys.argv[1:] if a.endswith(".json")), "first_run.json"))
LONGEST = 300           # seconds for one experiment
PAGE = """<!doctype html><title>Tandem test page</title><h1>Order</h1>
<label>Name <input id=n value="Somchai"></label><label>Password <input type=password value=hunter2></label>
<label><input type=checkbox checked> I agree</label><div role=checkbox tabindex=0 aria-checked=false>Delete account</div>
<button aria-pressed=true>Bold</button><button role=switch aria-checked=true>Wi-Fi</button><select><option>One<option>Two</select>
<input type=range value=40 aria-label=Volume><a href="#x">A link</a><div role=slider tabindex=0 aria-valuenow=7 aria-label=Zoom>z</div>
<div onclick="1">only a click handler</div><button onclick="document.title='clicked'">ส่งใบเสนอราคา</button><ul>%s</ul>"""
ELECTRON = """const { app, BrowserWindow } = require('electron')
const say = (text) => require('fs').appendFileSync(process.env.PROBE_LOG, text + '\\n')
app.on('accessibility-support-changed', (_, on) => say('changed to ' + on))
app.whenReady().then(() => {
  new BrowserWindow({ width: 900, height: 700 }).loadFile('page.html')
  say('begins with ' + app.accessibilitySupportEnabled)
})
"""


def experiment(f: Callable[[], Any], name: str = "", longest: float = LONGEST) -> None:
    name, begun, box = name or f.__name__, time.perf_counter(), []

    def run() -> None:
        com.begin(com.MULTITHREADED)
        try:
            box.append(f())
        except Exception as e:
            box.append({"failed": repr(e), "where": traceback.format_exc().splitlines()[-6:]})

    t = threading.Thread(target=run, name=name, daemon=True)
    t.start()
    t.join(longest)
    out[name] = box[0] if box else {"failed": f"not finished after {longest} s"}
    RESULT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), "utf-8")
    try:
        print(f"{name}: {time.perf_counter() - begun:.1f} s{' FAILED' if isinstance(out[name], dict) and 'failed' in out[name] else ''}", flush=True)
    except OSError:
        pass                                        # to look into other consoles it had to leave its own; the file has everything


def timed(f: Callable[[], Any], times: int = 15) -> tuple[Any, dict]:
    ms, got = [], None
    for _ in range(times):
        t = time.perf_counter()
        got = f()
        ms.append((time.perf_counter() - t) * 1000)
    return got, {"first": round(ms[0], 1), "median": round(statistics.median(ms), 1), "worst": round(max(ms), 1)}


def comes(before: set[int], seconds: float = 20) -> int:
    """The first new window of a program, 0 when none comes."""
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if new := [h for h in windows_win.clients() if h not in before and windows_win.is_shown(h)]:
            return new[0]
        time.sleep(0.02)
    return 0


def close(h: int) -> None:
    user32.SendMessageTimeoutW(h, 0x0010, 0, 0, 2, 2000, None)      # WM_CLOSE


def send(type_: int, **what: int) -> None:
    one = INPUT(type=type_, mi=MOUSEINPUT(**what))
    user32.SendInput(1, C.byref(one), C.sizeof(INPUT))


def right_click(x: int, y: int) -> None:
    user32.SetCursorPos(x, y)
    send(0, dwFlags=0x8)
    send(0, dwFlags=0x10)


def escape() -> None:
    send(1, dx=0x1B)
    send(1, dx=0x1B, dy=2)


# ------------------------------------------------------------------ the experiments


def machine() -> dict:
    v = sys.getwindowsversion()
    clock = [time.monotonic() for _ in range(2000)]
    u = C.WinDLL("user32")
    u.GetThreadDpiAwarenessContext.restype, u.GetAwarenessFromDpiAwarenessContext.argtypes = C.c_void_p, [C.c_void_p]
    return {"real_pixels": u.GetAwarenessFromDpiAwarenessContext(u.GetThreadDpiAwarenessContext()) == 2, "build": f"{v.major}.{v.minor}.{v.build}", "server": v.product_type != 1, "python": sys.version, "arch": os.environ.get("PROCESSOR_ARCHITECTURE"),
            "screen": (u.GetSystemMetrics(0), u.GetSystemMetrics(1)), "clock_steps_ms": round(1000 * max(b - a for a, b in zip(clock, clock[1:])), 3)}


def windows() -> dict:
    """Is the order front to back, as FindWindowEx promises it? Which visible windows do we leave out, and are we right?"""
    listed, stack, promised, h = set(windows_win.clients()), windows_win.stack(), [], None
    while (h := user32.FindWindowExW(None, h, None, None)) and len(promised) < 9999:
        if user32.IsWindowVisible(h):
            promised.append(h)
    return {"order_as_promised": [h for h in stack if h in promised] == [h for h in promised if h in stack],
            "not_in_our_list": [windows_win.class_of(h) for h in promised if h not in stack],
            "all": [{"title": windows_win.title_of(h)[:60], "class": windows_win.class_of(h), "cloaked": windows_win.cloaked(h), "listed": h in listed,
                     "rect": windows_win.visible_rect(h), "owner": bool(windows_win.owner_of(h))} for h in stack]}


def programs() -> dict:
    all_, ms = timed(lambda: programs_win.programs(fresh=True), 3)
    return {"count": len(all_), "ms": ms, "hidden": [p.name for p in all_.values() if p.hidden][:20],
            "all": [{"id": p.id, "names": p.names, "target": p.target, "arguments": p.arguments[:80]} for p in all_.values()][:250]}


def default_programs() -> dict:
    return {t: programs_win.default_for(t) for t in ("x-scheme-handler/https", "x-scheme-handler/mailto", "text/plain", "application/pdf", "image/png", "inode/directory")}


def start_and_keyboard() -> list:
    """Does a program that we start get the keyboard, and how long does its window take? Once from the list, once more as one more window."""
    found, all_ = [], programs_win.programs()
    for want in ("Notepad", "File Explorer", "Calculator", "Terminal"):
        p = next((p for p in all_.values() if p.english == want and not p.hidden), None)
        if p is None:
            found.append({"program": want, "installed": False})
            continue
        for new in (False, True):
            before, t = set(windows_win.clients()), time.perf_counter()
            windows_win.let_next_come_forward()
            pid = programs_win.start(p, new)
            h = comes(before)
            ms = round((time.perf_counter() - t) * 1000)
            time.sleep(0.5)
            w = windows_win.describe(h) if h else None
            found.append({"program": want, "new": new, "pid_told": pid, "window_ms": ms if h else None, "has_keyboard": bool(h) and windows_win.active() == h,
                          "app": w and w.app, "class": w and w.cls, "id": w and w.app_id, "path": w and w.path,
                          "owner_is": (o := w and programs_win.owner(w.path, w.app_id, all_.values())) and o.id})
            if h and new:
                close(h)
    return found


def asked_by_name() -> dict:
    """The whole way, as the AI asks for it: from a name to a window that has the keyboard."""
    found: dict[str, Any] = {}
    for asked in ("calculator", "เครื่องคิดเลข", "notepad", "new notepad", "cmd", "settings", "file explorer", "browser"):
        begun = time.perf_counter()
        try:
            got = apps_win.launch(asked, at=lambda: 0)
        except apps_win.NoApp as e:
            found[asked] = str(e)
            continue
        until = time.monotonic() + 13
        while got["id"] in apps_win._begun and time.monotonic() < until:
            time.sleep(0.02)
        ms = round((time.perf_counter() - begun) * 1000)
        time.sleep(1)
        w = windows_win.describe(windows_win.active())
        found[asked] = {**got, "ms": ms, "in front afterwards": w and [w.app, w.title, w.cls, w.path]}
    return found


def bring_forward() -> dict:
    """Twenty times the window at the back. Everything of ours stands and falls with this."""
    ok, ms = 0, []
    for _ in range(20):
        shown = [h for h in windows_win.clients() if windows_win.is_shown(h)]
        if len(shown) < 2:
            return {"windows": len(shown)}
        t = time.perf_counter()
        ok += windows_win.activate(shown[-1])
        ms.append((time.perf_counter() - t) * 1000)
    return {"of 20": ok, "median_ms": round(statistics.median(ms), 1), "worst_ms": round(max(ms), 1)}


def menus() -> dict:
    """What does Windows open for a right click, do we find it, and does its window count as the one in front? In a folder (a menu of the new
    kind), in Notepad, and on the title bar of an old console (one of the old kind)."""
    found = {}
    for name, argv, across, down in (("folder", ["explorer.exe", r"C:\Windows"], 0.6, 0.6), ("Notepad", ["notepad.exe"], 0.5, 0.5), ("title bar", ["conhost.exe", "cmd.exe"], 0.5, 0.02)):
        before = set(windows_win.clients())
        subprocess.Popen(argv)
        if not (h := comes(before)):
            found[name] = "no window came"
            continue
        time.sleep(2)
        windows_win.activate(h)
        left, top, width, height = windows_win.visible_rect(h)
        known = set(windows_win.stack())
        right_click(round(left + across * width), round(top + down * height))
        time.sleep(1)
        opened = [{"class": windows_win.class_of(o), "title": windows_win.title_of(o), "rect": windows_win.visible_rect(o), "owner": windows_win.class_of(windows_win.owner_of(o)),
                   "style": hex(user32.GetWindowLongPtrW(o, windows_win.STYLE) & 0xFFFFFFFF), "ex": hex(user32.GetWindowLongPtrW(o, windows_win.EX_STYLE)),
                   "same_process": windows_win.process_of(o) == windows_win.process_of(h)} for o in windows_win.stack() if o not in known]
        worker = uia_worker.Worker()
        items, ms = timed(lambda h=h, worker=worker: worker.snapshot(time.monotonic() + 0.5, h, 60, []), 3)
        found[name] = {"opened": opened, "popups": windows_win.popups(h), "still_in_front": windows_win.active() == h, "ms": ms,
                       "items": [e for e in items if e["role"].startswith("menu")]}
        escape()
        escape()
        close(h)
        time.sleep(0.5)
    return found


def controls(h: int) -> dict:
    """What the AI would get of this window, cold and warm, and how many questions that took."""
    worker = uia_worker.Worker()
    asked: list[int] = []
    walk = worker._walk

    def counted(tops: list, until: float) -> Any:
        r = walk(tops, until)
        asked.append((r.asked, len(r.nodes)))
        return r
    worker._walk = counted
    windows_win.activate(h)
    cold, first = timed(lambda: worker.snapshot(time.monotonic() + 0.14, h, 60, []), 1)
    time.sleep(1.0)
    warm, ms = timed(lambda: worker.snapshot(time.monotonic() + 0.14, h, 60, []))
    slow, unlimited = timed(lambda: worker.snapshot(time.monotonic() + 5, h, 60, []), 2)
    r = windows_win.visible_rect(h)
    _, point = timed(lambda: worker.at(time.monotonic() + 0.08, r[0] + r[2] // 2, r[1] + r[3] // 2, []))
    focus, focused = timed(lambda: worker.focused(time.monotonic() + 0.08, []))
    return {"title": windows_win.title_of(h), "cold": {"found": len(cold), "ms": first["first"]}, "warm": {"found": len(warm), **ms}, "all_the_time": {"found": len(slow), **unlimited},
            "questions, nodes": asked[-1], "point_ms": point, "focus": focus, "focus_ms": focused, "list": slow}


def classic_and_explorer() -> dict:
    return {windows_win.describe(h).app: controls(h) for h in windows_win.clients() if windows_win.is_shown(h)}


def browsers() -> dict:
    """The same page small and huge. Are its controls there at the first look, and when is the page described at all?"""
    folder, found = Path(tempfile.mkdtemp()), {}
    small, huge = folder / "small.html", folder / "huge.html"
    small.write_text(PAGE % "<li>one", "utf-8")
    huge.write_text(PAGE % "".join(f"<li><a href=#{i}>line {i}</a> <button>Star {i}</button>" for i in range(8000)), "utf-8")
    roots = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")]
    for name, rest, options in (("chrome", r"Google\Chrome\Application\chrome.exe", ["--no-first-run", f"--user-data-dir={folder / 'chrome'}"]),
                                ("edge", r"Microsoft\Edge\Application\msedge.exe", ["--no-first-run", f"--user-data-dir={folder / 'edge'}"]),
                                ("firefox", r"Mozilla Firefox\firefox.exe", ["-no-remote", "-profile", str(folder / "firefox")])):
        exe = next((os.path.join(r, rest) for r in roots if r and os.path.exists(os.path.join(r, rest))), "")
        if not exe:
            continue
        (folder / "firefox").mkdir(exist_ok=True)
        for page in (small, huge):
            before = set(windows_win.clients())
            process = subprocess.Popen([exe, *options, page.as_uri()])
            h = comes(before, 40)
            if h:
                time.sleep(3)
                worker, t = uia_worker.Worker(), time.monotonic()
                while time.monotonic() - t < 10 and not any("link" == e["role"] for e in worker.snapshot(time.monotonic() + 0.5, h, 60, [])):
                    time.sleep(0.02)
                found[f"{name} {page.stem}"] = {"page_described_after_ms": round((time.monotonic() - t) * 1000), **controls(h)}
                close(h)
            process.kill() if process.poll() is None else None
            subprocess.run(["taskkill", "/f", "/im", os.path.basename(exe)], capture_output=True)
            time.sleep(1)
    return found


def electron() -> dict:
    """Does reading such a program leave it as it is? VS Code changes its editor when `accessibilitySupportEnabled` becomes true. Then the same
    once more after what we must not do, to see that it would: asking for its text."""
    folder, found = Path(tempfile.mkdtemp()), {}
    (folder / "package.json").write_text('{"name": "probe", "main": "main.js"}')
    (folder / "main.js").write_text(ELECTRON)
    (folder / "page.html").write_text(PAGE % "<li>one", "utf-8")
    for version in ("38.8.6", "43.10.1"):                           # the last without and one with UI Automation of its own
        log, before = folder / f"{version}.txt", set(windows_win.clients())
        process = subprocess.Popen([shutil.which("npx") or "npx", "--yes", f"electron@{version}", str(folder)], env={**os.environ, "PROBE_LOG": str(log)})
        if not (h := comes(before, 180)):
            found[version] = "no window came"
            continue
        time.sleep(3)
        read = controls(h)
        time.sleep(2)
        after_us, worker = log.read_text().splitlines(), uia_worker.Worker()
        pages = worker._walk([uia_worker.Top(h, windows_win.visible_rect(h), 1.0)], time.monotonic() + 2).pages
        try:
            text = uia.visible_text(pages[0].ref)[:80] if pages else "no page"
        except OSError as e:
            text = repr(e)
        time.sleep(2)
        found[version] = {"said_after_our_reading": after_us, "said_after_asking_for_text": log.read_text().splitlines()[len(after_us):], "text": text, **read}
        subprocess.run(["taskkill", "/f", "/t", "/pid", str(process.pid)], capture_output=True)
    return found


def which_view() -> dict:
    """Does a search for children stay in the control view when any element will do? Both numbers the same: no, or there is nothing to leave out."""
    client = uia.Client()
    raw = client.request(uia.SHAPE)
    raw.put_TreeFilter(client.uia.get_RawViewCondition())
    counts = {}
    for h in windows_win.clients()[:4]:
        top = client.window(h)
        counts[windows_win.title_of(h)[:40]] = [len(client.children(top)), len(client.children(top, raw))]
    return counts


def terminals() -> dict:
    found = {}
    for name, argv, runs in (("cmd in the old window", ["conhost.exe", "cmd.exe"], ""), ("PowerShell in the old window", ["conhost.exe", "powershell.exe", "-NoLogo"], ""),
                             ("python below cmd", ["conhost.exe", "cmd.exe", "/k", sys.executable, "-q"], "python"),
                             ("a script that asks", ["conhost.exe", "cmd.exe", "/k", "set /p x=Delete everything (y/n)?"], None),
                             ("cmd in Windows Terminal", ["wt.exe", "-w", "new", "cmd.exe"], ""), ("two tabs", ["wt.exe", "-w", "new", "cmd.exe", ";", "nt", "cmd.exe", "/k", "title second"], "")):
        before = set(windows_win.clients())
        try:
            subprocess.Popen(argv)
        except OSError as e:
            found[name] = repr(e)
            continue
        if not (h := comes(before)):
            found[name] = "no window came"
            continue
        time.sleep(2)
        windows_win.activate(h)
        worker = uia_worker.Worker()
        got, ms = timed(lambda h=h, worker=worker: worker.runs(time.monotonic() + 1, h), 5)
        focus = worker.focused(time.monotonic() + 1, [])
        found[name] = {"class": windows_win.class_of(h), "shells": [os.path.basename(programs_win.path_of(p)) for p in terminals_win.shells_of(h)], "runs": got, "expected": runs,
                       "ms": ms, "focus": focus}
        close(h)
        time.sleep(0.5)
    return found


def a_program_that_hangs() -> dict:
    code = "import tkinter as t, time; w = t.Tk(); w.title('hangs'); w.geometry('400x300+50+50'); t.Button(w, text='x').pack(); w.update(); time.sleep(25)"
    before = set(windows_win.clients())
    process = subprocess.Popen([sys.executable, "-c", code])
    if not (h := comes(before)):
        return {"failed": "no window came"}
    worker = uia_worker.Worker()
    seconds = {}
    for wait in (0.5, 7):
        time.sleep(wait)
        t = time.perf_counter()
        found = worker.snapshot(time.monotonic() + 0.14, h, 60, [])
        seconds[f"after {wait} s"] = {"found": len(found), "ms": round((time.perf_counter() - t) * 1000), "windows_says_it_hangs": windows_win.hangs(h)}
    t = time.perf_counter()
    came = windows_win.activate(h, 0.5)
    seconds["activate"] = {"done": came, "ms": round((time.perf_counter() - t) * 1000)}
    process.kill()
    return seconds


def store_names_in_other_languages() -> dict:
    """Can the names of store programs be had in English on a Thai Windows? With the languages of the thread set, does the list change?"""
    names = {}
    for language in ("", "en-US", "th-TH"):
        def read(language: str = language) -> dict:
            if language:
                kernel32.SetThreadPreferredUILanguages(8, C.create_unicode_buffer(language + "\0"), None)
            return {p.id: p.name for p in programs_win._read().values() if p.packaged}
        names[language or "as it is"] = dict(list(programs_win.in_apartment(read).items())[:12])
    return names


def picture() -> bytes:
    """A blue square as a .png."""
    def part(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = (b"\0" + b"\x20\x60\xd0" * 64) * 64
    return b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b"")


def notification() -> dict:
    icon = Path(tempfile.gettempdir(), "tandem.png")
    icon.write_bytes(picture())
    toast_win.register("Tandem", str(icon))
    return {"shown": toast_win.show("Tandem", "ทดสอบ: a notification without a package"), "look": "is it on the screen, with name and icon, and in the list of notifications?"}


def login() -> dict:
    login_win.switch(True, r"C:\Program Files\Tandem Test\Tandem.exe")
    on = login_win.is_on()
    login_win.switch(False)
    return {"on": on, "off": not login_win.is_on()}


if __name__ == "__main__":
    windows_win.real_pixels()
    winmm.timeBeginPeriod(1)
    com.begin(com.MULTITHREADED)
    all_ = [machine, windows, programs, default_programs, start_and_keyboard, asked_by_name, bring_forward, which_view, classic_and_explorer, menus, terminals, browsers,
            a_program_that_hangs, store_names_in_other_languages, notification, login]
    wanted = {a for a in sys.argv[1:] if a.isidentifier()}
    for f in [*all_, *([electron] if "--electron" in sys.argv else [])]:
        if not wanted or f.__name__ in wanted:
            experiment(f, longest=1200 if f is electron else LONGEST)           # npx has to fetch some hundred megabytes
    experiment(windows, "windows_at_the_end")
    os._exit(any(isinstance(r, dict) and "failed" in r for r in out.values()))        # a thread may still hang in a program
