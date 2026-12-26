"""What can be proven without Windows: calls, strings and references of COM, the walk through a window, what is never asked, which program a
window belongs to, what runs in a terminal. Run with pytest."""
from __future__ import annotations

import gc
import sys
import threading
import time
import types

import pytest

import fake_windows as fw
from fake_windows import Automation, Control, Fake
import a11y_choose
import com
import login_win
import programs_win
import terminals_win
import uia
import uia_tree
import uia_worker
import windows_win
from uia import T
from a11y_roles import R, S

WINDOW, POPUP, OURS = 0x100, 0x200, 0x900


@pytest.fixture(autouse=True)
def desktop(monkeypatch):
    """One program window, whose place and class can be changed."""
    d = types.SimpleNamespace(cls={WINDOW: "Notepad", POPUP: "#32768", OURS: "Tandem"}, rect={WINDOW: (0, 0, 1000, 800), POPUP: (300, 100, 200, 300)}, popups=[], above=[],
                              top=WINDOW, front=WINDOW, sent=[], count=0)
    monkeypatch.setattr(windows_win, "class_of", lambda h: d.cls.get(h, ""))
    monkeypatch.setattr(windows_win, "visible_rect", lambda h: d.rect.get(h))
    monkeypatch.setattr(windows_win, "popups", lambda h, skip=(): d.popups)
    monkeypatch.setattr(windows_win, "above", lambda h, skip=(): d.above)
    monkeypatch.setattr(windows_win, "hangs", lambda h: False)
    monkeypatch.setattr(windows_win, "top_at", lambda x, y, skip=(): d.top if d.top not in skip else WINDOW)
    monkeypatch.setattr(windows_win, "active", lambda: d.front)
    monkeypatch.setattr(windows_win, "clients", lambda: [OURS, WINDOW])
    monkeypatch.setattr(windows_win, "is_shown", lambda h: True)
    monkeypatch.setattr(windows_win, "is_program", lambda h: h in (WINDOW, OURS))
    monkeypatch.setattr(windows_win, "describe", lambda h: windows_win.Window(h, "Letter - Notepad", "Notepad", d.cls[h], "", 4242, r"C:\Windows\notepad.exe", d.rect[h]))
    user32 = types.SimpleNamespace(GetForegroundWindow=lambda: d.front, GetDpiForWindow=lambda h: 96, EnumChildWindows=lambda *a: 1, WindowFromPoint=lambda p: WINDOW,
                                   SendMessageTimeoutW=lambda *a: d.sent.append(a[:4]) or _count(a[-1], d.count))
    for module in (uia_worker, uia_tree):
        monkeypatch.setattr(module, "user32", user32)
    fw.failures.clear()
    Control.trips = 0
    yield d
    gc.collect()
    assert not fw.failures


def _count(out, count):
    if out is not None:
        out._obj.value = count
    return 1


def soon(seconds=0.5):
    return time.monotonic() + seconds


def snapshot(root, focus=None, limit=60, seconds=0.5, **more):
    Automation(root, focus)
    worker = uia_worker.Worker()
    return worker.snapshot(soon(seconds), WINDOW, limit, [OURS]), worker


# ------------------------------------------------------------------ COM itself


def test_strings_and_references_come_back():
    root = Control(T.WINDOW, "ใบเสนอราคา", (0, 0, 1000, 800), [Control(T.BUTTON, "ส่ง", (10, 10, 50, 20)), Control(T.EDIT, "ชื่อ:", (10, 40, 90, 20), VALUE="สมชาย", READ_ONLY=False)])
    found, worker = snapshot(root)
    assert [(e["role"], e["name"], e["state"]) for e in found] == [("button", "ส่ง", ""), ("field", "ชื่อ", '"สมชาย"')]
    worker.hands.shutdown()
    del worker
    gc.collect()
    assert not fw.strings, "a string was never freed"
    left = [(o.interface.__name__, getattr(o, "name", ""), o.references) for o, _ in fw.kept if o.references > 0 and o is not fw.OS.created[uia.CUIAutomation8]]
    assert not left, "a reference was never given back"


