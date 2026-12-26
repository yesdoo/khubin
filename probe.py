"""The first run on a real Mac: tries out what could not be tried on Linux, and writes down what it sees.

    python3 -m venv venv
    venv/bin/pip install pyobjc-framework-ApplicationServices==13.1 pyobjc-framework-Quartz==13.1 pyobjc-framework-Cocoa==13.1 \
        pyobjc-framework-ServiceManagement==13.1 pyobjc-framework-UserNotifications==13.1 pyobjc-framework-UniformTypeIdentifiers==13.1
    KHUBIN=<folder of the project> venv/bin/python probe.py [--out result.json] [names of experiments]

It opens and closes programs, moves the front window and presses some keys. On GitHub's machines it just does that; on a Mac
that somebody works on it wants to be told --yes. Each experiment runs in a process of its own with a limit of its own: a mistake
in a call to macOS can end the whole process, or never come back, and the next one begins all the same. The trees of real
programs go to files of their own (trees/*.json), so that they can be replayed in the tests.
"""
from __future__ import annotations

import argparse
import faulthandler
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), *filter(None, [os.environ.get("KHUBIN")])]
EXPERIMENTS: dict[str, Callable[[], Any]] = {}
TREES = Path("trees")
LIMIT = 110                     # seconds for one experiment
# Without these the first thing to see is a page that welcomes the person. Firefox has no such words.
NO_WELCOME = {id_: ("--args", "--no-first-run", "--no-default-browser-check") for id_ in ("com.google.Chrome", "com.microsoft.edgemac")}
KEYS = {"space": 49, "escape": 53, "return": 36, "t": 17, "n": 45, "s": 1, "w": 13, "q": 12}
SHIFT, CONTROL, OPTION, COMMAND = 1 << 17, 1 << 18, 1 << 19, 1 << 20
PROGRAMS = ("com.apple.finder", "com.apple.TextEdit", "com.apple.calculator", "com.apple.systempreferences", "com.apple.Safari", "com.google.Chrome",
            "com.microsoft.edgemac", "org.mozilla.firefox", "com.microsoft.VSCode")
BROWSERS = ("com.apple.Safari", "com.google.Chrome", "com.microsoft.edgemac", "org.mozilla.firefox")
ON_THE_PAGE = {"Your name", "Password", "Search box", "Send it", "Painted button", "Link to the end", "Agree", "Red", "Blue", "Dark mode", "Colour", "Notes", "Rich text",
               "First tab", "Second tab", "Volume", "Count", "Field in a table", "Button in the frame", "Not now"}


def experiment(f: Callable[[], Any]) -> Callable[[], Any]:
    EXPERIMENTS[f.__name__.removeprefix("try_")] = f
    return f


# ------------------------------------------------------------------ small things


def ms(began: float) -> float:
    return round((time.perf_counter() - began) * 1000, 2)


def spread(times: list[float]) -> dict:
    s = sorted(times)
    return {"n": len(s), "median": round(statistics.median(s), 3), "p95": round(s[int(len(s) * 0.95) - 1], 3), "max": round(s[-1], 3)}


def until(ready: Callable[[], Any], seconds: float) -> float | None:
    """How many milliseconds it took, None when it did not come."""
    began = time.perf_counter()
    while time.perf_counter() - began < seconds:
        if ready():
            return ms(began)
        time.sleep(0.02)
    return None


def press(key: str, flags: int = 0) -> None:
    import Quartz
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(None, KEYS[key], down)
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.03)


def opened(id_: str, *more: str) -> int:
    """The process of a program with a window on the screen; it is started when it does not run. 0 when it is not there."""
    from mac import windows
    if subprocess.run(["/usr/bin/open", "-b", id_, *more, *NO_WELCOME.get(id_, ())], capture_output=True).returncode:
        return 0                                # it is not installed
    until(lambda: any(w.app_id == id_ for w in windows.windows()), 20)
    time.sleep(1.0)
    return next((w.pid for w in windows.windows() if w.app_id == id_), 0)


