"""apps_win.py with the programs of a Thai Windows 11 and a desktop that is only a list: what is meant, what is started, whose window comes."""
from __future__ import annotations

import os
import threading
import time

import pytest

import fake_windows             # noqa: F401  puts the folder on the path
import apps_win
import programs_win
import windows_win
from apps_address import BadAddress, NoApp
from programs_win import entry

LOCAL, FILES, SYSTEM = r"C:\Users\me\AppData\Local", r"C:\Program Files", r"C:\Windows\System32"
ALL = [
    entry("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", "เครื่องคิดเลข", "", "", ""),
    entry("windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel", "การตั้งค่า", "", "", ""),
    entry("Microsoft.WindowsTerminal_8wekyb3d8bbwe!App", "เทอร์มินัล", "", "", ""),
    entry("{1AC14E77}\\cmd.exe", "พร้อมท์คำสั่ง", SYSTEM + r"\cmd.exe", "", "Command Prompt"),
    entry("{1AC14E77}\\WindowsPowerShell\\v1.0\\powershell.exe", "Windows PowerShell", SYSTEM + r"\WindowsPowerShell\v1.0\powershell.exe", "", "Windows PowerShell"),
    entry("Microsoft.WindowsNotepad_8wekyb3d8bbwe!App", "Notepad", "", "", ""),
    entry("Microsoft.Windows.Explorer", "ตัวสำรวจไฟล์", r"C:\Windows\explorer.exe", "", "File Explorer"),
    entry("{1AC14E77}\\Taskmgr.exe", "ตัวจัดการงาน", SYSTEM + r"\Taskmgr.exe", "", "Task Manager"),
    entry("Chrome", "Google Chrome", FILES + r"\Google\Chrome\Application\chrome.exe", "", "Google Chrome"),
    entry("MSEdge", "Microsoft Edge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "", "Microsoft Edge"),
    entry("Chrome._crx_agimnkijcaahngcdmfeangaknmldooml", "YouTube", FILES + r"\Google\Chrome\Application\chrome_proxy.exe", "--app-id=agimnkijcaahngcdmfeangaknmldooml", "YouTube"),
    entry("Microsoft.Office.EXCEL.EXE.15", "Excel", FILES + r"\Microsoft Office\root\Office16\EXCEL.EXE", "", "Excel"),
    entry("LINE.LINE", "LINE", LOCAL + r"\LINE\bin\LineLauncher.exe", "", "LINE"),
    entry("Microsoft.VisualStudioCode", "Visual Studio Code", LOCAL + r"\Programs\Microsoft VS Code\Code.exe", "", "Visual Studio Code"),
    entry("{7C5A40EF}\\LINE\\uninst.exe", "Uninstall LINE", LOCAL + r"\LINE\uninst.exe", "", "Uninstall LINE")]
FILE_OF = {"Notepad": FILES + r"\WindowsApps\Microsoft.WindowsNotepad_11\Notepad.exe", "LINE": LOCAL + r"\LINE\bin\current\LINE.exe"}


class Desk:
    """`shown`: (handle, program, class) of what is open. Whatever is started shows a window a moment later."""

    def __init__(self) -> None:
        self.shown: list = []
        self.started: list = []
        self.brought: list = []
        self.keyboard = True                        # a new window gets it
        self.as_terminal = False                    # consoles appear in Windows Terminal

    def window(self, h, name, cls="x"):
        p = next(p for p in ALL if p.english == name)
        return windows_win.Window(h, name, name, cls, p.id if p.packaged else "", 1, FILE_OF.get(name, p.target), (0, 0, 800, 600))

    def start(self, p, new=False):
        self.started.append((p.english, new))
        name = "Terminal" if self.as_terminal and "TerminalEmulator" in p.categories else p.english
        self.shown.insert(0 if self.keyboard else len(self.shown), self.window(100 + len(self.started), name, "CASCADIA_HOSTING_WINDOW_CLASS" if self.as_terminal else "x"))

    def activate(self, h, *_):
        self.brought.append(h)
        self.shown.sort(key=lambda w: w.xid != h)
        return True


@pytest.fixture(autouse=True)
def desk(monkeypatch):
    d = Desk()
    monkeypatch.setattr(programs_win, "programs", lambda fresh=False, all_={p.id: p for p in ALL}: all_)
    monkeypatch.setattr(programs_win, "start", d.start)
    monkeypatch.setattr(programs_win, "default_for", lambda t: {"x-scheme-handler/https": "MSEdge", "text/plain": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App", ".xlsx": "Microsoft.Office.EXCEL.EXE.15",
                                                                "inode/directory": "Microsoft.Windows.Explorer", ".html": "Microsoft.VisualStudioCode"}.get(t, ""))
    monkeypatch.setattr(programs_win, "in_apartment", lambda f, *a: d.started.append(a))
    monkeypatch.setattr(windows_win, "windows", lambda: list(d.shown))
    monkeypatch.setattr(windows_win, "clients", lambda: [w.xid for w in d.shown])
    monkeypatch.setattr(windows_win, "active", lambda: d.shown[0].xid if d.shown else 0)
    monkeypatch.setattr(windows_win, "activate", d.activate)
    monkeypatch.setattr(windows_win, "let_next_come_forward", lambda *a: None)
    monkeypatch.setattr(apps_win, "_book", None)
    monkeypatch.setattr(apps_win, "WITHOUT_KEYBOARD", 0.02)
    apps_win._begun.clear()
    yield d
    apps_win._begun.clear()
    for t in threading.enumerate():
        if t.name == "app comes":
            t.join(2)


@pytest.mark.parametrize("asked, meant", [
    ("เครื่องคิดเลข", "Calculator"), ("calculator", "Calculator"), ("ตั้งค่า", "Settings"), ("settings", "Settings"), ("การตั้งค่า", "Settings"), ("เทอร์มินัล", "Terminal"), ("terminal", "Terminal"),
    ("cmd", "Command Prompt"), ("command prompt", "Command Prompt"), ("พร้อมท์คำสั่ง", "Command Prompt"), ("powershell", "Windows PowerShell"), ("notepad", "Notepad"), ("โน้ตแพด", "Notepad"), ("file explorer", "File Explorer"),
    ("ไฟล์", "File Explorer"), ("task manager", "Task Manager"), ("ตัวจัดการงาน", "Task Manager"), ("โครม", "Google Chrome"), ("chrome", "Google Chrome"), ("edge", "Microsoft Edge"),
    ("เบราว์เซอร์", "Microsoft Edge"), ("excel", "Excel"), ("เอ็กเซล", "Excel"), ("line", "LINE"), ("ไลน์", "LINE"), ("youtube", "YouTube"), ("vs code", "Visual Studio Code")])
def test_what_people_say(asked, meant, desk):
    apps_win.launch(asked)
    assert desk.started == [(meant, False)]


def test_nothing_unrelated_is_started(desk):
    for asked in ("google", "report", "photoshop", "uninstall line"):
        with pytest.raises(NoApp):
            apps_win.launch(asked)
    assert not desk.started


def test_an_open_program_comes_to_the_front(desk):
    desk.shown = [desk.window(1, "Notepad"), desk.window(2, "LINE"), desk.window(3, "Google Chrome")]
    assert apps_win.launch("ไลน์") == {"name": "LINE", "id": "LINE.LINE", "already_running": True, "window_comes": False}
    assert desk.brought == [2] and not desk.started         # another file than the one that starts it
    assert apps_win.launch("new chrome")["window_comes"] and desk.started == [("Google Chrome", True)]


def test_asked_twice_while_it_is_starting(desk):
    apps_win._begun["Chrome"] = time.monotonic()
    apps_win.launch("chrome")
    assert not desk.started


def _until(condition, seconds=3.0):
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        time.sleep(0.01)
    return condition()


def test_its_window_gets_the_keyboard_when_the_person_still_waits_for_it(desk):
    desk.shown, desk.keyboard = [desk.window(1, "Notepad")], False
    apps_win.launch("excel", at=lambda: "the same")
    assert _until(lambda: desk.brought == [101]) and "Microsoft.Office.EXCEL.EXE.15" not in apps_win._begun
    desk.brought.clear()
    seen = iter(range(100))
    apps_win.launch("line", at=lambda: next(seen))                      # they have gone on with something else
    assert _until(lambda: "LINE.LINE" not in apps_win._begun)
    time.sleep(0.1)
    assert not desk.brought


def test_a_console_may_come_in_windows_terminal(desk):
    desk.as_terminal, desk.keyboard = True, False
    desk.shown = [desk.window(1, "Notepad")]
    apps_win.launch("cmd", at=lambda: 0)
    assert _until(lambda: desk.brought == [101])


def test_what_cannot_be_started_says_so(desk, monkeypatch):
    def refuse(p, new=False):
        raise programs_win.NotStarted(p.id, 2)
    monkeypatch.setattr(programs_win, "start", refuse)
    with pytest.raises(NoApp):
        apps_win.launch("excel")
    assert not apps_win._begun                      # it may be tried again at once


def test_addresses_and_files(desk, monkeypatch):
    monkeypatch.setattr(programs_win, "may_open", lambda path: "programs are not started this way" if path.endswith(".exe") else "")
    monkeypatch.setattr(os.path, "realpath", lambda p: p)
    desk.shown = [desk.window(3, "Microsoft Edge")]
    got = apps_win.open_url("example.com/ใบเสนอราคา")
    assert got == {"name": "Microsoft Edge", "id": "MSEdge", "already_running": True, "window_comes": False} and desk.brought == [3]
    assert desk.started.pop() == ("https://example.com/%E0%B9%83%E0%B8%9A%E0%B9%80%E0%B8%AA%E0%B8%99%E0%B8%AD%E0%B8%A3%E0%B8%B2%E0%B8%84%E0%B8%B2",)
    for address in (r"C:\Users\me\Documents\ราคา 1.xlsx", "file:///C:/Users/me/Documents/%E0%B8%A3%E0%B8%B2%E0%B8%84%E0%B8%B2%201.xlsx"):
        assert apps_win.open_url(address)["name"] == "Excel" and desk.started.pop() == (r"C:\Users\me\Documents\ราคา 1.xlsx",)
    apps_win.open_url(r"C:\Users\me\page.html")     # the editor has made itself the program for pages; a browser shows it all the same
    assert desk.started.pop() == (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r'"C:\Users\me\page.html"')
    assert apps_win.open_url(r"C:\Users\me\drawing.dwg")["name"] == ".dwg"                # Windows may know more than we do
    for bad in (r"C:\Users\me\run.exe", "file://server/share/x.txt", r"\\server\share\x.txt", "javascript:alert(1)", "https://bank.com@other.com/", "ms-settings:display"):
        with pytest.raises(BadAddress):
            apps_win.open_url(bad)