def test_an_error_becomes_an_exception_that_says_where():
    e = uia.Element(Control(T.BUTTON, gone=True).lend())
    with pytest.raises(com.ComError, match="Element.BuildUpdatedCache: 0x80040201") as caught:
        e.BuildUpdatedCache(None)
    assert caught.value.hresult == uia.GONE


def test_every_kind_of_value():
    e = uia.Element(Control(T.SLIDER, RANGE_VALUE=37.5, TOGGLED=1, SELECTED=True, VALUE="a", EXPANDED=0).lend())
    P = uia.P
    assert [e.value(p) for p in (P.RANGE_VALUE, P.TOGGLED, P.SELECTED, P.VALUE, P.EXPANDED, P.READ_ONLY)] == [37.5, 1, True, "a", 0, None]


def test_a_callback_is_a_real_object():
    got = []
    c = com.Callback("c270f6b5-5c69-4290-9745-7a7f97169468", [com.PTR], got.append)           # IUIAutomationFocusChangedEventHandler
    outside = com.IUnknown(c.ptr)
    seen = outside.query(type("Focus", (com.IUnknown,), {"IID": "c270f6b5-5c69-4290-9745-7a7f97169468", "Handle": com.method(3, com.PTR)}))
    seen.Handle(1234)
    assert got == [1234]
    with pytest.raises(com.ComError):
        outside.query(uia.Element)
    del seen, outside                                       # Windows lets go of it before we do


# ------------------------------------------------------------------ a window


def test_roles_and_states():
    root = Control(T.WINDOW, "Settings", (0, 0, 1000, 800), [
        Control(T.MENU_BAR, "", (0, 0, 1000, 20), [Control(T.MENU_ITEM, "File", (0, 0, 40, 20), EXPANDED=0)]),
        Control(T.CHECK_BOX, "Wrap", (10, 40, 90, 20), TOGGLED=1), Control(T.BUTTON, "Bold", (110, 40, 90, 20), TOGGLED=0),
        Control(T.BUTTON, "Wi-Fi", (210, 40, 90, 20), TOGGLED=1, cls="ToggleSwitch"), Control(T.RADIO, "Left", (310, 40, 90, 20), SELECTED=True),
        Control(T.TAB_ITEM, "General", (10, 70, 90, 20), SELECTED=True), Control(T.COMBO_BOX, "Font", (110, 70, 90, 20), VALUE="Arial", EXPANDED=0),
        Control(T.SLIDER, "Volume", (210, 70, 90, 20), RANGE_VALUE=40.0), Control(T.LINK, "Help", (310, 70, 90, 20)),
        Control(T.BUTTON, "Save", (410, 70, 90, 20), enabled=False), Control(T.EDIT, "Path", (510, 70, 90, 20), VALUE="C:\\", READ_ONLY=True),
        Control(T.LIST, "", (10, 100, 400, 200), [Control(T.LIST_ITEM, "One", (10, 100, 400, 20), SELECTED=True), Control(T.LIST_ITEM, "only text", (10, 120, 400, 20), focusable=False)]),
        Control(T.CUSTOM, "nothing", (10, 400, 50, 50)), Control(T.TEXT, "just words", (10, 460, 50, 20), focusable=False)])
    found, _ = snapshot(root)
    assert {(e["role"], e["name"]): e["state"] for e in found} == {
        ("menu", "File"): "", ("checkbox", "Wrap"): "checked", ("toggle button", "Bold"): "", ("switch", "Wi-Fi"): "checked", ("radio button", "Left"): "selected checked",
        ("tab", "General"): "selected", ("combo box", "Font"): '"Arial"', ("slider", "Volume"): '"40"', ("link", "Help"): "", ("button", "Save"): "disabled",
        ("field", "Path"): 'read-only "C:\\"', ("list item", "One"): "selected"}