def its_window(pid: int) -> Any:
    from mac import windows
    return windows.main_of(windows.on_screen(), pid)


# ------------------------------------------------------------------ experiments


@experiment
def try_system() -> dict:
    import objc
    said = subprocess.run(["/usr/bin/sw_vers"], capture_output=True, text=True).stdout
    from mac import windows
    return {"macos": " ".join(line.split(":")[1].strip() for line in said.splitlines()), "machine": platform.machine(), "python": sys.version.split()[0],
            "pyobjc": objc.__version__, "screens": windows.screens()}


@experiment
def try_permissions() -> dict:
    """Compare the same question here and in a new process ("fresh" has to be true, else the new process did not answer), and who macOS
    holds responsible for us: that is whose permission counts."""
    import Quartz
    from mac import permission, processes, skylight
    return {"here": permission.scope_here(), "in a new process": permission.fresh(), "screen": Quartz.CGPreflightScreenCaptureAccess(),
            "post": Quartz.CGPreflightPostEventAccess(), "listen": Quartz.CGPreflightListenEventAccess(),
            "this is": processes.path(os.getpid()), "responsible is": processes.path(skylight.works_for(os.getpid()))}


@experiment
def try_list() -> dict:
    """What the list of windows costs, and whether it tells titles."""
    import Quartz
    from mac import windows
    raw = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, 0)
    times, plain = [], []
    for _ in range(200):
        began = time.perf_counter()
        windows.on_screen()
        times.append(ms(began))
        began = time.perf_counter()
        Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, 0)
        plain.append(ms(began))
    return {"with_our_code": spread(times), "macos_alone": spread(plain), "windows": [
        {"layer": int(w["kCGWindowLayer"]), "pid": int(w["kCGWindowOwnerPID"]), "owner": str(w.get("kCGWindowOwnerName")), "title": w.get("kCGWindowName") and str(w["kCGWindowName"]),
         "at": [round(float(w["kCGWindowBounds"][k])) for k in ("X", "Y", "Width", "Height")], "alpha": float(w.get("kCGWindowAlpha", 1))} for w in raw]}


@experiment
def try_front() -> dict:
    """Five ways to ask for the program in front, also while Spotlight has the keyboard. This process has no run loop, as the readers."""
    from AppKit import NSWorkspace
    from mac import ax_api as ax
    from mac import skylight, windows
    ax.patience(1)

    def one(library: str, name: str, result: Any) -> int:
        psn, call = skylight.Psn(), skylight._function(library, name, result, skylight.C.POINTER(skylight.Psn))
        return skylight._pid(psn) if call and call(skylight.C.byref(psn)) == 0 else 0

    def ways() -> dict:
        try:
            el = ax.get(ax.everything(), "AXFocusedApplication")
        except ax.NoAnswer:
            el = None
        app = NSWorkspace.sharedWorkspace().frontmostApplication()
        found = {"_SLPSGetFrontProcess": one(skylight.SKYLIGHT, "_SLPSGetFrontProcess", skylight.C.c_int32),
                 "GetFrontProcess": one(skylight.SERVICES, "GetFrontProcess", skylight.C.c_int16),
                 "SLPSGetKeyFocusProcess": skylight.key_pid(), "NSWorkspace": app.processIdentifier() if app else 0,
                 "AXFocusedApplication": ax.pid_of(el) if el is not None else 0}
        return {way: f"{pid} {windows.program(pid)[1] if pid else ''}" for way, pid in found.items()}
    out = {}
    for id_ in ("com.apple.TextEdit", "com.apple.calculator"):
        opened(id_)
        out[id_] = ways()
    press("space", COMMAND)
    time.sleep(1.5)
    out["Spotlight is open"] = ways()
    press("escape")
    press("escape")
    return out


