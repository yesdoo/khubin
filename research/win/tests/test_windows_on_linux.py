"""windows_win.py and the finding of tabs in terminals_win.py against a desktop that is only a list."""
from __future__ import annotations

import types

import pytest

import fake_windows             # noqa: F401  puts the folder on the path
import programs_win
import terminals_win
import windows_win as w

CAPTION, TOOL, NO_ACTIVATE = w.CAPTION, w.TOOL, w.NO_ACTIVATE


class Desktop:
    """Windows in the order of the stack, topmost first."""

    def __init__(self) -> None:
        self.all = {
            0x10: dict(cls="Shell_TrayWnd", title="", rect=(0, 1040, 1920, 40), ex=TOOL),
            0x90: dict(cls="Tandem", title="Tandem", rect=(800, 0, 300, 50), ex=NO_ACTIVATE | TOOL),
            0x21: dict(cls="#32768", title="", rect=(110, 130, 200, 300), pid=2, owner=0x20),
            0x22: dict(cls="#32770", title="Save as", rect=(200, 200, 600, 400), style=CAPTION, pid=2, owner=0x20),
            0x20: dict(cls="Notepad", title="Letter", rect=(100, 100, 900, 700), style=CAPTION, pid=2),
            0x32: dict(cls="Xaml_WindowedPopupClass", title="PopupHost", rect=(50, 50, 200, 200), pid=77),
            0x30: dict(cls="ApplicationFrameWindow", title="Calculator", rect=(0, 0, 400, 600), style=CAPTION, pid=3),
            0x31: dict(cls="ApplicationFrameWindow", title="Settings", rect=(0, 0, 800, 600), style=CAPTION, pid=3, cloaked=True),
            0x40: dict(cls="Chrome_WidgetWin_1", title="", rect=(0, 0, 1, 1), pid=4),
            0x41: dict(cls="Chrome_WidgetWin_1", title="Shop - Google Chrome", rect=(300, 0, 1500, 1000), style=CAPTION, pid=4, iconic=True),
            0x50: dict(cls="CASCADIA_HOSTING_WINDOW_CLASS", title="second", rect=(900, 300, 700, 500), style=CAPTION, pid=5),
            0x51: dict(cls="PseudoConsoleWindow", title="", rect=(0, 0, 0, 0), pid=51, owner=0x50, ex=TOOL | NO_ACTIVATE),
            0x52: dict(cls="PseudoConsoleWindow", title="", rect=(0, 0, 0, 0), pid=52, owner=0x50, ex=TOOL | NO_ACTIVATE, visible=False),
            0x60: dict(cls="ConsoleWindowClass", title="C:\\Python\\python.exe", rect=(1200, 700, 400, 200), style=CAPTION, pid=6),
            0x61: dict(cls="ConsoleWindowClass", title="Command Prompt", rect=(1200, 750, 400, 200), style=CAPTION, pid=7),
            0x11: dict(cls="Progman", title="Program Manager", rect=(0, 0, 1920, 1080))}
        self.front, self.poked, self.hidden_child = 0x20, False, 77

    def __getattr__(self, name: str):
        raise AssertionError(f"user32.{name} is not in the fake")

    def of(self, h, key, default=0):
        return self.all.get(h, {}).get(key, default)

    def EnumWindows(self, proc, _):
        for h in list(self.all):
            if not proc(h, 0):
                break
        return 1

    def EnumChildWindows(self, h, proc, _):
        proc(0x3F, 0)
        return 1

    def IsWindow(self, h): return h in self.all
    def IsWindowVisible(self, h): return h in self.all and self.of(h, "visible", True)
    def IsIconic(self, h): return self.of(h, "iconic", False)
    def GetClassNameW(self, h, buffer, n): buffer.value = "Windows.UI.Core.CoreWindow" if h == 0x3F else self.of(h, "cls", "")
    def GetWindowTextW(self, h, buffer, n): buffer.value = self.of(h, "title", "")
    def GetWindow(self, h, what): return self.of(h, "owner") or None
    def GetWindowLongPtrW(self, h, which): return self.of(h, "ex" if which == w.EX_STYLE else "style")
    def GetWindowThreadProcessId(self, h, pid): pid._obj.value = self.hidden_child if h == 0x3F else self.of(h, "pid", 1)
    def GetForegroundWindow(self): return self.front
    def GetAncestor(self, h, which): return h
    def GetLastActivePopup(self, h): return 0x22 if h == 0x20 and 0x22 in self.all else h
    def ShowWindowAsync(self, h, how): self.all[h]["iconic"] = False
    def SendInput(self, n, what, size): self.poked = True; return 1
    def WindowFromPoint(self, p): return next((h for h, x in self.all.items() if not x.get("iconic") and not x.get("cloaked") and w.inside(x["rect"], p.x, p.y)), 0)
    def SendMessageTimeoutW(self, h, message, a, b, how, ms, out): out._obj.value = w.CLOSE_BUTTON if h == 0x30 and (b & 0xFFFF) > 360 and b >> 16 < 30 else 1; return 1

    def SetForegroundWindow(self, h):
        """The person has used the keyboard last: Windows refuses, unless the last input came from us."""
        if self.poked:
            self.front, self.poked = h, False
        return 1                                    # and it says that all is well either way