def test_a_number_box_and_a_menu_as_winui_makes_them():
    """The field is inside the spinner there; the old arrows of Windows stand beside it and have nothing to offer."""
    arrows = [Control(T.BUTTON, "Increase", (170, 10, 30, 20)), Control(T.BUTTON, "Decrease", (200, 10, 30, 20))]
    root = Control(T.WINDOW, "", (0, 0, 1000, 800), [
        Control(T.SPINNER, "Copies", (10, 10, 220, 20), [Control(T.EDIT, "Copies", (10, 10, 160, 20), VALUE="3", READ_ONLY=False), *arrows], RANGE_VALUE=3.0),
        Control(T.EDIT, "Pages", (10, 50, 100, 20), VALUE="7", READ_ONLY=False), Control(T.SPINNER, "", (110, 50, 16, 20), [Control(T.BUTTON, "More", (110, 50, 16, 10))]),
        Control(T.SPINNER, "Rows", (10, 90, 220, 20), VALUE="12", READ_ONLY=False),
        Control(T.MENU, "", (500, 10, 200, 100), [Control(T.MENU_ITEM, "Word wrap", (500, 10, 200, 30), TOGGLED=1), Control(T.MENU_ITEM, "Large", (500, 40, 200, 30), SELECTED=True),
                                                  Control(T.MENU_ITEM, "Print", (500, 70, 200, 30))])])
    found, _ = snapshot(root)
    assert sorted((e["role"], e["name"], e["state"]) for e in found) == [
        ("field", "Copies", '"3"'), ("field", "Pages", '"7"'), ("menu item", "Large", "selected checked"), ("menu item", "Print", ""), ("menu item", "Word wrap", "checked"),
        ("number field", "Rows", '"12"')]


def test_nobody_asks_for_a_password():
    """The fake notes a failure when somebody asks for its value; the fixture looks at that."""
    root = Control(T.WINDOW, "", (0, 0, 1000, 800), [
        Control(T.EDIT, "Secret", (10, 10, 90, 20), password=True, VALUE="hunter2", READ_ONLY=False),
        Control(T.TEXT, "Password:", (10, 40, 60, 20), focusable=False), Control(T.EDIT, "", (80, 40, 90, 20), VALUE="hunter2", READ_ONLY=False),
        Control(T.EDIT, "Code", (10, 70, 90, 20), VALUE="•••••", READ_ONLY=False)])
    found, _ = snapshot(root)
    assert [(e["role"], e["name"], e["state"]) for e in found] == [("password field", "Secret", ""), ("password field", "Password", ""), ("password field", "Code", "")]


def test_a_menu_lies_over_the_window(desktop):
    desktop.popups = [(POPUP, desktop.rect[POPUP])]
    window = Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.BUTTON, "hidden", (310, 110, 50, 20)), Control(T.BUTTON, "free", (10, 10, 50, 20))])
    menu = Control(T.MENU, "", desktop.rect[POPUP], [Control(T.MENU_ITEM, "Cut", (300, 100, 200, 20)), Control(T.MENU_ITEM, "Copy", (300, 120, 200, 20))])
    a = Automation(window)
    a.does["ElementFromHandleBuildCache"] = lambda h, r: menu if h == POPUP else window
    assert [e["name"] for e in uia_worker.Worker().snapshot(soon(), WINDOW, 60, [])] == ["Cut", "Copy", "free"]


def test_what_is_scrolled_away_and_what_is_covered(desktop):
    desktop.above = [(500, 0, 500, 800)]
    rows = [Control(T.LIST_ITEM, f"row {i}", (0, 100 + 20 * i, 400, 20), offscreen=i > 9) for i in range(30)]
    root = Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.LIST, "", (0, 100, 400, 200), rows), Control(T.BUTTON, "under another window", (600, 10, 50, 20))])
    found, _ = snapshot(root)
    assert [e["name"] for e in found] == [f"row {i}" for i in range(10)]


@pytest.mark.parametrize("how", ["grid", "libreoffice", "old list"])
def test_an_endless_table_is_never_listed(desktop, how):
    cells = [Control(T.DATA_ITEM, f"line {i}", (0, 100 + 24 * i, 400, 24)) for i in range(8)]
    table = Control(T.DATA_GRID if how != "old list" else T.LIST, "", (0, 100, 400, 192), cells, **({"ROWS": 1048576, "COLUMNS": 16384} if how == "grid" else {}))
    table.does["FindAllBuildCache"] = lambda *a: fw.failures.append("somebody listed the table")
    desktop.cls[WINDOW] = "SALFRAME" if how == "libreoffice" else "Notepad"
    if how == "old list":
        desktop.cls[0x55] = "WindowsForms10.SysListView32.app.0.1a8c1fa_r3_ad1"
        desktop.count = 90000
        table.does["get_CachedNativeWindowHandle"] = lambda: 0x55
    found, _ = snapshot(Control(T.WINDOW, "", (0, 0, 1000, 800), [table]))
    assert [e["name"] for e in found] == [f"line {i}" for i in range(8)]


