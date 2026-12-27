"""The reader of buttons and the list of programs on a real Windows: Explorer, Settings, Notepad, browsers, the taskbar, menus, terminals, a program that
hangs, a field for a password. For a throw-away machine: it starts and closes programs and presses keys. A minute for each at most.

    KHUBIN_REAL_DESKTOP=yes python -m pytest tests/real/test_win_names.py
"""
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

if sys.platform != "win32" or os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    pytest.skip("it takes over the desktop of a real Windows: only with KHUBIN_REAL_DESKTOP=yes", allow_module_level=True)

from khubin.core.hands import Hands
from khubin.driver.a11y import A11y
from khubin.driver.apps import Apps
from khubin.driver.win import names_terminals, names_windows as windows, windows as of_the_driver
from khubin.ui.win.kit import Kit

from . import names_desk as desk
from .names_pages import PAGES

LONGEST = 60
BUDGET = 140            # what the core gives it, see hands.py
ROOM = 450              # what is enough for these machines, which are slow
PLENTY = 3000
FILES = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)")]
BROWSERS = {"chrome": r"Google\Chrome\Application\chrome.exe", "edge": r"Microsoft\Edge\Application\msedge.exe", "firefox": r"Mozilla Firefox\firefox.exe"}
QUIET_FIREFOX = "".join(f'user_pref("{k}", {v});' for k, v in {"termsofuse.bypassNotification": "true", "browser.preonboarding.enabled": "false", "browser.aboutwelcome.enabled": "false",
                        "datareporting.policy.dataSubmissionPolicyBypassNotification": "true", "browser.shell.checkDefaultBrowser": "false"}.items())


@pytest.fixture(autouse=True)
def limit():
    """A test that hangs ends all of them, with the place where it hung."""
    import faulthandler
    faulthandler.dump_traceback_later(LONGEST + 60, exit=True)
    yield
    faulthandler.cancel_dump_traceback_later()


@pytest.fixture(scope="module")
def here():
    return desk.here()


@pytest.fixture(scope="module")
def reader(here):
    r = A11y([sys.executable, "-m", "khubin.driver.win.reader"])
    r.start()
    assert r.wait_ready(15), "it says that it can read"
    r.in_use(True)
    yield r
    r.stop()


@pytest.fixture
def opens():
    """Opens a program and closes its window again."""
    opened = []

    def do(argv, title="", seconds=40):
        opened.append(desk.opened(argv, title, seconds))
        return opened[-1]
    yield do
    for h in opened:
        desk.close(h)


def names(elements, *roles):
    return {e["name"] for e in elements if not roles or e["role"] in roles}


def until(what, seconds=20.0):
    end = time.monotonic() + seconds
    while not (got := what()) and time.monotonic() < end:
        time.sleep(0.05)
    return got


def settled(what, seconds=15.0):
    """Its answer when it is the same twice in a row: windows go on building themselves after they have come."""
    end, before = time.monotonic() + seconds, None
    while (now := what()) != before or not now:
        if time.monotonic() > end:
            return now
        before = now
        time.sleep(0.7)
    return now


def timed(reader, h, times=9):
    """All that there is in a window, and what comes of it in ROOM. Prints how much of it the AI gets in its time, and how long that takes."""
    all_ = settled(lambda: reader.snapshot({"xid": h}, PLENTY))
    ms, short, counts = [], [], []
    for _ in range(times):
        time.sleep(0.4)                                     # what came too late is still under way in the program, and the AI does not ask at once again
        t = time.perf_counter()
        short = reader.snapshot({"xid": h}, BUDGET)
        ms.append(round((time.perf_counter() - t) * 1000))
        counts.append(len(short))
    print(f"\n   {windows.title_of(h)[:40]!r}: {counts} of {len(all_)} in {sorted(ms)[len(ms) // 2]} ms, at most {max(ms)}")
    print("   " + "; ".join(f"{e['role']}: {e['name']} [{e['state']}]" for e in all_))
    assert sorted(ms)[-2] < BUDGET + 40, "it does not come late"
    time.sleep(0.4)
    enough = until(lambda: len(got := reader.snapshot({"xid": h}, ROOM)) >= 0.9 * len(all_) and got, 5)       # browsers have times in which they answer nobody
    return all_, enough or reader.snapshot({"xid": h}, ROOM)