@pytest.fixture
def desktop(monkeypatch):
    d = Desktop()

    def attribute(h, which, out, size):
        if which == w.CLOAKED:
            out._obj.value = 2 if d.of(h, "cloaked", False) else 0
            return 0
        x, y, ww, wh = d.all[h]["rect"]
        r = out._obj
        r.left, r.top, r.right, r.bottom = x, y, x + ww, y + wh
        return 0

    def bounds(h, out):
        attribute(h, w.VISIBLE_BOUNDS, out, 16)
        return 1
    d.GetWindowRect = bounds
    for m in (w, terminals_win):
        monkeypatch.setattr(m, "user32", d)
    monkeypatch.setattr(w, "dwmapi", types.SimpleNamespace(DwmGetWindowAttribute=attribute))
    monkeypatch.setattr(programs_win, "path_of", lambda pid: {2: r"C:\Windows\System32\notepad.exe", 77: r"C:\x\CalculatorApp.exe", 4: r"C:\x\chrome.exe",
                                                                  6: r"C:\Python\python.exe", 7: r"C:\Windows\System32\cmd.exe"}.get(pid, ""))
    monkeypatch.setattr(programs_win, "id_of_window", lambda h: "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App" if h == 0x30 else "")
    monkeypatch.setattr(programs_win, "id_of_process", lambda pid: "")
    monkeypatch.setattr(programs_win, "described", lambda path: "Python" if path.endswith("python.exe") else "")
    programs_win.name_of.cache_clear()
    return d


def test_the_list_is_what_a_person_would_say(desktop):
    assert [h for h in w.clients()] == [0x22, 0x20, 0x30, 0x41, 0x50, 0x60, 0x61]
    assert [h for h in w.clients() if w.is_shown(h)] == [0x22, 0x20, 0x30, 0x50, 0x60, 0x61]
    assert [(x.title, x.app, x.pid) for x in w.windows()][:3] == [("Save as", "Notepad", 2), ("Letter", "Notepad", 2), ("Calculator", "Calculator", 77)]


def test_a_console_says_that_it_is_one(desktop):
    assert [w.describe(h).app for h in (0x60, 0x61)] == ["Python (console)", "Command Prompt"]


def test_who_has_the_keyboard(desktop):
    assert w.active() == 0x20
    desktop.front = 0x21                            # an open menu that has taken it belongs to its window
    assert w.active() == 0x20
    desktop.front = 0x10
    assert w.active() == 0


def test_menus_of_a_window(desktop):
    assert w.popups(0x20) == [(0x21, (110, 130, 200, 300))]
    assert w.popups(0x30) == [(0x32, (50, 50, 200, 200))]       # it belongs to the program in the frame, not to the frame
    assert w.above(0x30, {0x90}) == [(200, 200, 600, 400), (100, 100, 900, 700)]


def test_below_our_own_bar(desktop):
    assert w.top_at(850, 20) == 0x90 and w.top_at(850, 20, {0x90}) == 0x11
    assert w.on_dock(500, 1050) and not w.on_dock(500, 500)
    desktop.all = {0x91: dict(cls="Tandem", title="", rect=(0, 0, 1920, 1080), ex=TOOL), **desktop.all}         # our drawings lie over everything
    assert not w.on_dock(500, 1050) and w.on_dock(500, 1050, {0x91})
    assert not w.closed_by(1590, 310, 1.0) and w.closed_by(1590, 310, 1.0, {0x91}) == 0x50


def test_which_window_a_click_closes(desktop):
    assert w.closed_by(380, 10, 1.0) == 0x30        # it says so itself
    assert w.closed_by(1590, 310, 1.0) == 0x50      # its corner
    assert w.closed_by(1000, 500, 1.0) == 0


def test_bringing_forward_needs_the_poke(desktop):
    assert not w.activate(0x30, 0.05, poke=lambda: None)
    assert w.activate(0x30) and desktop.front == 0x30
    assert w.activate(0x41) and not desktop.all[0x41]["iconic"]
    assert w.activate(0x20) and desktop.front == 0x22       # its open question


def test_each_tab_of_a_terminal(desktop, monkeypatch):
    assert terminals_win.shells_of(0x50) == [51, 52]
    monkeypatch.setattr(terminals_win, "attached", lambda pid: ([pid], {51: "first", 52: "second"}[pid]))
    monkeypatch.setattr(terminals_win, "processes", lambda: {51: terminals_win.Process(5, "python"), 52: terminals_win.Process(5, "powershell")})
    assert terminals_win.in_front(0x50, lambda: "PS C:\\> ") == ""
    monkeypatch.setattr(terminals_win, "attached", lambda pid: ([pid], "second"))
    assert terminals_win.in_front(0x50, lambda: "PS C:\\> ") is None         # two tabs with one title: nobody can tell
