"""The reader of buttons and the programs of a Mac, tried on a real desktop: names and places in Apple's own programs and on web pages.

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.mac_names [--out folder] [names of checks]

It starts and ends programs, types and opens menus: only for a machine that is thrown away afterwards, such as GitHub's. Each check runs in a
process of its own with a limit of its own, because one mistake in a call to macOS may end the process or never come back. What was seen goes
to the folder as well: a picture of the screen and the list of things for each program.
"""
from __future__ import annotations

import faulthandler
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from khubin.driver.a11y import A11y

HERE = Path(__file__).resolve().parent
PAGE = (HERE / "page.html").as_uri()
READER = [sys.executable, "-m", "khubin.driver.mac.reader"]
LIMIT = 100                     # seconds for one check
CHECKS: dict[str, Callable[[], None]] = {}
OUT = Path("out")
# The keys as they lie on every layout; Command-N is the key that writes an N on Latin ones.
KEYS = {"space": 49, "escape": 53, "return": 36, "s": 1, "o": 31, "t": 17, "n": 45, "w": 13, "backspace": 51}
COMMAND, SHIFT = 1 << 20, 1 << 17
ON_THE_PAGE = {"Your name", "Password", "Search box", "Send it", "Painted button", "Link to the end", "Not now", "Agree", "Red", "Blue", "Dark mode",
               "Delete the account", "Colour", "Notes", "Rich text", "First tab", "Second tab", "Volume", "Count", "Field in a table", "Button in the frame",
               "บันทึก"}


def check(f: Callable[[], None]) -> Callable[[], None]:
    CHECKS[f.__name__.removeprefix("on_")] = f
    return f


def holds(what: str, ok: object, seen: object = "") -> bool:
    print(f"{'ok  ' if ok else 'FAIL'} {what}{f': {seen}' if seen != '' else ''}", flush=True)
    return bool(ok)


# ------------------------------------------------------------------ hands and eyes


def until(ready: Callable[[], Any], seconds: float) -> float | None:
    """How many milliseconds it took, None when it did not come."""
    began = time.perf_counter()
    while time.perf_counter() - began < seconds:
        if ready():
            return round((time.perf_counter() - began) * 1000)
        time.sleep(0.03)
    return None


def press(key: str, flags: int = 0) -> None:
    import Quartz
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(None, KEYS[key], down)
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.03)


def write(text: str) -> None:
    import Quartz
    for letter in text:
        for down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
            Quartz.CGEventKeyboardSetUnicodeString(event, len(letter), letter)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.02)


def click(x: float, y: float) -> None:
    import Quartz
    for kind in (Quartz.kCGEventMouseMoved, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft))
        time.sleep(0.05)


def windows_of(id_: str) -> list[Any]:
    """Its windows, topmost first."""
    from khubin.driver.mac import a11y_windows as w
    return [s for s in w.on_screen() if s.layer == 0 and min(s.rect[2:]) >= w.SMALL and w.program(s.pid)[0] == id_]


def installed(id_: str) -> Any:
    from khubin.driver.mac import programs
    return programs.programs()[id_]


def opened(id_: str, *addresses: str, seconds: float = 25) -> Any:
    """Start it as the driver does. Its window in front, None when none has come."""
    from khubin.driver.mac import a11y_windows as w
    from khubin.driver.mac import programs, terminals
    programs.start(installed(id_), addresses)
    if until(lambda: windows_of(id_) and w.program(w.front_pid())[0] == id_, seconds) is None:
        print("     in front:", w.front_pid(), w.program(w.front_pid()), terminals.path(w.front_pid()))
    time.sleep(3)                                   # the first reading of a program that has just started takes longer
    return next(iter(windows_of(id_)), None)


def reader() -> A11y:
    a = A11y(READER)
    a.start()
    a.in_use(True)
    holds("the reader is there", a.wait_ready(15))
    time.sleep(1.5)                                 # with us it is there long before anybody asks, and has looked at the window in front
    return a


