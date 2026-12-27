"""Which windows there are and which are open menus, against a desktop that is only a list. The classes and styles are those that real machines have shown."""
import types

import pytest

from khubin.driver.win import names_terminals as terminals, names_windows as w, windows

CAPTION, TOOL, NO_ACTIVATE = w.CAPTION, w.TOOL, w.NO_ACTIVATE
EXPLORER, NOTEPAD, CALCULATOR, CONSOLE, OURS = 0x73, 0x20, 0x30, 0x60, 0x90


class Desktop:
    """Windows in the order of the stack, topmost first."""

    def __init__(self) -> None:
        self.all = {
            0x10: dict(cls="Shell_TrayWnd", title="", rect=(0, 1040, 1920, 40), ex=TOOL, pid=9),
            OURS: dict(cls="Khubin", title="Khubin", rect=(800, 0, 300, 50), ex=NO_ACTIVATE | TOOL),
            0x74: dict(cls="Microsoft.UI.Content.PopupWindowSiteBridge", title="PopupHost", rect=(700, 100, 314, 365), pid=9, owner=EXPLORER),
            0x62: dict(cls="#32768", title="", rect=(1300, 710, 150, 210), pid=66),
            0x21: dict(cls="#32768", title="", rect=(110, 130, 200, 300), pid=2, owner=NOTEPAD),
            0x22: dict(cls="#32770", title="Save as", rect=(200, 200, 600, 400), style=CAPTION, pid=2, owner=NOTEPAD),
            NOTEPAD: dict(cls="Notepad", title="Letter", rect=(100, 100, 900, 700), style=CAPTION, pid=2),
            0x32: dict(cls="Xaml_WindowedPopupClass", title="PopupHost", rect=(50, 50, 200, 200), pid=77),
            CALCULATOR: dict(cls="ApplicationFrameWindow", title="Calculator", rect=(0, 0, 400, 600), style=CAPTION, pid=3),
            0x31: dict(cls="ApplicationFrameWindow", title="Settings", rect=(0, 0, 800, 600), style=CAPTION, pid=3, cloaked=True),
            0x40: dict(cls="Chrome_WidgetWin_1", title="", rect=(0, 0, 1, 1), pid=4),
            0x41: dict(cls="Chrome_WidgetWin_1", title="Shop - Google Chrome", rect=(300, 0, 1500, 1000), style=CAPTION, pid=4, iconic=True),
            0x50: dict(cls="CASCADIA_HOSTING_WINDOW_CLASS", title="second", rect=(900, 300, 700, 500), style=CAPTION, pid=5),
            0x51: dict(cls="PseudoConsoleWindow", title="", rect=(0, 0, 0, 0), pid=51, owner=0x50, ex=TOOL | NO_ACTIVATE),
            0x52: dict(cls="PseudoConsoleWindow", title="", rect=(0, 0, 0, 0), pid=52, owner=0x50, ex=TOOL | NO_ACTIVATE, visible=False),
            CONSOLE: dict(cls="ConsoleWindowClass", title="Command Prompt", rect=(1200, 700, 400, 200), style=CAPTION, pid=6),
            0x70: dict(cls="Chrome_WidgetWin_1", title="", rect=(0, 620, 700, 400), pid=8),                     # Edge shows its welcome
            0x71: dict(cls="Helper", title="", rect=(0, 0, 10, 10), style=CAPTION, pid=8),
            EXPLORER: dict(cls="CabinetWClass", title="Documents", rect=(700, 100, 400, 500), style=CAPTION, pid=9),
            0x11: dict(cls="Progman", title="Program Manager", rect=(0, 0, 1920, 1080), pid=9)}
        self.front, self.busy = NOTEPAD, False

    def __getattr__(self, name: str):
        raise AssertionError(f"user32.{name} is not in the fake")

    def of(self, h, key, default=0):
        return self.all.get(h, {}).get(key, default)

    def write(self, buffer, text):
        buffer.value = text
        return len(text)

    def EnumWindows(self, proc, _): return any(not proc(h, 0) for h in list(self.all)) or 1
    def EnumChildWindows(self, h, proc, _): return proc(0x3F, 0)
    def IsWindowVisible(self, h): return self.of(h, "visible", h in self.all)
    def IsIconic(self, h): return self.of(h, "iconic", False)
    def GetClassNameW(self, h, buffer, n): return self.write(buffer, "Windows.UI.Core.CoreWindow" if h == 0x3F else self.of(h, "cls", ""))
    def GetWindowTextW(self, h, buffer, n): return self.write(buffer, self.of(h, "title", ""))
    def GetWindow(self, h, what): return self.of(h, "owner") or None
    def GetWindowLongPtrW(self, h, which): return self.of(h, "ex" if which == w.EX_STYLE else "style")
    def GetWindowThreadProcessId(self, h, pid): pid._obj.value = 77 if h == 0x3F else self.of(h, "pid", 1)
    def GetForegroundWindow(self): return self.front
    def GetAncestor(self, h, which): return h
    def IsHungAppWindow(self, h): return False
    def SendMessageTimeoutW(self, *a): return not self.busy

    def WindowFromPoint(self, p):
        return next((h for h, x in self.all.items() if not x.get("iconic") and not x.get("cloaked") and w.inside(x["rect"], p.x, p.y)), 0)