def test_the_time_is_kept_when_a_program_is_slow():
    kids = [Control(T.PANE, "", (0, 0, 900, 700), [Control(T.BUTTON, f"b{i}", (10 * i, 10, 9, 9))], slow=0.05) for i in range(40)]
    begun = time.monotonic()
    found, _ = snapshot(Control(T.WINDOW, "", (0, 0, 1000, 800), kids), seconds=0.13)
    assert time.monotonic() - begun < 0.2
    assert 0 < len(found) < 40                              # what it has got by then


def test_a_part_that_vanishes_takes_nothing_else_with_it():
    root = Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.PANE, "", (0, 0, 500, 500), [Control(T.BUTTON, "lost", (1, 1, 9, 9))], gone=True), Control(T.BUTTON, "left", (600, 1, 90, 20))])
    assert [e["name"] for e in snapshot(root)[0]] == ["left"]


def test_a_long_list_costs_one_question():
    rows = [Control(T.LIST_ITEM, f"mail {i}", (0, 20 * i, 400, 20), [Control(T.TEXT, "x", (0, 20 * i, 10, 10))]) for i in range(39)]
    Control.trips = 0
    found, worker = snapshot(Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.LIST, "", (0, 0, 400, 780), rows)]))
    assert len(found) == 39 and Control.trips < 2 + 39 + 3       # the window, the list, and once about each line


# ------------------------------------------------------------------ web pages


def page_of(kids, **more):
    return Control(T.WINDOW, "Shop - Google Chrome", (0, 0, 1000, 800), [
        Control(T.TOOL_BAR, "", (0, 0, 1000, 50), [Control(T.EDIT, "Address", (100, 10, 500, 30), VALUE="shop.example", READ_ONLY=False)]),
        Control(T.DOCUMENT, "Shop", (0, 50, 1000, 750), kids, framework="Chrome", **more)])


def boxed(control, times):
    for _ in range(times):
        control = Control(T.GROUP, "", control.box, [control], focusable=False)
    return control


def test_a_deep_page_is_walked_first_and_searched_later(desktop):
    desktop.cls[WINDOW] = "Chrome_WidgetWin_1"
    root = page_of([boxed(Control(T.BUTTON, f"Buy {i}", (10, 60 + 30 * i, 90, 20)), 12) for i in range(8)])
    first, worker = snapshot(root)
    assert [e["name"] for e in first] == ["Address", *(f"Buy {i}" for i in range(8))]
    walked, Control.trips = Control.trips, 0
    worker.searches.try_due(worker.client)
    assert Control.trips == 1
    Control.trips = 0
    assert worker.snapshot(soon(), WINDOW, 60, []) == first
    assert Control.trips < 4 + 2 * len(first) < walked       # the window, its bar, one search, and what the nine contain


def test_a_page_that_takes_long_is_never_searched_while_somebody_waits(desktop):
    desktop.cls[WINDOW] = "Chrome_WidgetWin_1"
    root = page_of([Control(T.BUTTON, "Buy", (10, 60, 90, 20))])
    _, worker = snapshot(root)
    document = root.kids[1]
    document.slow = 0.12
    worker.searches.try_due(worker.client)
    document.slow = 0
    document.does["FindAllBuildCache"] = lambda scope, c, r: fw.failures.append("searched") if scope == uia.DESCENDANTS else document._found(scope)
    assert [e["name"] for e in worker.snapshot(soon(0.14), WINDOW, 60, [])] == ["Address", "Buy"]