@experiment
def try_activate() -> dict:
    """Each way to bring a certain window to the front, one by one, from this process in the background."""
    from mac import ax_api as ax
    from mac import skylight, windows
    ax.patience(1)
    text, calculator = opened("com.apple.TextEdit"), opened("com.apple.calculator")
    if len([w for w in windows.windows() if w.pid == text]) < 2:
        opened("com.apple.TextEdit")
        press("n", COMMAND)
        press("n", COMMAND)
        time.sleep(1)
    subprocess.run(["/usr/bin/open", "-b", "com.apple.calculator"])
    time.sleep(1)
    theirs = [w.xid for w in windows.windows() if w.pid == text]
    if not theirs:
        return {"error": "no window of TextEdit"}

    def frontmost(pid: int, xid: int) -> None:
        ax.put(ax.app(pid), "AXFrontmost", True)

    def carbon(pid: int, xid: int) -> None:
        import HIServices as HI
        err, psn = HI.GetProcessForPID(pid, None)
        HI.SetFrontProcessWithOptions(psn, HI.kSetFrontProcessFrontWindowOnly)
    ways = {"AXRaise and AXMain": lambda p, x: windows._raise(p, x), "AXFrontmost": frontmost, "both": windows._through_accessibility, "activateWithOptions": windows._through_appkit,
            "SetFrontProcessWithOptions": carbon, "SkyLight": skylight.to_front, "open -b": lambda p, x: subprocess.run(["/usr/bin/open", "-b", "com.apple.TextEdit"]),
            "all of them, as windows.activate does it": lambda p, x: windows.activate(x)}
    out = {}
    for name, way in ways.items():
        tries = []
        for n in range(4):
            subprocess.run(["/usr/bin/open", "-b", "com.apple.calculator"])
            until(lambda: windows.front_pid() == calculator, 3)
            time.sleep(0.4)
            xid = theirs[-1 if n % 2 else 0]
            try:
                way(text, xid)
            except Exception as e:
                tries.append(repr(e))
                continue
            in_front = until(lambda: windows.front_pid() == text, 1.5)
            time.sleep(0.2)
            tries.append({"program in front after ms": in_front, "right window on top": windows.is_front(xid, text)})
        out[name] = tries
    return out


@experiment
def try_hit() -> dict:
    """Which window is at a point? Four ways, over the whole screen."""
    from AppKit import NSApplication, NSScreen, NSWindow
    from mac import ax_api as ax
    from mac import skylight, windows
    NSApplication.sharedApplication()
    ax.patience(1)
    shown = windows.on_screen()
    _, _, w, h = windows.screens()[0]
    height = NSScreen.screens()[0].frame().size.height
    rows, agree, times = [], 0, []
    for i in range(12):
        for j in range(9):
            x, y = (i + 0.5) * w / 12, (j + 0.5) * h / 9
            began = time.perf_counter()
            sky = skylight.window_at(x, y)
            times.append(ms(began))
            public = NSWindow.windowNumberAtPoint_belowWindowWithWindowNumber_((x, height - y), 0)
            try:
                el = ax.at(ax.everything(), x, y)
            except (ax.NoAnswer, ax.NotAllowed):
                el = None
            found = {"SkyLight": sky[0] if sky else None, "NSWindow": int(public), "list": windows.first_at(shown, x, y)}
            pids = {"SkyLight": sky[1] if sky else None, "accessibility": ax.pid_of(el) if el is not None else None}
            agree += len(set(found.values())) == 1 and pids["SkyLight"] == pids["accessibility"]
            if len(set(found.values())) > 1 or pids["SkyLight"] != pids["accessibility"]:
                rows.append({"at": [round(x), round(y)], **found, "pids": pids})
    return {"points": 108, "all agree": agree, "SkyLight ms": spread(times), "where they differ": rows[:40]}