def look(a: A11y, window: Any, name: str, budget: int = 140, limit: int = 60, has: tuple[str, ...] = ()) -> list[dict]:
    """The list for the AI, with the time that the driver gives, and what it took. These machines have moments in which everything takes ten times
    as long: when a name of `has` is missing it is asked for again, up to twice, and said so."""
    for n in range(3):
        began = time.perf_counter()
        found = a.snapshot({"xid": window.number if window else 0}, budget, limit)
        took = round((time.perf_counter() - began) * 1000)
        missing = [h for h in has if not the(found, h)]
        print(f"     {name}: {len(found)} things in {took} ms of {budget}{f', not complete, look {n + 1}: {missing}' if missing else ''}")
        if not missing:
            break
        time.sleep(1.5)
    (OUT / f"{name}.json").write_text(json.dumps(found, ensure_ascii=False, indent=0))
    subprocess.run(["/usr/sbin/screencapture", "-x", str(OUT / f"{name}.png")], timeout=20)
    return found


def names(found: list[dict]) -> set[str]:
    return {e["name"] for e in found}


def the(found: list[dict], name: str, role: str = "") -> dict:
    return next((e for e in found if name in e["name"] and role in e["role"]), {})


def right_places(a: A11y, found: list[dict], most: int = 40) -> tuple[int, int, list[str]]:
    """Ask at the middle of each what is there: the list and the point have to say the same."""
    same, wrong = 0, []
    for e in found[:most]:
        there = a.at(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2, 300)
        if there.get("name") == e["name"]:
            same += 1
        else:
            wrong.append(f"{e['role']} {e['name']!r} -> {there.get('role')} {there.get('name')!r}")
    return same, len(found[:most]), wrong


def places_hold(a: A11y, found: list[dict], share: float = 0.85) -> None:
    same, all_, wrong = right_places(a, found)
    holds("what the list says is at its place", all_ and same >= share * all_, f"{same} of {all_}; {wrong[:8]}")


# ------------------------------------------------------------------ Apple's programs


@check
def on_system() -> None:
    from khubin.driver.mac import reader as reader_module
    said = subprocess.run(["/usr/bin/sw_vers"], capture_output=True, text=True).stdout.split()
    holds("allowed to look into other programs", reader_module.allowed(), " ".join(said))
    a = reader()
    times = []
    for _ in range(30):
        began = time.perf_counter()
        a.at(500, 400)
        times.append((time.perf_counter() - began) * 1000)
    holds("a short question is short", sorted(times)[15] < 60, f"half {sorted(times)[15]:.0f} ms, worst {max(times):.0f}")
    a.stop()


@check
def on_chrome_for_the_first_time() -> None:
    """Nobody reads yet. On these machines macOS and Chrome take up to a minute over the very first start."""
    from khubin.driver.mac import a11y_api as ax
    window = opened("com.google.Chrome", seconds=60)

    def answers() -> bool:
        try:
            return ax.get(ax.app(window.pid), "AXRole") is not None
        except ax.NoAnswer:
            return False
    ms = until(answers, 30) if window else None
    holds("it answers", ms is not None, f"{ms} ms after we stopped waiting for it to come to the front")


@check
def on_finder() -> None:
    folder = Path.home() / "Khubin files"
    folder.mkdir(exist_ok=True)
    for name in ("ใบเสนอราคา.txt", "report.pdf", "photo one.png", "notes.txt"):
        (folder / name).write_text("x")
    subprocess.run(["/usr/bin/open", str(folder)], timeout=30)
    until(lambda: windows_of("com.apple.finder"), 15)
    time.sleep(2)
    a, window = reader(), windows_of("com.apple.finder")[0]
    for view in ("as it opens", "as a list"):
        found = look(a, window, f"finder {view}", has=("ใบเสนอราคา.txt", "report.pdf", "photo one.png", "Desktop"))
        got = " ".join(names(found))
        holds(f"{view}: the files are there", all(n in got for n in ("ใบเสนอราคา.txt", "report.pdf", "photo one.png")), sorted(names(found)))
        holds(f"{view}: side bar, menus, search", the(found, "Desktop") and the(found, "File", "menu") and the(found, "Search"))
        holds(f"{view}: the name of a file is no field", not any(e["role"] == "field" and ".txt" in e["name"] for e in found))
        places_hold(a, found)
        press_view(a, found)
        time.sleep(4)
    e = the(look(a, window, "finder once more", has=("ใบเสนอราคา",)), "ใบเสนอราคา")
    if holds("a file in the list", e):
        click(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2)
        time.sleep(1.5)
        holds("a click there selects it", "selected" in the(look(a, window, "finder selected", has=("ใบเสนอราคา",)), "ใบเสนอราคา").get("state", ""))
        holds("what has the keyboard", "ใบเสนอราคา" in a.focused(200).get("name", ""), a.focused(200))
    a.stop()