@pytest.mark.parametrize("searched", [False, True])
def test_a_dialog_on_a_page_hides_what_is_behind_it(desktop, searched):
    root = page_of([Control(T.BUTTON, "behind", (300, 300, 50, 20)), Control(T.BUTTON, "beside", (10, 60, 50, 20)),
                    Control(T.WINDOW, "Really?", (200, 200, 400, 300), [Control(T.BUTTON, "Yes", (310, 310, 50, 20)), Control(T.BUTTON, "No", (400, 310, 50, 20))])])
    found, worker = snapshot(root)
    if searched:
        worker.searches.try_due(worker.client)
        found = worker.snapshot(soon(), WINDOW, 60, [])
    assert [e["name"] for e in found] == ["Yes", "No", "Address", "beside"]


def test_the_buttons_in_the_rows_of_a_long_table(desktop):
    rows = [Control(T.DATA_ITEM, f"Order {i}", (0, 100 + 24 * i, 900, 24), [boxed(Control(T.CHECK_BOX, f"Select {i}", (5, 102 + 24 * i, 16, 16), TOGGLED=0), 3)],
                    offscreen=i > 24, focusable=False) for i in range(400)]
    root = page_of([Control(T.TABLE, "", (0, 100, 900, 600), rows, focusable=False, ROWS=400, COLUMNS=9)])
    Control.trips = Control.walked = 0
    found, _ = snapshot(root)
    assert sum(e["role"] == "checkbox" for e in found) == 25
    assert Control.walked < 600                              # nothing in the 375 rows out of sight


def test_the_conditions_travel_as_they_should():
    a = Automation(Control(T.WINDOW, ""))
    uia_worker.Worker()
    assert a.conditions[0] == (uia.P.TYPE, com.VT_I4, T.BUTTON) and a.conditions[-1] == (uia.P.OFFSCREEN, com.VT_BOOL, 0) and len(a.conditions) == len(uia.SOUGHT) + 1


def test_a_dialog_is_not_listed_twice(desktop):
    """It has a window of its own, and stands in the tree of the window that it belongs to as well."""
    ok = [Control(T.BUTTON, "OK", (320, 340, 80, 30)) for _ in range(2)]
    desktop.popups = [(POPUP, desktop.rect[POPUP])]
    menu = Control(T.MENU, "", desktop.rect[POPUP], [ok[0]])
    window = Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.WINDOW, "", desktop.rect[POPUP], [ok[1]])])
    a = Automation(window)
    a.does["ElementFromHandleBuildCache"] = lambda h, r: menu if h == POPUP else window
    assert [e["name"] for e in uia_worker.Worker().snapshot(soon(), WINDOW, 60, [])] == ["OK"]


def test_a_letter_is_no_page_and_nobody_looks_into_it():
    letter = Control(T.DOCUMENT, "Text editor", (0, 50, 1000, 700), [Control(T.LINK, f"link {i}", (0, 60, 50, 20)) for i in range(5)], READ_ONLY=False)
    letter.does["FindAllBuildCache"] = lambda *a: fw.failures.append("somebody looked into the letter")
    found, _ = snapshot(Control(T.WINDOW, "", (0, 0, 1000, 800), [letter]))
    assert [(e["role"], e["name"]) for e in found] == [("document", "Text editor")]


def test_a_terminal_is_listed_as_one(desktop):
    desktop.cls[WINDOW] = "CASCADIA_HOSTING_WINDOW_CLASS"
    found, _ = snapshot(Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.TAB_ITEM, "PowerShell", (0, 0, 200, 40), SELECTED=True),
                                                                  Control(T.TEXT, "PowerShell", (0, 40, 1000, 760), cls="TermControl")]))
    assert [(e["role"], e["name"], e["state"]) for e in found] == [("tab", "PowerShell", "selected"), ("terminal", "PowerShell", "")]


def test_an_old_electron_program_is_a_browser_too(desktop):
    """Windows translates for it then, and does not call it Chrome."""
    desktop.cls[WINDOW] = "Chrome_WidgetWin_1"
    page = Control(T.DOCUMENT, "Chat", (0, 0, 1000, 800), [Control(T.BUTTON, "Send", (10, 60, 90, 20))], framework="Win32")
    assert [e["name"] for e in snapshot(Control(T.WINDOW, "", (0, 0, 1000, 800), [page]))[0]] == ["Send"]