def dump(ax: Any, el: Any, clip_children: int = 60, most: int = 500) -> list[dict]:
    """A tree as it is, for replaying it on Linux (tests/replay.py). What texts and fields say is only written down on a machine of
    GitHub's: on any other Mac it is somebody's own."""
    from mac.ax_roles import HAVE_MENUS
    names = ("AXRole", "AXSubrole", "AXPosition", "AXSize", "AXTitle", "AXDescription", "AXEnabled", "AXFocused", "AXSelected", "AXIdentifier", "AXHelp", "AXPlaceholderValue")
    out, todo = [], [(el, -1, 0)]
    while todo and len(out) < most:
        el, up, depth = todo.pop(0)
        try:
            said = ax.several(el, names)
        except (ax.NoAnswer, ax.NotAllowed):
            continue
        me, role = len(out), said.get("AXRole")
        if os.environ.get("GITHUB_ACTIONS") and role in ("AXStaticText", "AXHeading", "AXTextField", "AXPopUpButton", "AXCheckBox", "AXRadioButton") \
                and said.get("AXSubrole") != "AXSecureTextField":
            try:
                value = ax.get(el, "AXValue")
                said.update({"AXValue": value[:200]} if isinstance(value, str) else {"AXValue": value} if isinstance(value, (int, float)) else {})
            except (ax.NoAnswer, ax.NotAllowed):
                pass
        out.append({"up": up, "depth": depth, **{k: v if isinstance(v, (str, int, float, bool)) else list(v) if isinstance(v, tuple) else str(v)[:80] for k, v in said.items()}})
        if role in HAVE_MENUS:                  # what is in a closed menu must not be asked
            continue
        for name in ("AXVisibleRows", "AXChildren") if role in ("AXTable", "AXOutline") else ("AXChildren",):
            try:
                kids = ax.some(el, name, 0, clip_children)
            except (ax.NoAnswer, ax.NotAllowed):
                kids = []
            if kids:
                todo += [(k, me, depth + 1) for k in kids]
                break
    return out


@experiment
def try_trees() -> dict:
    """What the reading of real windows costs, and what comes out."""
    from mac import ax_api as ax
    from mac import known, windows
    from mac.ax_tree import Clock, Reader
    TREES.mkdir(exist_ok=True)
    out = {}
    for id_ in PROGRAMS:
        more = [(HERE / "page.html").as_uri()] if id_ in BROWSERS else []
        if not (pid := opened(id_, *more)):
            out[id_] = "is not installed, or shows no window"
            continue
        front = its_window(pid)
        _, name, folder = windows.program(pid)
        ax.patience(1)
        runs = []
        for budget in (0.130, 0.130, 0.130, 3.0, 3.0):
            r = Reader(ax, Clock(time.monotonic() + budget), known.sort_of(id_, folder))
            began = time.perf_counter()
            app = ax.app(pid)
            window = ax.window(app, front.number)
            found = r.snapshot(app, window, [], [], windows.screens()[0], 60)
            took = ms(began)
            runs.append({"budget": budget, "ms": took, "questions": r.asked, "ms each": round(took / max(1, r.asked), 3), "things": len(found),
                         "with a name": sum(bool(e["name"]) for e in found), "silent": r.silent, "window found": window is not None})
            time.sleep(0.2)
        single = []
        for _ in range(50):
            began = time.perf_counter()
            ax.several(ax.app(pid), ("AXRole", "AXTitle"))
            single.append(ms(began))
        (TREES / f"{id_}.json").write_text(json.dumps(dump(ax, window if window is not None else ax.app(pid)), ensure_ascii=False, indent=0))
        out[name] = {"runs": runs, "one small question ms": spread(single), "elements": [f"{e['role']}: {e['name']} [{e['state']}] {e['x']},{e['y']} {e['w']}x{e['h']}" for e in found[:40]]}
    return out