def press_view(a: A11y, found: list[dict]) -> None:
    """Command-2: as a list."""
    import Quartz
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(None, 19, down)
        Quartz.CGEventSetFlags(event, COMMAND)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


@check
def on_textedit() -> None:
    file = Path.home() / "Khubin letter.txt"
    file.write_text("Dear Somchai\n")
    window = opened("com.apple.TextEdit", file.as_uri())
    a = reader()
    if not holds("its window has come", window):
        return
    found = look(a, window, "textedit", has=("Format",))
    holds("the text and the menus", any(e["role"] == "field" and "Dear Somchai" in e["state"] for e in found) and the(found, "Format", "menu"),
          sorted(names(found)))
    places_hold(a, found)
    f = a.focused(200)
    holds("the text has the keyboard", f.get("role") == "field" and f["editable"] and not f["password"], f)
    menu = the(found, "File", "menu")
    click(menu["x"] + menu["w"] / 2, menu["y"] + menu["h"] / 2)
    time.sleep(0.8)
    found = look(a, window, "textedit menu")
    holds("an open menu comes first", found and found[0]["role"] == "menu item" and the(found[:8], "Open"), [e["name"] for e in found[:8]])
    places_hold(a, [e for e in found if e["role"] == "menu item"])
    press("escape")
    time.sleep(0.5)
    press("n", COMMAND)
    time.sleep(1)
    write("abc")
    press("s", COMMAND)
    time.sleep(2)
    now = windows_of("com.apple.TextEdit")
    print("     windows:", now)
    for n, w in enumerate(now[:2]):
        found = look(a, w, f"textedit save {n}")
        holds(f"the question where to save, asked by window {n}",
              the(found, "Save", "button") and the(found, "Cancel", "button") and the(found, "Save As", "field"),
              [f"{e['role']} {e['name']} {e['state']}" for e in found][:14])
        places_hold(a, [e for e in found if e["role"] != "menu"])
    holds("the name has the keyboard", a.focused(200).get("role") == "field", a.focused(200))
    press("escape")
    time.sleep(1)
    press("o", COMMAND)
    time.sleep(2.5)
    now = windows_of("com.apple.TextEdit")
    print("     windows:", now)
    found = look(a, now[0], "textedit open")
    holds("the question what to open", the(found, "Cancel", "button"), [f"{e['role']} {e['name']}" for e in found][:20])
    press("escape")
    a.stop()


@check
def on_what_return_presses() -> None:
    """The guard has to hear which button Return presses: a Mac never says of a button that it has the keyboard."""
    from khubin.core.actions import parse_line
    from khubin.core.guard import Ask, Focus, Guard
    from khubin.host import mac

    def verdict(found: dict) -> Any:
        return Guard(mac).before_key(parse_line("key enter"), Focus("Program", "", found.get("role", ""), found.get("name", ""), default=found.get("default", "")))
    opened("com.apple.TextEdit")
    a = reader()
    press("escape")
    press("n", COMMAND)
    time.sleep(2)
    for key in "snot":
        press(key)
    time.sleep(1)
    f = a.focused(200)
    holds("while one writes there is none", not f.get("default") and f.get("editable"), f)
    press("w", COMMAND)
    time.sleep(2)
    f = a.focused(200)
    look(a, windows_of("com.apple.TextEdit")[0], "save or not")
    # Another process draws this window, and it does not tell its button (26.7.3). Return would save, so nobody has to be asked.
    holds("the question whether to keep it", f.get("name") == "Save As" and verdict(f) is None, (f, verdict(f)))
    press("escape")
    (Path.home() / ".Trash/khubin.txt").write_text("x")
    opened("com.apple.finder", Path.home().as_uri())
    press("backspace", COMMAND | SHIFT)
    time.sleep(2)
    f = a.focused(200)
    subprocess.run(["/usr/sbin/screencapture", "-x", str(OUT / "empty the trash.png")], timeout=20)
    said = verdict(f)
    holds("the question whether to empty the trash", isinstance(said, Ask) and said.kind == "delete", (f, said))
    press("escape")
    a.stop()