@pytest.fixture
def desktop(monkeypatch):
    d = Desktop()

    def attribute(h, which, out, size):
        if which == w.CLOAKED:
            out._obj.value = 2 if d.of(h, "cloaked", False) else 0
            return 0
        x, y, wide, high = d.all[h]["rect"]
        r = out._obj
        r.left, r.top, r.right, r.bottom = x, y, x + wide, y + high
        return 0
    d.GetWindowRect = lambda h, out: not attribute(h, w.VISIBLE_BOUNDS, out, 16)
    for m in (w, terminals):
        monkeypatch.setattr(m, "user32", d)
    monkeypatch.setattr(w, "dwmapi", types.SimpleNamespace(DwmGetWindowAttribute=attribute))
    return d


def test_the_list_is_what_a_person_would_say(desktop):
    assert w.clients() == [0x22, NOTEPAD, CALCULATOR, 0x41, 0x50, CONSOLE, 0x70, EXPLORER]
    assert [h for h in w.clients() if not w.is_shown(h)] == [0x41]


def test_who_has_the_keyboard(desktop):
    assert w.active() == NOTEPAD
    desktop.front = 0x21                            # an open menu that has taken it belongs to its window
    assert w.active() == NOTEPAD
    desktop.front = 0x10
    assert w.active() == 0


def test_the_menus_of_a_window(desktop):
    assert [h for h, _ in w.popups(NOTEPAD)] == [0x21]
    assert [h for h, _ in w.popups(CALCULATOR)] == [0x32], "it belongs to the program in the frame, not to the frame"
    assert [h for h, _ in w.popups(CONSOLE)] == [0x62, 0x21], "conhost.exe opens it, the window is that of the shell"
    assert [h for h, _ in w.popups(EXPLORER)] == [0x74], "the taskbar is of the same program and no menu of this window"
    assert w.above(CALCULATOR) == [(200, 200, 600, 400), (100, 100, 900, 700)]


def test_below_our_own_bar(desktop):
    assert w.top_at(850, 20) == OURS and w.top_at(850, 20, {OURS}) == 0x11


def test_who_does_not_answer_hangs(desktop):
    assert not w.hangs(NOTEPAD)
    desktop.busy = True
    assert w.hangs(NOTEPAD), "Windows itself says so only after five seconds"


def test_each_tab_of_a_terminal(desktop):
    assert terminals.shells_of(0x50) == [51, 52] and terminals.shells_of(CONSOLE) == [6]


def test_the_driver_and_the_reader_of_buttons_mean_the_same_windows(desktop, monkeypatch):
    """Both ask Windows themselves. The driver did not know the window without a title in which Edge shows its welcome: it waited for one that was there."""
    for name in ("user32", "dwmapi"):
        monkeypatch.setattr(windows, name, getattr(w, name))
    assert windows.clients() == w.clients() and 0x70 in windows.clients()
    assert windows.DESKTOP == w.DESKTOP and windows.OPENED == w.OPENED
    for front in desktop.all:
        desktop.front = front
        assert windows.active() == w.active(), hex(front)