@experiment
def try_web() -> dict:
    """How long a browser needs after it has been asked for its role, and what a search on a page finds."""
    from mac import ax_api as ax
    from mac import known, windows
    from mac.ax_roles import HAVE_MENUS, ON_PAGES
    from mac.ax_tree import Clock, Reader
    out = {}
    for id_ in BROWSERS:
        if not (pid := opened(id_, (HERE / "page.html").as_uri())):
            out[id_] = "is not installed, or shows no window"
            continue
        time.sleep(2)
        ax.patience(1)
        app, sort = ax.app(pid), known.sort_of(id_, "")
        page: list[Any] = []

        def there() -> bool:
            """Is there a page with something on it?"""
            try:
                ax.get(app, "AXRole")
                window, todo = ax.get(app, "AXFocusedWindow"), []
                todo = [window] if window is not None else []
                for _ in range(400):
                    if not todo:
                        return False
                    el = todo.pop(0)
                    role = ax.get(el, "AXRole")
                    if role == "AXWebArea":
                        page[:] = [el]
                        return bool(ax.search(el, ("AXButtonSearchKey",), 1) or ax.some(el, "AXChildren", 0, 1))
                    if role not in HAVE_MENUS:
                        todo += ax.some(el, "AXChildren", 0, 40) or []
            except (ax.NoAnswer, ax.NotAllowed):
                pass
            return False
        ready = until(there, 10)
        result: dict[str, Any] = {"page is there after ms": ready}
        if ready is not None:
            for keys in (ON_PAGES, ("AXControlSearchKey",), ("AXLinkSearchKey",), ("AXFrameSearchKey",), ("AXKeyboardFocusableSearchKey",)):
                began = time.perf_counter()
                found = ax.search(page[0], keys, 200)
                took = ms(began)
                names = [ax.several(el, ("AXRole", "AXSubrole", "AXTitle", "AXDescription")) for el in found or ()]
                result["+".join(k.removeprefix("AX").removesuffix("SearchKey") for k in keys)] = {
                    "ms": took, "found": None if found is None else [f"{n.get('AXRole')}/{n.get('AXSubrole', '')}: {n.get('AXTitle') or n.get('AXDescription') or ''}" for n in names]}
            r = Reader(ax, Clock(time.monotonic() + 3), sort)
            front = its_window(pid)
            elements = r.snapshot(app, ax.window(app, front.number), [], [], windows.screens()[0], 100)
            got = {e["name"] for e in elements}
            result["missing"] = sorted(ON_THE_PAGE - got)
            result["must not be there"] = sorted({"Far below"} & got)
            result["password"] = [e for e in elements if e["role"] == "password field"]
            first = next((e for e in elements if e["name"] == "Send it"), None)
            if first:
                x, y, answers = first["x"] + first["w"] / 2, first["y"] + first["h"] / 2, []
                for wait in (0, 0.008, 0.05):
                    time.sleep(wait)
                    answers.append(Reader(ax, Clock(time.monotonic() + 1), sort).at(app, x, y))
                result["at the button"] = answers
        out[id_] = result
    return out