# ------------------------------------------------------------------ windows


def test_the_explorer(reader, opens):
    h = opens(["explorer.exe", r"C:\Windows"])
    all_, short = timed(reader, h)
    assert any(e["role"] == "list item" for e in all_)
    assert any(e["role"] == "field" and e["name"].startswith(("Address", "Search")) for e in all_)
    assert not {"Start", "Task View"} & names(all_), "the taskbar belongs to the same program, not to this window"
    assert len(short) >= 0.9 * len(all_)
    e = next(e for e in all_ if e["role"] == "list item" and e["w"] > 30)
    at = reader.at(e["x"] + 25, e["y"] + e["h"] // 2, 300)
    assert at["role"] in ("list item", "field") and "app" not in at


def test_a_folder_with_thousands_of_files(reader, opens):
    h = opens(["explorer.exe", r"C:\Windows\System32"])
    all_, short = timed(reader, h)
    files = [e for e in all_ if e["role"] == "list item"]
    assert 5 < len(files) < 60 and not names(all_, "field") & {"Name", "Type", "Size"}, "only what can be seen, and a file is one thing"


def test_settings(reader, opens):
    h = opens(["explorer.exe", "ms-settings:"], "Settings")
    assert until(lambda: "System" in names(reader.snapshot({"xid": h}, PLENTY), "list item"))
    all_, short = timed(reader, h)
    assert {"System", "Apps", "Accounts"} <= names(all_, "list item") and names(all_, "field") and len(short) == len(all_)


def test_notepad(reader, opens):
    h = opens(["notepad.exe"], "Notepad")
    all_, short = timed(reader, h)
    assert {"File", "Edit", "View"} <= names(all_, "menu") and any(e["role"] == "document" and "focused" in e["state"] for e in all_) and len(short) == len(all_)
    focus = reader.focused(300)
    assert focus["role"] == "document" and focus["editable"] and not focus["password"]
    x, y, w, _ = windows.visible_rect(h)
    assert until(lambda: (got := reader.at(x + w - 20, y + 14, 300)) and got["name"].startswith("Close") and got["role"] == "button", 3), "the title bar answers for its buttons"


@pytest.mark.parametrize("what", ["Notepad", "Explorer", "console"])
def test_the_menu_of_the_right_mouse_button(reader, opens, what):
    h = opens({"Notepad": ["notepad.exe"], "Explorer": ["explorer.exe", r"C:\Windows"], "console": ["conhost.exe", "cmd.exe"]}[what])
    before = reader.snapshot({"xid": h}, PLENTY)
    x, y, w, height = windows.visible_rect(h)
    desk.click(x + w * (0.62 if what == "Explorer" else 0.5), y + (height * 0.6 if what != "console" else 14), right=True)

    def new():
        found = [e for e in reader.snapshot({"xid": h}, PLENTY) if e not in before]
        return found if any(e["role"] == "menu item" for e in found) else None
    menu = until(new, 5) or []
    whole = reader.snapshot({"xid": h}, BUDGET)
    print(f"\n   {len([e for e in whole if e in menu])} of {len(menu)} in the time that the AI gives")
    print("\n  ", [(e["role"], e["name"]) for e in menu])
    e = next((e for e in menu if e["role"] == "menu item"), None)
    at = reader.at(e["x"] + e["w"] // 2, e["y"] + e["h"] // 2, 300) if e else None
    desk.press(0x1B)
    desk.press(0x1B)
    assert len(menu) >= 4 and at["name"] == e["name"] and at["role"] == "menu item"


def test_the_taskbar_and_start(reader):
    everything = reader.snapshot(None, PLENTY)
    print("\n  ", [e["name"] for e in everything])
    assert any(n.startswith("Start") for n in names(everything, "button", "toggle button"))
    x, y, w, h = next((e["x"], e["y"], e["w"], e["h"]) for e in everything if e["name"].startswith("Start"))
    assert reader.at(x + w // 2, y + h // 2, 300)["name"].startswith("Start")
    desk.press(0x5B)                                        # the Windows key
    try:
        assert until(lambda: any("earch" in n for n in names(reader.snapshot(None, PLENTY), "field", "button")) and windows.active() == 0, 10), "Start is open, and what is in it is told"
    finally:
        desk.press(0x1B)
        time.sleep(1)
        if windows.class_of(windows.top_at(500, 300)) == "Windows.UI.Core.CoreWindow":      # Server 2022 keeps it open
            desk.press(0x5B)
            time.sleep(1)


# ------------------------------------------------------------------ browsers


@pytest.fixture(params=[f"{b} {p}" for b in BROWSERS for p in PAGES])
def page(request, opens):
    browser, which = request.param.split()
    exe = next((os.path.join(f, BROWSERS[browser]) for f in FILES if os.path.exists(os.path.join(f, BROWSERS[browser]))), None)
    if exe is None:
        pytest.skip(f"no {browser} here")
    folder = Path(tempfile.mkdtemp())
    (folder / "page.html").write_text(PAGES[which], "utf-8")
    (folder / "own").mkdir()
    (folder / "own" / "user.js").write_text(QUIET_FIREFOX)
    options = ["-no-remote", "-profile", str(folder / "own")] if browser == "firefox" else ["--no-first-run", f"--user-data-dir={folder / 'own'}"]
    h = opens([exe, *options, (folder / "page.html").as_uri()])
    assert until(lambda: f"Khubin {which}" in windows.title_of(h)), windows.title_of(h)
    return browser, which, h


def test_a_page(reader, page):
    browser, which, h = page
    begun = time.monotonic()
    assert until(lambda: "A link" in names(reader.snapshot({"xid": h}, ROOM)), 40)       # Firefox takes its time with a new person and a long page
    print(f"\n   {browser} {which}: described after {time.monotonic() - begun:.1f} s")
    time.sleep(1)
    all_, short = timed(reader, h)
    by = {e["name"]: e for e in all_}
    assert by["Name"]["role"] == "field" and "Somchai" in by["Name"]["state"]
    assert by["Password"]["role"] == "password field" and "hunter2" not in str(all_) + str(short)
    assert "checked" in by["I agree"]["state"] and by["ส่งใบเสนอราคา"]["role"] == "button" and by["A link"]["role"] == "link" and "40" in by["Volume"]["state"]
    assert which == "small" or names(all_, "link") & {"link 15", "line 3"}, "what can be seen of a long page"
    assert not names(all_) & {"link 2985", "line 7999"}, "and nothing else of it"
    assert len(short) >= 0.9 * len(all_)
    for name, role in (("Delete account", "button"), ("I agree", "checkbox"), ("A link", "link"), ("Password", "password field")):
        e = by[name]
        got = until(lambda: (g := reader.at(e["x"] + e["w"] // 2, e["y"] + e["h"] // 2, 80)) and g["role"] == role and g, 3)
        there = reader.at(e["x"] + e["w"] // 2, e["y"] + e["h"] // 2, 80), windows.class_of(windows.top_at(e["x"] + e["w"] // 2, e["y"] + e["h"] // 2))
        assert got and got["name"] == name, f"{name}: what looks like a button is one, whatever the page calls it; there is {there}"
    assert until(lambda: reader.at(by["Password"]["x"] + 5, by["Password"]["y"] + 5, 300).get("password"), 3)


# ------------------------------------------------------------------ passwords, trouble


@pytest.fixture
def window(opens, tmp_path):
    """A window of old Windows, made by lines of Python."""
    def make(code, title):
        (tmp_path / "it.py").write_text(HEAD + code, "utf-8")
        return opens([sys.executable, str(tmp_path / "it.py")], title)
    return make


HEAD = """import ctypes as C, time
from ctypes import wintypes as w
u = C.WinDLL("user32"); u.CreateWindowExW.restype = w.HWND
u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, C.c_int, C.c_int, C.c_int, C.c_int, w.HWND, C.c_void_p, C.c_void_p, C.c_void_p]
def top(title): return u.CreateWindowExW(0, "#32770", title, 0x10CF0000, 100, 100, 500, 300, None, None, None, None)
def part(cls, text, style, x, y, wide, high, up): return u.CreateWindowExW(0x200 if cls == "EDIT" else 0, cls, text, 0x50010000 | style, x, y, wide, high, up, None, None, None)
def turn():
    m = w.MSG()
    while u.GetMessageW(C.byref(m), None, 0, 0) > 0: u.TranslateMessage(C.byref(m)); u.DispatchMessageW(C.byref(m))
"""


def test_the_field_for_a_password_of_an_ordinary_program(reader, window):
    h = window("""h = top("Sign in"); part("STATIC", "Name:", 0, 20, 20, 100, 20, h); part("EDIT", "somchai", 0x80, 130, 20, 200, 24, h)
part("STATIC", "PIN:", 0, 20, 60, 100, 20, h); f = part("EDIT", "hunter2", 0xA0, 130, 60, 200, 24, h); part("BUTTON", "ตกลง", 0, 130, 100, 100, 28, h); turn()""", "Sign in")
    all_, _ = timed(reader, h)
    fields = {e["name"]: e for e in all_ if "field" in e["role"]}
    assert fields["Name"]["role"] == "field" and "somchai" in fields["Name"]["state"] and "ตกลง" in names(all_, "button")
    assert fields["PIN"]["role"] == "password field" and "hunter2" not in str(all_)
    desk.click(fields["PIN"]["x"] + 20, fields["PIN"]["y"] + 8)
    focus = until(lambda: (f := reader.focused(300)) and f["password"] and f, 5)
    assert focus and focus["role"] == "password field"


def test_a_program_that_hangs(reader, window, opens):
    calm = opens(["notepad.exe"], "Notepad")
    h = window("""h = top("It hangs"); part("BUTTON", "OK", 0, 20, 20, 100, 28, h); u.UpdateWindow(h); time.sleep(25)""", "It hangs")
    x, y, w, height = windows.visible_rect(h)
    for call, budget in ((lambda: reader.snapshot({"xid": h}, BUDGET), BUDGET), (lambda: reader.at(x + 60, y + 60, 80), 80), (lambda: reader.focused(80), 80)) * 3:
        t = time.perf_counter()
        call()
        assert (time.perf_counter() - t) * 1000 < budget + 40, "it holds up nobody"
    assert until(lambda: len(reader.snapshot({"xid": calm}, BUDGET)) > 2, 3), "and the others can be read meanwhile"


def test_a_reader_that_was_ended_comes_back(reader, opens):
    h = opens(["notepad.exe"], "Notepad")
    reader._worker.proc.kill()
    assert until(lambda: "File" in names(reader.snapshot({"xid": h}, BUDGET)), 5)


def test_what_had_the_keyboard_before_ours(reader, opens, window):
    h = opens(["notepad.exe"], "Notepad")
    desk.activate(h)
    time.sleep(0.6)                                         # it looks who has it as long as somebody uses us
    ours = window("""h = top("Our bar"); part("EDIT", "", 0x80, 20, 20, 300, 24, h); turn()""", "Our bar")
    x, y, *_ = windows.visible_rect(ours)
    desk.click(x + 60, y + 62)
    assert until(lambda: reader.focused(300).get("role") == "field", 3)
    reader.ignore([ours])
    try:
        assert reader.focused(300)["role"] == "document"
    finally:
        reader.ignore([])


# ------------------------------------------------------------------ programs


def test_the_list_of_programs(here):
    t = time.perf_counter()
    all_ = here.programs()
    first = time.perf_counter() - t
    t = time.perf_counter()
    assert here.programs() is all_ and time.perf_counter() - t < 0.05
    print(f"\n   {len(all_)} programs in {first:.2f} s; hidden: {[p.name for p in all_.values() if p.hidden][:8]}")
    assert len(all_) > 50 and any("WebBrowser" in p.categories for p in all_.values()) and all(p.id == id_ and p.name in p.names for id_, p in all_.items())
    browser = here.programs()[here.default_for("https")]
    assert "WebBrowser" in browser.categories and here.default_for("no-such-thing-at-all") == "" and here.default_for("inode/directory") == "Microsoft.Windows.Explorer"
    assert "Notepad" in here.programs()[here.default_for("text/plain")].name
    assert here.runs_code(sys.executable) and not here.runs_code(r"C:\Windows\win.ini") and here.runs_code(r"C:\x\letter.docx:y")


CASES = [("notepad", "Notepad"), ("โน้ตแพด", "Notepad"), ("เครื่องคิดเลข", "Calculator"), ("calculator", "Calculator"), ("ตั้งค่า", "Settings"), ("ไฟล์", "File Explorer"),
         ("file explorer", "File Explorer"), ("paint", "Paint"), ("command prompt", None), ("พาวเวอร์เชลล์", None), ("event viewer", "Event Viewer"), ("task manager", "Task Manager"),
         ("โครม", "Google Chrome")]


@pytest.mark.parametrize("asked, app", CASES)
def test_a_program_is_started_by_its_name(here, asked, app):
    if app == "Google Chrome":                              # or it asks a new person this and that before it opens a second window
        folder = Path(os.environ["LOCALAPPDATA"], "Google", "Chrome", "User Data")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "First Run").touch()
    apps, before = Apps(here), set(windows.clients())
    t = time.monotonic()
    got = apps.launch(asked, at=lambda screen: 0)
    try:
        assert got["window_comes"], f"{got} was open already"
        assert until(lambda: not apps._begun, 25), ("nobody knows its window for the one that was asked for", [(desk.describe(h), names_terminals.shells_of(h)) for h in set(windows.clients()) - before])
        came = time.monotonic() - t
        w = until(lambda: (a := windows.active()) not in before and desk.describe(a), 3)
        assert w, "it has the keyboard"
        print(f"\n   {asked}: {got['name']} after {came:.1f} s; {w.app!r}, {w.title!r}, {here.owners(w, here.programs())}")
        assert got["id"] in here.owners(w, here.programs()) and (app is None or app in here.programs()[got["id"]].names)
        if app:                                             # what somebody chooses from our list of programs to stay out of
            told = []
            Kit.programs(SimpleNamespace(soon=lambda f: f()), told.extend)
            assert until(lambda: told, 10)
            chosen = next(p["id"] for p in told if p["name"] == got["name"])
            assert Hands(SimpleNamespace(settings={"blocked_apps": [chosen]})).blocked(w.app, w.title), (chosen, w.app, w.title)
        assert apps.launch(asked)["already_running"], "asked for again it comes to the front"
        if asked in ("notepad", "โครม", "file explorer"):
            known = set(windows.clients())
            assert apps.launch("new " + asked)["window_comes"] and until(lambda: set(windows.clients()) - known, 15), "one more window"
    finally:
        for h in set(windows.clients()) - before:
            desk.close(h)


def test_what_has_just_been_installed(here):
    """With a Thai name: that is how the programs of a Thai Windows are called."""
    apps, before = Apps(here), set(windows.clients())
    link = Path(os.environ["APPDATA"], "Microsoft", "Windows", "Start Menu", "Programs", "กระดาษจดของฉัน.lnk")
    here.programs()
    code = Path(tempfile.mkdtemp()) / "memo.py"
    code.write_text(HEAD + 'top("กระดาษจดของฉัน"); turn()', "utf-8")
    subprocess.run(["powershell", "-NoProfile", "-Command", "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); $s.TargetPath = $env:TARGET; $s.Arguments = $env:CODE; $s.Save()"],
                   env={**os.environ, "LINK": str(link.with_name("khubin-test.lnk")), "TARGET": sys.executable.replace("python.exe", "pythonw.exe"), "CODE": f'"{code}"'}, check=True)
    link.with_name("khubin-test.lnk").rename(link)
    t = time.monotonic()
    try:
        assert until(lambda: (found := apps.find("กระดาษจดของฉัน")) and found[0]["name"] == "กระดาษจดของฉัน", 50)
        print(f"\n   known after {time.monotonic() - t:.1f} s")
        assert apps.launch("กระดาษจดของฉัน")["window_comes"] and until(lambda: set(windows.clients()) - before, 15)
        assert until(lambda: not apps._begun, 15)
    finally:
        link.unlink()
        for h in set(windows.clients()) - before:
            desk.close(h)
    assert until(lambda: not any(p.name == "กระดาษจดของฉัน" for p in here.programs().values()), 50)


def test_an_address_and_a_file(here):
    apps, before = Apps(here), set(windows.clients())
    note = Path.home() / "ใบเสนอราคา 1.txt"
    note.write_text("ราคา", "utf-8")
    try:
        assert "Notepad" in apps.open_url(note.as_uri())["name"]
        assert until(lambda: any("ใบเสนอราคา 1" in windows.title_of(h) for h in set(windows.clients()) - before), 15)
        assert "WebBrowser" in here.programs()[apps.open_url("http://127.0.0.1:9/nothing")["id"]].categories
        browsers = lambda: [d for h in windows.clients() if (d := desk.describe(h)) and "WebBrowser" in {c for i in here.owners(d, here.programs()) for c in here.programs()[i].categories}]
        assert until(lambda: any(d.id not in before or "127.0.0.1" in d.title for d in browsers()), 25), (browsers(), [windows.title_of(h) for h in windows.clients()])
    finally:
        for h in set(windows.clients()) - before:
            desk.close(h)
        note.unlink()


def test_what_is_started_is_no_child_of_ours(here):
    """It has neither our environment nor our folder, and does not end with us."""
    p = next(p for p in here.programs().values() if p.english == "Command Prompt")
    before = set(windows.clients())
    here.start(p)
    h = desk.comes(before)
    try:
        shells = until(lambda: names_terminals.shells_of(h), 5)
        assert shells and os.getpid() not in ancestors(shells[0])
    finally:
        desk.close(h)


def ancestors(pid):
    all_, found = names_terminals.processes(), []
    while pid in all_ and pid not in found:
        found.append(pid)
        pid = all_[pid].parent
    return found


# ------------------------------------------------------------------ terminals


TERMINALS = {"cmd": (["conhost.exe", "cmd.exe"], ""), "PowerShell": (["conhost.exe", "powershell.exe", "-NoLogo"], ""), "Python below cmd": (["conhost.exe", "cmd.exe", "/k", sys.executable, "-q"], "python"),
             "a script that asks": (["conhost.exe", "cmd.exe", "/k", "set /p x=Delete everything (y/n)?"], None), "Windows Terminal": (["wt.exe", "-w", "new", "cmd.exe"], ""),
             "two tabs": (["wt.exe", "-w", "new", "cmd.exe", ";", "nt", "cmd.exe", "/k", "title second & " + sys.executable + " -q"], "python")}


@pytest.mark.parametrize("which", TERMINALS)
def test_what_runs_in_a_terminal(here, reader, opens, which):
    argv, expected = TERMINALS[which]
    try:
        h = opens(argv)
    except FileNotFoundError:
        pytest.skip("no Windows Terminal here")
    w = desk.describe(h)
    assert here.is_terminal(w)
    here.in_front_of_terminal(w)                            # the first question starts the helper
    got = until(lambda: here.in_front_of_terminal(desk.describe(h)) == expected and [expected], 25)          # PowerShell needs so long the first time
    ms = []
    for _ in range(9):
        t = time.perf_counter()
        last = here.in_front_of_terminal(w)
        ms.append(round((time.perf_counter() - t) * 1000))
    print(f"\n   {which}: {last!r} in {sorted(ms)[4]} ms, at most {max(ms)}; {w.app!r} {w.title!r} {here.owners(w, here.programs())}")
    assert got and last == expected
    assert "Command Prompt" in w.app or "conhost.exe" in argv, "whoever stays out of it stays out of this window"
    assert until(lambda: (f := reader.focused(300)) and f["role"] == "terminal" and f["editable"], 5)


def test_ten_times_the_command_prompt(here):
    """In every tenth tab or so the window belongs to OpenConsole.exe, and not to the shell."""
    p = next(p for p in here.programs().values() if p.english == "Command Prompt")
    of_the_host = 0
    for _ in range(10):
        before = set(windows.clients())
        here.start(p)
        h = desk.comes(before)
        try:
            assert until(lambda: p.id in here.owners(desk.describe(h), here.programs()), 5)
            assert until(lambda: here.in_front_of_terminal(desk.describe(h)) == "", 5)
            assert until(lambda: "Command Prompt" in desk.describe(h).app, 5), desk.describe(h)
            of_the_host += any(names_terminals.processes()[s].name == "openconsole" for s in names_terminals.shells_of(h))
        finally:
            desk.close(h)
    print(f"\n   {of_the_host} of 10 belonged to OpenConsole.exe")


def test_a_terminal_that_asks_for_a_password(reader, opens):
    h = opens(["conhost.exe", "cmd.exe", "/k", "set /p x=Password: "])
    desk.activate(h)
    assert until(lambda: (f := reader.focused(300)) and f["role"] == "terminal" and f["password"], 5)


def test_what_a_process_has_used(here):
    worker = subprocess.Popen([sys.executable, "-c", "while True: pass"])
    time.sleep(1.5)
    used = here.cpu_seconds(worker.pid)
    worker.kill()
    worker.wait()
    assert 0.3 < used < 3 and here.cpu_seconds(worker.pid) == 0 and here.cpu_seconds(2**22 + 1) == 0


# ------------------------------------------------------------------ for hours


def test_it_does_not_grow(reader, opens):
    """Every answer brings some hundred objects of another program. None may stay."""
    h = opens(["notepad.exe"], "Notepad")
    psutil = pytest.importorskip("psutil")
    process = psutil.Process(reader._worker.proc.pid)
    for _ in range(60):
        reader.snapshot({"xid": h}, 500)
    first, handles = process.memory_info().private, process.num_handles()
    threads = [threading.Thread(target=lambda: [reader.snapshot({"xid": h}, 500) for _ in range(75)]) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(LONGEST)
    more = process.memory_info().private - first
    print(f"\n   after 300 answers, 4 at a time: {more / 1e6:+.1f} MB of {first / 1e6:.0f}, {process.num_handles() - handles:+d} handles")
    assert process.is_running() and more < 15e6 and process.num_handles() - handles < 100


# ------------------------------------------------------------------ last: it does not go away again


def test_a_browser_that_greets_a_new_person(here):
    """Edge shows its welcome in a window without a title. Whoever insists on one takes it for still on its way, and starts it again and again."""
    apps = Apps(here)
    t = time.monotonic()
    got = apps.launch("เบราว์เซอร์", at=lambda screen: 0)
    assert until(lambda: not apps._begun, 25)
    its = [d for h in windows.clients() if (d := desk.describe(h)) and got["id"] in here.owners(d, here.programs())]
    print(f"\n   {got['name']} after {time.monotonic() - t:.1f} s: {[(d.app, d.title) for d in its]}")
    assert its and apps.launch("เบราว์เซอร์")["already_running"]
    assert {d.id for d in its} <= set(of_the_driver.clients()) and of_the_driver.clients() == windows.clients(), "the driver and the reader mean the same windows"