@check
def on_settings() -> None:
    a, window = reader(), opened("com.apple.systempreferences")
    if not holds("its window has come", window):
        return
    time.sleep(2)
    found = look(a, window, "settings", has=("General", "Appearance"))
    holds("its pages", {"General", "Appearance"} <= names(found) and the(found, "Search"), sorted(names(found)))
    twice = [n for n in names(found) if n and sum(e["name"] == n and e["role"] in ("button", "tree item") for e in found) > 2]
    holds("nothing twice in the side bar", not twice, twice)
    places_hold(a, found)
    e = the(found, "Appearance")
    if e:
        click(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2)
        time.sleep(3)
        found = look(a, windows_of("com.apple.systempreferences")[0], "settings appearance", has=("Dark",))
        holds("a click there opens the page", the(found, "Dark") or the(found, "Auto"), sorted(names(found)))
    a.stop()


@check
def on_calculator() -> None:
    a, window = reader(), opened("com.apple.calculator")
    found = look(a, window, "calculator", has=("7",))
    holds("its keys", {"7", "8", "9", "Add", "Equals"} <= names(found) or len(found) > 20, sorted(names(found)))
    places_hold(a, found)
    a.stop()


# ------------------------------------------------------------------ web pages


def web(id_: str) -> None:
    from khubin.driver.mac import apps_files
    subprocess.run(["/usr/bin/killall", apps_files.read(installed(id_).exec).name], capture_output=True)
    time.sleep(2)
    a = reader()                                    # first, as it is with us: the reader is there when the browser starts
    began = time.perf_counter()
    window = opened(id_, PAGE, seconds=40)
    if not holds("its window has come", window):
        subprocess.run(["/usr/sbin/screencapture", "-x", str(OUT / f"{id_}.png")], timeout=20)
        return

    def there() -> bool:
        w = next(iter(windows_of(id_)), None)
        return bool(w and "Send it" in names(a.snapshot({"xid": w.number}, 140, 100)))
    ms = until(there, 20)
    holds("the page describes itself", ms is not None, f"{ms} ms after its window, {time.perf_counter() - began:.1f} s after the start")
    window = windows_of(id_)[0]
    found = look(a, window, id_, 140, 60, has=("Send it",))
    holds("within the time the driver gives", len(ON_THE_PAGE & names(found)) >= 15, f"missing: {sorted(ON_THE_PAGE - names(found))}")
    found = look(a, window, f"{id_} more time", 500, 100)
    holds("all that is on the page", not ON_THE_PAGE - names(found),
          f"missing: {sorted(ON_THE_PAGE - names(found))}; there: {[(e['role'], e['name'], e['state']) for e in found]}")
    holds("nothing that is scrolled away", "Far below" not in names(found))
    password = the(found, "Password")
    holds("a password field, and not a word of what is in it", password.get("role") == "password field" and "hunter2" not in json.dumps(found), password)
    # Chrome tells this only in its mode for screen readers, which slows the whole browser down: the AI has to see it in the picture.
    ticked = "checked" in the(found, "Agree").get("state", "") or id_ == "com.google.Chrome"
    holds("what is typed, chosen and ticked", '"Somchai"' in the(found, "Your name").get("state", "") and "Yellow" in the(found, "Colour").get("state", "")
          and ticked, [the(found, n) for n in ("Your name", "Agree", "Colour")])
    places_hold(a, [e for e in found if e["name"] in ON_THE_PAGE])
    at = lambda e: a.at(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2, 300) if e else {}
    holds("the password at its place", at(password).get("password"), at(password))
    holds("a button that calls itself a tick is a button", at(the(found, "Delete the account")).get("role") == "button", at(the(found, "Delete the account")))
    if password:
        click(password["x"] + password["w"] / 2, password["y"] + password["h"] / 2)
        time.sleep(0.5)
        f = a.focused(200)
        holds("the password has the keyboard", f.get("password") and f.get("editable"), f)
        # While a password field has the keyboard macOS lets no other program come to the front, and one that starts then does not even
        # answer. A click on a button does not take the keyboard away from the field in Safari.
        click(password["x"] - 150, password["y"] + password["h"] / 2)
        time.sleep(0.5)
        holds("and the field beside it", a.focused(200).get("name") == "Your name", a.focused(200))
    e = the(found, "Send it", "button")
    if e:
        click(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2)
        time.sleep(0.8)
        holds("a click on a button reaches it", "Pressed" in names(look(a, window, f"{id_} pressed", 300, 100)))
    a.stop()


@check
def on_safari() -> None:
    web("com.apple.Safari")


@check
def on_chrome() -> None:
    web("com.google.Chrome")