@experiment
def try_menus() -> dict:
    """An open menu in the list of windows and in the tree, and a question that hangs on its window."""
    from mac import ax_api as ax
    from mac import ax_worker, windows
    from mac.ax_tree import Clock
    pid = opened("com.apple.TextEdit")
    ax.patience(1)
    app, out = ax.app(pid), {}
    worker = ax_worker.Worker(True, lambda: False)

    def service() -> list[dict]:
        """The windows of the part of macOS that draws Open and Save, from the full list: is it said that they are on the screen?"""
        import Quartz
        from mac import processes, skylight
        found = [w for w in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionAll, 0) if windows.PANELS in processes.path(int(w["kCGWindowOwnerPID"]))]
        return [{"number": int(w["kCGWindowNumber"]), "layer": int(w["kCGWindowLayer"]), "on screen": bool(w.get("kCGWindowIsOnscreen")), "title": str(w.get("kCGWindowName") or ""),
                 "at": [round(float(w["kCGWindowBounds"][k])) for k in ("X", "Y", "Width", "Height")], "works for": skylight.works_for(int(w["kCGWindowOwnerPID"])), "program": pid} for w in found]

    def seen(front: Any) -> dict:
        shown = windows.on_screen()
        return {"windows": [s._asdict() for s in shown if s.pid == pid or s.layer in (3, 8, 101)], "of the service for Open and Save": service(),
                "elements": [f"{e['role']}: {e['name']}" for e in worker.snapshot(Clock(time.monotonic() + 2), front.number, 60, [])][:30]}
    front = its_window(pid)
    if front is None:
        press("n", COMMAND)
        time.sleep(1)
        front = its_window(pid)
    bar = ax.some(ax.get(app, "AXMenuBar"), "AXChildren", 0, 20)
    ax.act(bar[2], "AXPress")                   # Apple, TextEdit, File
    time.sleep(0.6)
    out["the menu File is open"] = seen(front)
    ax.act(bar[2], "AXCancel")
    press("escape")
    time.sleep(0.4)
    area = ax.get(app, "AXFocusedUIElement")
    if area is not None:
        ax.put(area, "AXValue", "Only for a test")
    press("s", COMMAND)
    time.sleep(1.5)
    out["the question where to save is open"] = seen(front)
    press("escape")
    time.sleep(0.5)
    window = ax.window(app, front.number)
    ax.put(window, "AXMinimized", True)
    time.sleep(1.5)
    out["minimised"] = {"on the screen": windows.is_shown(front.number), "in the full list": windows._owner(front.number) == pid}
    out["minimised"]["comes back"] = windows.activate(front.number, 2)
    return out


@experiment
def try_programs() -> dict:
    """Which programs are found, how long that takes, and what they are called in Thai."""
    from mac import apps, apps_files, processes
    began = time.perf_counter()
    found = apps_files.programs()
    first = ms(began)
    began = time.perf_counter()
    apps_files.programs()
    again = ms(began)
    chosen = {}
    for type_ in ("x-scheme-handler/https", "x-scheme-handler/mailto", "text/plain", "application/pdf", "image/png"):
        try:
            chosen[type_] = apps.default_for(type_)
        except Exception as e:
            chosen[type_] = repr(e)
    os.environ["KHUBIN_PROBE_MARK"] = "1"
    subprocess.run(["/usr/bin/killall", "Calculator"], capture_output=True)
    time.sleep(1)
    pid = opened("com.apple.calculator")
    raw = processes._sysctl(1, 49, pid, room=1 << 20) or b""
    return {"number": len(found), "ms": first, "ms again": again, "names": {p.id: list(p.names) for p in found.values()}, "browsers": [p.id for p in found.values() if "WebBrowser" in p.categories],
            "default": chosen, "open hands our environment on": b"KHUBIN_PROBE_MARK" in raw}


@experiment
def try_new_window() -> dict:
    from mac import apps, apps_files, windows
    out = {}
    for id_ in ("com.google.Chrome", "com.microsoft.edgemac", "org.mozilla.firefox"):
        p = apps_files.programs().get(id_)
        if p is None or not opened(id_):
            continue
        count = lambda: len([w for w in windows.windows() if w.app_id == id_])
        before = count()
        apps._open(apps._order(p, (), True))
        out[id_] = {"windows before": before, "one more after ms": until(lambda: count() > before, 10)}
    return out