# ------------------------------------------------------------------ one thing


def test_a_point(desktop):
    link = Control(T.LINK, "Sign in", (100, 100, 200, 40), [Control(T.TEXT, "Sign in", (110, 105, 60, 20), focusable=False)])
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.DOCUMENT, "Bank", (0, 50, 1000, 750), [link], framework="Chrome")]))
    worker = uia_worker.Worker()
    assert worker.at(soon(0.08), 115, 110, [OURS]) == {"role": "link", "name": "Sign in", "app": "Notepad", "window": "Letter - Notepad", "password": False, "editable": False}
    desktop.top = OURS                                      # our bar lies over it: it is found by walking
    assert worker.at(soon(0.08), 115, 110, [OURS])["name"] == "Sign in"


def test_a_page_cannot_call_its_button_a_box_to_tick():
    fake = Control(T.CHECK_BOX, "Delete account", (0, 0, 99, 20), [Control(T.TEXT, "Delete account", (0, 0, 90, 20))], framework="Chrome", aria="checkbox", TOGGLED=0)
    real = Control(T.CHECK_BOX, "I agree", (0, 40, 99, 20), framework="Chrome", aria="checkbox", TOGGLED=0)
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [fake, real]))
    worker = uia_worker.Worker()
    fake.at = real.at = lambda x, y: None if False else (fake if y < 20 else real)
    assert [worker.at(soon(0.08), 5, y, [])["role"] for y in (5, 45)] == ["button", "checkbox"]


def test_looking_ahead_goes_on_after_a_mishap(desktop, monkeypatch, capsys):
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800)))
    worker, met = uia_worker.Worker(), []
    fronts = iter([0x500, 0x501, 0x501, 0x502])
    done = threading.Event()

    def active():
        h = next(fronts, None)
        if h is None:
            done.set()
            threading.Event().wait()                        # for ever: the test is over
        if h == 0x501 and 0x501 not in met:
            met.append(h)
            raise RuntimeError("dictionary changed size during iteration")
        return h
    monkeypatch.setattr(uia_worker.windows_win, "active", active)
    monkeypatch.setattr(worker, "_meet", met.append)
    threading.Thread(target=worker.look_ahead, daemon=True).start()
    assert done.wait(5) and met == [0x500, 0x501, 0x501, 0x502]
    assert "could not look ahead" in capsys.readouterr().err


def test_what_has_the_keyboard_while_ours_has_it(desktop):
    field = Control(T.EDIT, "PIN", (0, 0, 90, 20), password=True, focus=True)
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [field]), field)
    worker = uia_worker.Worker()
    worker.note(0)                                          # the driver has seen the shortcut
    desktop.front = OURS
    assert worker.focused(soon(), [OURS]) == {"role": "password field", "name": "PIN", "app": "Notepad", "window": "Letter - Notepad", "password": True, "editable": True}


def test_text_is_only_asked_of_terminals(desktop):
    """A browser that is asked for its text pattern takes us for a screen reader."""
    line = Fake(uia.TextRange, GetText=lambda most: "[sudo] password for me: ")
    text = Fake(uia.TextPattern, GetSelection=lambda: Fake(uia.TextRanges, get_Length=lambda: 1, GetElement=lambda i: line))
    page = Control(T.EDIT, "Search", (0, 0, 90, 20), framework="Chrome", READ_ONLY=False)
    page.does["GetCurrentPattern"] = lambda p: fw.failures.append("the browser was asked for a pattern")
    term = Control(T.TEXT, "PowerShell", (0, 0, 90, 20), cls="TermControl")
    term.does["GetCurrentPattern"] = lambda p: text if p == uia.TEXT_PATTERN else None
    for element, role, secret in ((page, "field", False), (term, "terminal", True)):
        Automation(Control(T.WINDOW, ""), element)
        got = uia_worker.Worker().focused(soon(), [])
        assert (got["role"], got["password"], got["editable"]) == (role, secret, True)


# ------------------------------------------------------------------ programs