# ------------------------------------------------------------------ trouble


@check
def on_a_program_that_hangs() -> None:
    from khubin.driver.mac import a11y_windows as w
    window, a = opened("com.apple.TextEdit", (HERE / "page.html").as_uri()), reader()
    other = opened("com.apple.calculator")
    window = windows_of("com.apple.TextEdit")[0]
    holds("before", look(a, window, "before it hangs"))
    os.kill(window.pid, signal.SIGSTOP)
    try:
        times: dict[str, list[float]] = {"list": [], "point": [], "focus": []}
        x, y = window.rect[0] + window.rect[2] - 60, window.rect[1] + 60
        for _ in range(8):
            for name, ask in (("list", lambda: a.snapshot({"xid": window.number}, 140)), ("point", lambda: a.at(x, y, 80)), ("focus", lambda: a.focused(80))):
                began = time.perf_counter()
                ask()
                times[name].append((time.perf_counter() - began) * 1000)
        worst = {k: round(max(v)) for k, v in times.items()}
        waits = []
        for _ in range(8):                          # macOS lets short waits last longer, and here most of all
            began = time.perf_counter()
            threading.Event().wait(0.088)
            waits.append((time.perf_counter() - began) * 1000)
        print(f"     {({k: [round(t) for t in v] for k, v in times.items()})}; a wait of 88 ms alone: {[round(t) for t in waits]}")
        late = max(waits) - 88
        holds("nobody waits longer than the time given and a little", worst["list"] < 175 + late and max(worst["point"], worst["focus"]) < 115 + late, worst)
        found = a.snapshot({"xid": other.number}, 140)
        holds("another program is read all the same", len(found) > 10, len(found))
    finally:
        os.kill(window.pid, signal.SIGCONT)
    holds("and it is read again when it wakes up", until(lambda: len(a.snapshot({"xid": window.number}, 140)) > 5, 5) is not None)
    holds("still the same reader", a._worker.proc.poll() is None and w.on_screen())
    a.stop()


@check
def on_reader_that_is_killed() -> None:
    a = reader()
    first = a._worker.proc.pid
    second = int(subprocess.run(["/usr/bin/pgrep", "-P", str(first)], capture_output=True, text=True).stdout.split()[0])
    os.kill(second, signal.SIGKILL)
    holds("another pair is there", until(lambda: a._worker and a._worker.proc.pid != first and a._worker.ready.is_set(), 15) is not None)
    a._worker.proc.kill()
    time.sleep(1)
    left = subprocess.run(["/usr/bin/pgrep", "-f", "khubin.driver.mac.reader lists"], capture_output=True, text=True).stdout.split()
    holds("the second one ends with the first", len(left) <= 1 and str(second) not in left, left)
    a.stop()
    time.sleep(1)
    left = subprocess.run(["/usr/bin/pgrep", "-f", "khubin.driver.mac.reader"], capture_output=True, text=True).stdout.split()
    holds("nothing is left", not left, left)


# ------------------------------------------------------------------ programs


SAID = {"เครื่องคิดเลข": "com.apple.calculator", "calculator": "com.apple.calculator", "โครม": "com.google.Chrome", "chrome": "com.google.Chrome",
        "ซาฟารี": "com.apple.Safari", "safari": "com.apple.Safari", "finder": "com.apple.finder", "ไฟล์": "com.apple.finder", "ไฟน์เดอร์": "com.apple.finder",
        "ตั้งค่า": "com.apple.systempreferences", "system settings": "com.apple.systempreferences", "การตั้งค่าระบบ": "com.apple.systempreferences",
        "เทอร์มินัล": "com.apple.Terminal", "terminal": "com.apple.Terminal", "ปฏิทิน": "com.apple.iCal", "notepad": "com.apple.TextEdit",
        "textedit": "com.apple.TextEdit",
        "โปรแกรมโน้ต": "com.apple.Notes", "notes app": "com.apple.Notes", "task manager": "com.apple.ActivityMonitor", "กล้อง": "com.apple.PhotoBooth",
        "แสดงตัวอย่าง": "com.apple.Preview", "app store": "com.apple.AppStore", "นาฬิกา": "com.apple.clock", "firefox": "org.mozilla.firefox",
        "edge": "com.microsoft.edgemac"}