@experiment
def try_terminal() -> dict:
    """Is it seen what runs in Terminal, with one tab and with two?"""
    from mac import processes, terminals
    pid, id_ = opened("com.apple.Terminal"), "com.apple.Terminal"
    time.sleep(3)
    began = time.perf_counter()
    all_ = processes.every()
    out: dict[str, Any] = {"processes": len(all_), "ms": ms(began), "at the prompt": terminals.in_front(pid, id_), "may control it": terminals.may_control(id_)}
    out["its processes"] = [f"{q} {p}" for q, p in all_.items() if p.tty != -1]
    for key in ("s", "space", "s"):             # an unknown command: the shell answers at once
        press(key)
    out["with something typed"] = terminals.in_front(pid, id_)
    press("return")
    press("t", COMMAND)
    time.sleep(3)
    found = processes.every()
    devices = terminals.devices_of(found, pid)
    out["with two tabs"] = {"devices": sorted(devices), "in front": terminals.in_front(pid, id_), "told by Terminal": terminals.device_in_front(id_)}
    press("s")
    time.sleep(0.3)
    out["with two tabs"]["typed into last"] = terminals.newest(devices)
    return out


@experiment
def try_finished_program() -> dict:
    """Only means something when Khubin's own program file runs this: login and messages need its bundle."""
    from Foundation import NSBundle
    from mac import login, notify
    path = str(NSBundle.mainBundle().bundlePath())
    if not login._bundle():
        return {"bundle": path, "id": str(NSBundle.mainBundle().bundleIdentifier()), "note": "this is not the finished program: nothing to try"}
    out: dict[str, Any] = {"bundle": path, "login before": login.is_on(), "status": login._service().status()}
    try:
        login.switch(True)
        out["login on"], out["status then"] = login.is_on(), login._service().status()
        login.switch(False)
        out["login off"] = not login.is_on()
    except ValueError as e:
        out["login"] = str(e)
    answers: list[bool] = []
    notify.ready(answers.append)
    from Foundation import NSDate, NSRunLoop
    end = time.monotonic() + 8
    while not answers and time.monotonic() < end:
        NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.1))
    out["messages allowed"], out["message shown"] = answers, notify.show("Khubin", "Only a test")
    return out


def alone(name: str, out: Path) -> Any:
    """One experiment in a process of its own. What it has found, or how it ended."""
    part = out.with_name(f"{out.stem}.{name}.json")
    part.unlink(missing_ok=True)
    try:
        done = subprocess.run([sys.executable, str(Path(__file__).resolve()), name, "--here", "--yes", "--out", str(part)], stdin=subprocess.DEVNULL, timeout=LIMIT)
        end = f"ended with {done.returncode}"
    except subprocess.TimeoutExpired:
        end = f"did not come to an end within {LIMIT} s"
    try:
        return json.loads(part.read_text())[name]
    except (OSError, ValueError, KeyError):
        return {"failed": end}
    finally:
        part.unlink(missing_ok=True)


def main() -> int:
    args = argparse.ArgumentParser()
    args.add_argument("experiments", nargs="*", metavar="experiment", help=", ".join(EXPERIMENTS))
    args.add_argument("--out", default="probe.json")
    args.add_argument("--yes", action="store_true", help="this Mac may be used for it")
    args.add_argument("--here", action="store_true", help="in this process and not each in its own")
    a = args.parse_args()
    if not a.yes and not os.environ.get("GITHUB_ACTIONS"):
        print("This opens programs, presses keys and moves windows. Say --yes when this Mac may be used for that.", file=sys.stderr)
        return 2
    if a.here:
        faulthandler.enable()
        faulthandler.dump_traceback_later(LIMIT - 10)           # where it hangs, before it is ended
    results: dict[str, Any] = {}
    for name in a.experiments or EXPERIMENTS:
        began = time.perf_counter()
        try:
            results[name] = EXPERIMENTS[name]() if a.here else alone(name, Path(a.out))
        except Exception as e:
            results[name] = {"failed": repr(e), "where": traceback.format_exc()[-1500:]}
        print(f"{name}: {ms(began) / 1000:.1f} s {'FAILED ' + results[name]['failed'] if isinstance(results[name], dict) and 'failed' in results[name] else ''}", file=sys.stderr, flush=True)
        Path(a.out).write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str))         # what is known so far, should the next one never end
    return 0


if __name__ == "__main__":
    sys.exit(main())