CHROME = programs_win.entry("Chrome", "Google Chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe", "", "Google Chrome")
MAIL = programs_win.entry("Chrome._crx_fmgjjmmmlfnkbp", "Gmail", r"C:\Program Files\Google\Chrome\Application\chrome_proxy.exe", "--profile-directory=Default --app-id=fmgjjmmmlfnkbp", "Gmail")
CALCULATOR = programs_win.entry("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App", "เครื่องคิดเลข", "", "", "")
DISCORD = programs_win.entry("com.squirrel.Discord.Discord", "Discord", r"C:\Users\me\AppData\Local\Discord\Update.exe", "--processStart Discord.exe", "Discord")
UNINSTALL = programs_win.entry(r"{6D809377}\7-Zip\Uninstall.exe", "Uninstall 7-Zip", r"C:\Program Files\7-Zip\Uninstall.exe", "", "")
PROMPT = programs_win.entry("Microsoft.AutoGenerated.{1}", "Developer Command Prompt", r"C:\Windows\System32\cmd.exe", "/k vars.bat", "Developer Command Prompt")
ALL = [CHROME, MAIL, CALCULATOR, DISCORD, UNINSTALL, PROMPT]


@pytest.mark.parametrize("path, app_id, expected", [
    (CHROME.target, "Chrome", CHROME), (CHROME.target, "", CHROME), (CHROME.target, "Chrome.UserData.Profile1", CHROME),
    (CHROME.target, "Chrome._crx_fmgjjmmmlfnkbp", MAIL), (CHROME.target, "Chrome._crx_another", None),
    (r"C:\Program Files\WindowsApps\Microsoft.WindowsCalculator_11\CalculatorApp.exe", CALCULATOR.id, CALCULATOR),
    (r"C:\Users\me\AppData\Local\Discord\app-1.0.9\Discord.exe", "", DISCORD), (r"C:\Windows\System32\cmd.exe", "", PROMPT), (r"C:\x\other.exe", "", None)])
def test_a_window_and_its_program(path, app_id, expected):
    assert programs_win.owner(path, app_id, ALL) == expected


def test_what_a_window_is_called(monkeypatch):
    edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    page = programs_win.entry("www.youtube.com-54E21B02_pd8mbgmqs65xy!App", "YouTube", "", "", "")
    monkeypatch.setattr(programs_win, "_programs", {p.id: p for p in [*ALL, page]})
    monkeypatch.setattr(programs_win, "described", lambda path: "Google Chrome" if "chrome" in path else "")
    programs_win.name_of.cache_clear()
    names = [programs_win.name_of(*w) for w in ((CHROME.target, "Chrome"), (CHROME.target, MAIL.id), (CHROME.target, "Chrome._crx_not_in_the_list"), (edge, "MSEdge"),
                                                (edge, page.id), ("", CALCULATOR.id), (r"C:\x\LINE.exe", ""), ("", ""))]
    assert names == ["Google Chrome", "Gmail", "Google Chrome", "Microsoft Edge", "YouTube", "Calculator", "LINE", "unknown"]
    programs_win.name_of.cache_clear()


def test_one_more_window_keeps_the_profile(monkeypatch):
    started = []
    monkeypatch.setattr(programs_win, "in_apartment", lambda f, *a: started.append(a))
    work = CHROME._replace(arguments='--profile-directory="Profile 1"')
    terminal = programs_win.entry("Microsoft.WindowsTerminal_8wekyb3d8bbwe!App", "Terminal", "", "", "")
    for p in (CHROME, work, terminal, DISCORD):
        programs_win.start(p, new=True)
    assert started == [(CHROME.target, "--new-window"), (CHROME.target, '--profile-directory="Profile 1" --new-window'), ("wt.exe", "-w new"),
                       ("shell:AppsFolder\\" + DISCORD.id,)]


def test_names_are_in_both_languages_and_no_uninstaller_is_a_program():
    assert CALCULATOR.names == ("เครื่องคิดเลข", "Calculator") and CALCULATOR.english == "Calculator" and "Calculator" in CALCULATOR.categories
    assert UNINSTALL.hidden and not CHROME.hidden
    assert "WebBrowser" in CHROME.categories and not MAIL.categories and MAIL.english == "Gmail"
    assert PROMPT.english == "Developer Command Prompt" and not PROMPT.categories