@check
def on_programs() -> None:
    from khubin.driver.apps_names import Book
    from khubin.driver.mac import a11y_windows as w
    from khubin.driver.mac import programs
    from khubin.driver.system import Window
    began = time.perf_counter()
    all_ = programs.programs()
    first = time.perf_counter() - began
    began = time.perf_counter()
    holds("the same object as long as nothing has changed", programs.programs() is all_,
          f"{len(all_)} programs in {first * 1000:.0f} ms, then {(time.perf_counter() - began) * 1000:.1f}")
    book = Book(all_)
    wrong = {s: [p.id for p in book.sure(s)[0]][:3] for s, id_ in SAID.items() if [p.id for p in book.sure(s)[0]][:1] != [id_]}
    holds("what people say in Thai and English", not wrong, wrong)
    holds("the name is the one of the person's language", all_["com.apple.calculator"].name == "Calculator", all_["com.apple.calculator"].names)
    chosen = {what: programs.default_for(what) for what in ("https", "mailto", "text/plain", "application/pdf", "inode/directory", "no-such-thing-at-all",
                                                            str(HERE / "page.html"))}
    holds("the person's own choices", chosen["https"] in all_ and chosen["text/plain"] == "com.apple.TextEdit" and chosen["no-such-thing-at-all"] == "", chosen)
    script, plain = Path.home() / "khubin run me", Path.home() / "khubin plain.txt"
    for f in (script, plain):
        f.write_text("#!/bin/sh\ntrue\n")
        f.chmod(0o755)
    holds("which files run something",
          programs.runs_code(str(script)) and not programs.runs_code(str(plain)) and programs.runs_code("/tmp/x.command") and not programs.runs_code(str(HERE)))
    subprocess.run(["/usr/bin/killall", "Calculator"], capture_output=True)
    until(lambda: not windows_of("com.apple.calculator"), 5)
    began = time.perf_counter()
    p = book.sure("เครื่องคิดเลข")[0][0]
    programs.start(p, failed=lambda: print("     failed was called"))
    took = (time.perf_counter() - began) * 1000
    ms = until(lambda: windows_of(p.id), 20)
    holds("started by its Thai name", ms is not None and took < 50, f"start returned after {took:.0f} ms, its window came after {ms} ms")
    s = windows_of(p.id)[0]
    as_window = lambda s, *names_: Window(s.number, "", "", s.pid, s.rect, names_)
    holds("whose window it is", programs.owners(as_window(s), all_) == {p.id} == programs.owners(as_window(s, p.id), all_))
    holds("no browser, no terminal", not programs.is_browser(as_window(s)) and not programs.is_terminal(as_window(s)))
    trouble = []
    programs.start(p._replace(exec=str(HERE)), failed=lambda: trouble.append(1))
    holds("what does not start says so", until(lambda: trouble, 20) is not None)
    try:
        programs.start(p._replace(exec="/nowhere.app"))
        holds("what is gone raises", False)
    except OSError:
        holds("what is gone raises", True)
    child = subprocess.Popen([sys.executable, "-c",
                              "import time; e = time.process_time() + 1.0\nwhile time.process_time() < e: pass\nprint(1, flush=True); time.sleep(20)"],
                              stdout=subprocess.PIPE)
    child.stdout.readline()
    used = programs.cpu_seconds(child.pid)
    child.kill()
    child.wait()
    holds("seconds of the processor", 0.95 < used < 1.5 and programs.cpu_seconds(child.pid) == 0 and programs.cpu_seconds(2**22 + 1) == 0, f"{used:.2f}")
    holds("the front program", w.program(w.front_pid())[0] == p.id, w.program(w.front_pid()))