def test_which_files_are_opened(tmp_path, monkeypatch):
    monkeypatch.setattr(programs_win, "kernel32", types.SimpleNamespace(GetFileAttributesW=lambda p: 2 if p.endswith("AppData") else 0))
    monkeypatch.setattr(programs_win, "shlwapi", types.SimpleNamespace(AssocIsDangerous=lambda e: e == ".odd"))
    for name in ("letter.docx", "run.exe", "link.lnk", "a.odd", ".secret", "AppData/keys.txt", "photo.jpg.", "noext"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x")
    said = {n: programs_win.may_open(str(tmp_path / n), [str(tmp_path)]) for n in ("letter.docx", "run.exe", "link.lnk", "a.odd", ".secret", "AppData/keys.txt", "photo.jpg.", "noext", "not there", "../x")}
    assert [n for n, why in said.items() if not why] == ["letter.docx", "photo.jpg.", "noext"], said


# ------------------------------------------------------------------ terminals


def _p(parent, name):
    return terminals_win.Process(parent, name)


@pytest.mark.parametrize("attached, line, expected", [
    ({10: _p(1, "powershell")}, "PS C:\\Users\\me> ", ""), ({10: _p(1, "cmd")}, "Delete 12 files? (y/n) ", None), ({10: _p(1, "cmd"), 11: _p(10, "python")}, ">>> ", "python"),
    ({10: _p(1, "pwsh"), 11: _p(10, "wsl")}, "me@pc:~$ ", "wsl"), ({10: _p(1, "cmd"), 11: _p(10, "powershell")}, "PS C:\\> ", ""),
    ({10: _p(1, "cmd"), 11: _p(10, "more"), 12: _p(10, "cmd")}, "-- More --", "more"), ({}, "", None)])
def test_what_runs_in_a_terminal(attached, line, expected):
    assert terminals_win.judge(list(attached), attached, lambda: line) == expected


# ------------------------------------------------------------------ starting with Windows


def test_the_switch_of_windows_counts(monkeypatch):
    registry: dict = {}

    class Key:
        def __init__(self, where): self.where = where
        def __enter__(self): return self.where
        def __exit__(self, *a): pass

    def query(where, name):
        if name not in registry.get(where, {}):
            raise FileNotFoundError
        return registry[where][name], 1

    def delete(where, name):
        if name not in registry.get(where, {}):
            raise FileNotFoundError
        del registry[where][name]
    monkeypatch.setitem(sys.modules, "winreg", types.SimpleNamespace(
        HKEY_CURRENT_USER=0, KEY_SET_VALUE=2, REG_SZ=1, OpenKey=lambda root, where: Key(where), CreateKeyEx=lambda root, where, r=0, a=0: Key(where),
        QueryValueEx=query, SetValueEx=lambda where, name, r, kind, value: registry.setdefault(where, {}).update({name: value}), DeleteValue=delete))
    assert not login_win.is_on()
    login_win.switch(True, r"C:\Users\me\AppData\Local\Programs\Tandem\Tandem.exe")
    assert login_win.is_on() and registry[login_win.RUN]["Tandem"] == r'"C:\Users\me\AppData\Local\Programs\Tandem\Tandem.exe" background'
    registry[login_win.APPROVED] = {"Tandem": bytes([3, 0, 0, 0]) + bytes(8)}
    assert not login_win.is_on()                            # they have switched it off in Settings
    login_win.switch(True, r"C:\Tandem.exe")
    assert login_win.is_on() and not registry[login_win.APPROVED]
    login_win.switch(False)
    assert not login_win.is_on() and not registry[login_win.RUN]
    with pytest.raises(ValueError):
        login_win.switch(True)


def test_translation_uses_the_words_of_linux():
    assert set(uia_tree.ROLES.values()) <= {v for k, v in vars(R).items() if k.isupper()}
    assert S.SENSITIVE and a11y_choose.USEFUL[R.TERMINAL][0] == "terminal"