@check
def on_terminal() -> None:
    from khubin.driver.mac import programs
    from khubin.driver.system import Window
    a, window = reader(), opened("com.apple.Terminal")
    if not holds("its window has come", window):
        return
    time.sleep(2)
    as_window = Window(window.number, "", "Terminal", window.pid, window.rect, ("com.apple.Terminal",))
    holds("it is a terminal", programs.is_terminal(as_window) and programs.is_terminal(as_window._replace(app="", names=("com.apple.Terminal",))))
    began = time.perf_counter()
    now = programs.in_front_of_terminal(as_window)
    holds("the shell waits", now == "", f"{now!r}, {(time.perf_counter() - began) * 1000:.0f} ms")
    found = look(a, window, "terminal")
    holds("in the list", the(found, "", "terminal"), [f"{e['role']} {e['name']}" for e in found])
    holds("it has the keyboard", a.focused(200) == {**a.focused(200), "role": "terminal", "password": False, "editable": True}, a.focused(200))
    write("nano")
    press("return")
    ms = until(lambda: programs.in_front_of_terminal(as_window) in ("nano", "pico"), 8)
    holds("an editor", ms is not None, f"{programs.in_front_of_terminal(as_window)!r} after {ms} ms")
    look(a, window, "terminal editor")
    subprocess.run(["/usr/bin/killall", "nano", "pico"], capture_output=True)
    time.sleep(1)
    write("read -s -p 'Password: ' x")
    press("return")
    time.sleep(1)
    holds("a question for a password", a.focused(200).get("password"), a.focused(200))
    write("secret")
    press("return")
    time.sleep(0.5)
    holds("and after it", not a.focused(200).get("password"), a.focused(200))
    press("t", COMMAND)
    time.sleep(3)
    holds("two tabs: nobody can tell", programs.in_front_of_terminal(as_window) is None, programs.in_front_of_terminal(as_window))
    a.stop()


@check
def on_new_windows() -> None:
    from khubin.driver.mac import a11y_windows as w
    from khubin.driver.mac import programs
    for id_ in ("com.apple.TextEdit", "com.apple.finder", "com.apple.Terminal", "com.apple.Safari", "com.google.Chrome"):
        if not opened(id_):
            if id_ == "com.apple.TextEdit":
                press("escape")                     # it begins with the question what to open
        failed, before = [], len(windows_of(id_))
        programs.start(installed(id_), new=True, failed=lambda: failed.append(1))
        ms = until(lambda: len(windows_of(id_)) > before, 12)
        holds(f"one more window of {id_}", ms is not None and w.program(w.front_pid())[0] == id_,
              f"{before} before, after {ms} ms{', failed' if failed else ''}")


@check
def on_spotlight_and_the_desktop() -> None:
    a = reader()
    press("space", COMMAND)
    ms = until(lambda: a.focused(200).get("role") == "field", 6)            # the very first time it takes a second to answer
    holds("the field of Spotlight has the keyboard", ms is not None, f"{a.focused(200)} after {ms} ms")
    press("escape")
    press("escape")
    time.sleep(0.5)
    until(lambda: the(a.snapshot(None, 300, 200), "Finder", "icon"), 5)
    found = look(a, None, "desktop", 300, 200)
    holds("the Dock, when no window is in front", the(found, "Finder", "icon"), [f"{e['role']} {e['name']}" for e in found][:30])
    e = the(found, "Safari", "icon")
    if e:
        holds("at its place", a.at(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2, 200).get("name") == e["name"], a.at(e["x"] + e["w"] / 2, e["y"] + e["h"] / 2, 200))
    holds("the menu bar", a.at(100, 10, 200).get("role") == "menu", a.at(100, 10, 200))
    a.stop()


# ------------------------------------------------------------------ one after the other


def main() -> int:
    global OUT
    words = sys.argv[1:]
    if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
        print("This starts programs and presses keys on the desktop it runs on. KHUBIN_REAL_DESKTOP=yes says that it may.", file=sys.stderr)
        return 2
    if "--out" in words:
        n = words.index("--out")
        OUT = Path(words[n + 1])
        del words[n:n + 2]
    OUT.mkdir(parents=True, exist_ok=True)
    if words[:1] == ["--here"]:
        from khubin.driver.mac import reader as reader_module
        reader_module.not_in_the_dock()
        faulthandler.enable()
        faulthandler.dump_traceback_later(LIMIT - 5)            # where it hangs, before it is ended
        CHECKS[words[1]]()
        return 0
    bad = 0
    for name in words or CHECKS:
        print(f"== {name}", flush=True)
        for line in alone(name):
            bad += line.startswith("FAIL")
            print(line, flush=True)
    print(f"{bad} do not hold")
    return bool(bad)


def alone(name: str) -> Iterator[str]:
    try:
        done = subprocess.run([sys.executable, "-m", __spec__.name, "--out", str(OUT), "--here", name], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=LIMIT)
        said, end = done.stdout, f"FAIL it ended with {done.returncode}" if done.returncode else ""
    except subprocess.TimeoutExpired as e:
        said, end = e.stdout or b"", f"FAIL no end within {LIMIT} s"
    yield from said.decode(errors="replace").splitlines()
    if end:
        yield end


if __name__ == "__main__":
    sys.exit(main())
