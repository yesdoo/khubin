"""The reader of buttons against programs that do not exist: calls, strings and references of COM, the walk through a window, what is never asked.
It runs everywhere. What only a real Windows can tell is in tests/real/test_win_names.py."""
from __future__ import annotations

import gc
import sys
import threading
import time
import types

import pytest

from khubin.driver.a11y_roles import R, S
from khubin.driver.win import names_com as com, names_tree, names_uia as uia, names_files, names_windows, programs_list, reader
from khubin.driver.win.names_uia import T

from . import fake_windows as fw
from .fake_windows import Automation, Control, Fake

WINDOW, POPUP, OURS = 0x100, 0x200, 0x900


@pytest.fixture(autouse=True)
def desktop(monkeypatch):
    """One program window, whose place and class can be changed."""
    d = types.SimpleNamespace(cls={WINDOW: "Notepad", POPUP: "#32768", OURS: "Khubin"}, rect={WINDOW: (0, 0, 1000, 800), POPUP: (300, 100, 200, 300)}, popups=[], above=[],
                              top=WINDOW, front=WINDOW, sent=[], count=0)
    monkeypatch.setattr(com, "OS", fw.OS)
    monkeypatch.setattr(reader, "Hands", lambda: hands.append(names_tree.Hands()) or hands[-1])
    monkeypatch.setattr(names_windows, "class_of", lambda h: d.cls.get(h, ""))
    monkeypatch.setattr(names_windows, "visible_rect", lambda h: d.rect.get(h))
    monkeypatch.setattr(names_windows, "popups", lambda h, skip=(): d.popups)
    monkeypatch.setattr(names_windows, "above", lambda h, skip=(): d.above)
    monkeypatch.setattr(names_windows, "hangs", lambda h: False)
    monkeypatch.setattr(names_windows, "top_at", lambda x, y, skip=(): d.top if d.top not in skip else WINDOW)
    monkeypatch.setattr(names_windows, "active", lambda: d.front)
    monkeypatch.setattr(names_windows, "clients", lambda: [OURS, WINDOW])
    monkeypatch.setattr(names_windows, "is_shown", lambda h: True)
    monkeypatch.setattr(names_windows, "is_program", lambda h: h in (WINDOW, OURS))
    monkeypatch.setattr(names_windows, "scale_of", lambda h: 1.0)
    user32 = types.SimpleNamespace(GetForegroundWindow=lambda: d.front, EnumChildWindows=lambda *a: 1, FindWindowExW=lambda *a: 0x10,
                                   SendMessageTimeoutW=lambda *a: d.sent.append(a[:4]) or _count(a[-1], d.count))
    for module in (reader, names_tree):
        monkeypatch.setattr(module, "user32", user32)
    monkeypatch.setattr(reader, "_is_ours", lambda h: False)
    pools, usual = [], names_tree.ThreadPoolExecutor
    monkeypatch.setattr(names_tree, "ThreadPoolExecutor", lambda *a: pools.append(usual(*a)) or pools[-1])
    names_tree.Reader.tired.clear()
    names_tree.Reader.anchors.clear()
    fw.failures.clear()
    Control.trips = 0
    yield d
    for p in pools:                                         # one that is still busy would hand our strings to the real Windows afterwards, and that ends the process
        p.shutdown()
    gc.collect()
    assert not fw.failures


def _count(out, count):
    if out is not None:
        out._obj.value = count
    return 1


def soon(seconds=0.5):
    return time.monotonic() + seconds


def snapshot(root, focus=None, limit=60, seconds=5):
    Automation(root, focus)
    worker = reader.Worker()
    return worker.snapshot(soon(seconds), WINDOW, limit, [OURS]), worker


# ------------------------------------------------------------------ COM itself


def test_strings_and_references_come_back():
    root = Control(T.WINDOW, "ใบเสนอราคา", (0, 0, 1000, 800), [Control(T.BUTTON, "ส่ง", (10, 10, 50, 20)), Control(T.EDIT, "ชื่อ:", (10, 40, 90, 20), VALUE="สมชาย", READ_ONLY=False)])
    found, worker = snapshot(root)
    assert [(e["role"], e["name"], e["state"]) for e in found] == [("button", "ส่ง", ""), ("field", "ชื่อ", '"สมชาย"')]
    worker.hands._pool.shutdown()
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


def test_an_object_that_was_made_only_for_a_call_lives_until_it_is_over():
    """f(g()): once the result of g() was given back before Windows was called. That ended the reader on both kinds of processors, without a word."""
    seen = []
    a = Automation(Control(T.WINDOW))
    a.does["CreateAndCondition"] = lambda one, two: seen.append(fw.by_address[two].references) or Fake(uia.Condition)
    u = com.create(uia.CUIAutomation8, uia.IUIAutomation2)
    u.CreateAndCondition(u.CreateTrueCondition(), u.CreateTrueCondition())
    assert seen == [1]


# ------------------------------------------------------------------ a window


def test_roles_and_states():
    root = Control(T.WINDOW, "Settings", (0, 0, 1000, 800), [
        Control(T.MENU_BAR, "", (0, 0, 1000, 20), [Control(T.MENU_ITEM, "File", (0, 0, 40, 20), EXPANDED=0, focusable=False)]),
        Control(T.TITLE_BAR, "", (0, 0, 1000, 20), [Control(T.MENU_BAR, "System", (0, 0, 20, 20), [Control(T.MENU_ITEM, "System", (0, 0, 20, 20), focusable=False)])], focusable=False),
        Control(T.CHECK_BOX, "Wrap", (10, 40, 90, 20), TOGGLED=1), Control(T.BUTTON, "Bold", (110, 40, 90, 20), TOGGLED=0),
        Control(T.BUTTON, "Wi-Fi", (210, 40, 90, 20), TOGGLED=1, cls="ToggleSwitch"), Control(T.RADIO, "Left", (310, 40, 90, 20), SELECTED=True),
        Control(T.TAB_ITEM, "General", (10, 70, 90, 20), SELECTED=True), Control(T.COMBO_BOX, "Font", (110, 70, 90, 20), VALUE="Arial", EXPANDED=0),
        Control(T.SLIDER, "Volume", (210, 70, 90, 20), RANGE_VALUE=40.0), Control(T.LINK, "Help", (310, 70, 90, 20)),
        Control(T.BUTTON, "Save", (410, 70, 90, 20), enabled=False), Control(T.EDIT, "Path", (510, 70, 90, 20), VALUE="C:\\", READ_ONLY=True),
        Control(T.LIST, "", (10, 100, 400, 200), [Control(T.LIST_ITEM, "One", (10, 100, 400, 20), SELECTED=True), Control(T.LIST_ITEM, "only text", (10, 120, 400, 20), focusable=False),
                                                         Control(T.LIST_ITEM, "Two", (10, 140, 400, 20), focusable=False, HAS_SELECTION=True, SELECTED=False)]),
        Control(T.CUSTOM, "nothing", (10, 400, 50, 50)), Control(T.TEXT, "just words", (10, 460, 50, 20), focusable=False)])
    found, _ = snapshot(root)
    assert {(e["role"], e["name"]): e["state"] for e in found} == {
        ("menu", "File"): "", ("checkbox", "Wrap"): "checked", ("toggle button", "Bold"): "", ("switch", "Wi-Fi"): "checked", ("radio button", "Left"): "selected checked",
        ("tab", "General"): "selected", ("combo box", "Font"): '"Arial"', ("slider", "Volume"): '"40"', ("link", "Help"): "", ("button", "Save"): "disabled",
        ("field", "Path"): 'read-only "C:\\"', ("list item", "One"): "selected", ("list item", "Two"): ""}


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
    assert [e["name"] for e in reader.Worker().snapshot(soon(), WINDOW, 60, [])] == ["Cut", "Copy", "free"]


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
    kids = [Control(T.PANE, "", (0, 0, 900, 700), [Control(T.BUTTON, f"b{i}", (5 * i, 10, 4, 9))], slow=0.05) for i in range(100)]        # 0.6 s for all of them
    begun = time.monotonic()
    found, _ = snapshot(Control(T.WINDOW, "", (0, 0, 1000, 800), kids), seconds=0.25)
    assert time.monotonic() - begun < 0.5
    assert 0 < len(found) < 60                              # what it has got by then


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


def test_a_page_costs_one_question(desktop):
    desktop.cls[WINDOW] = "Chrome_WidgetWin_1"
    root = page_of([boxed(Control(T.BUTTON, f"Buy {i}", (10, 60 + 30 * i, 90, 20)), 12) for i in range(8)])
    Control.trips = 0
    found, _ = snapshot(root)
    assert [e["name"] for e in found] == ["Address", *(f"Buy {i}" for i in range(8))]
    assert Control.trips < 6 + 2 * len(found)                # the window, its bar, one search, and what the nine contain


def test_a_page_that_tires_its_browser_is_not_searched_again(desktop):
    desktop.cls[WINDOW] = "Chrome_WidgetWin_1"
    root = page_of([Control(T.BUTTON, "Buy", (10, 60, 90, 20)), Control(T.TEXT, "words", (0, 90, 1000, 700), focusable=False)])
    document = root.kids[1]
    document.does["FindAllBuildCache"] = lambda scope, c, r: time.sleep(0.8) or document._found(scope)
    begun = time.monotonic()
    found, worker = snapshot(root, seconds=0.3)
    assert time.monotonic() - begun < 0.7 and [e["name"] for e in found] == ["Address"], "what the browser itself has is there in time"
    time.sleep(0.9)
    document.does["FindAllBuildCache"] = lambda *a: fw.failures.append("somebody searched it")
    assert [e["name"] for e in worker.snapshot(soon(), WINDOW, 60, [])] == ["Address", "Buy"], "found by pointing at it"


def test_a_long_page_is_never_gone_through(desktop):
    """800 lines, scrolled to the middle: a browser stands still for seconds when it is asked for all of them."""
    desktop.cls[WINDOW] = "Chrome_WidgetWin_1"
    lines = [Control(T.LIST_ITEM, "", (0, 24 * (i - 400) + 60, 90, 24), [Control(T.LINK, f"line {i}", (0, 24 * (i - 400) + 60, 90, 24))], offscreen=not 0 <= i - 400 < 31,
                     focusable=False) for i in range(800)]
    list_ = Control(T.LIST, "", (0, 24 * -400 + 60, 1000, 24 * 800), lines, focusable=False)
    root = page_of([list_, Control(T.BUTTON, "Chat with us", (850, 700, 140, 40))])
    document = root.kids[1]
    for long in (document, list_):
        long.does["FindAllBuildCache"] = lambda *a: fw.failures.append("somebody asked for all of it")
    found, worker = snapshot(root)
    assert {e["name"] for e in found} >= {"Address", "Chat with us", *(f"line {i}" for i in range(400, 431))}
    assert names_tree.Reader.anchors
    for line in lines:                        # the page is made anew: the old lines answer, but nothing is around them any more
        line.up = None
    fresh = [Control(T.LIST_ITEM, "", line.box, line.kids, offscreen=line.offscreen, focusable=False) for line in lines]
    list_.kids[:] = fresh
    for line in fresh:
        line.up = list_
    assert {e["name"] for e in worker.snapshot(soon(5), WINDOW, 60, [])} >= {f"line {i}" for i in range(400, 431)}


def test_a_dialog_on_a_page_hides_what_is_behind_it(desktop):
    root = page_of([Control(T.BUTTON, "behind", (300, 300, 50, 20)), Control(T.BUTTON, "beside", (10, 60, 50, 20)),
                    Control(T.WINDOW, "Really?", (200, 200, 400, 300), [Control(T.BUTTON, "Yes", (310, 310, 50, 20)), Control(T.BUTTON, "No", (400, 310, 50, 20))])])
    found, _ = snapshot(root)
    assert [e["name"] for e in found] == ["Yes", "No", "Address", "beside"]


def test_the_conditions_travel_as_they_should():
    a = Automation(Control(T.WINDOW, ""))
    reader.Worker()
    assert a.conditions[0] == (uia.P.TYPE, com.VT_I4, T.BUTTON) and a.conditions[-1] == (uia.P.OFFSCREEN, com.VT_BOOL, 0) and len(a.conditions) == len(uia.SOUGHT) + 1


def test_a_dialog_is_not_listed_twice(desktop):
    """It has a window of its own, and stands in the tree of the window that it belongs to as well."""
    ok = [Control(T.BUTTON, "OK", (320, 340, 80, 30)) for _ in range(2)]
    desktop.popups = [(POPUP, desktop.rect[POPUP])]
    menu = Control(T.MENU, "", desktop.rect[POPUP], [ok[0]])
    window = Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.WINDOW, "", desktop.rect[POPUP], [ok[1]])])
    a = Automation(window)
    a.does["ElementFromHandleBuildCache"] = lambda h, r: menu if h == POPUP else window
    assert [e["name"] for e in reader.Worker().snapshot(soon(), WINDOW, 60, [])] == ["OK"]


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
    worker = reader.Worker()
    assert worker.at(soon(), 115, 110, [OURS]) == {"role": "link", "name": "Sign in", "password": False, "editable": False}, "the driver knows whose window it is"
    desktop.top = OURS                                      # our bar lies over it: it is found by walking
    assert worker.at(soon(), 115, 110, [OURS])["name"] == "Sign in"


@pytest.mark.parametrize("what, expected", [
    # As browsers tell it: nothing about the words that stand on a control, and nothing about the label of a real box (Chromium 159, Firefox 162).
    (dict(type_=T.CHECK_BOX, name="Delete account", box=(0, 0, 105, 18), aria="checkbox"), "button"), (dict(type_=T.CHECK_BOX, name="Delete account", box=(0, 0, 900, 18), aria="checkbox"), "button"),
    (dict(type_=T.BUTTON, name="Publish", box=(0, 0, 70, 21), aria="button"), "button"), (dict(type_=T.BUTTON, name="ลบ", box=(0, 0, 24, 21), aria="switch"), "button"),
    (dict(type_=T.RADIO, name="Pay", box=(0, 0, 26, 18), aria="radio"), "button"), (dict(type_=T.CHECK_BOX, name="Pay", box=(0, 0, 13, 13), aria="checkbox"), "checkbox"),
    (dict(type_=T.CHECK_BOX, name="Delete files that are older than a year", box=(0, 0, 32, 16), aria="switch"), "checkbox"),
    (dict(type_=T.BUTTON, name="ลบข้อความเก่าโดยอัตโนมัติเมื่อครบหนึ่งปี", box=(0, 0, 51, 31), aria="switch"), "switch"), (dict(type_=T.RADIO, name="Express", box=(0, 0, 13, 13), aria="radio"), "radio button")])
def test_a_page_cannot_call_its_button_a_box_to_tick(what, expected):
    extra = {"SELECTED": False} if what["type_"] == T.RADIO else {"TOGGLED": 0}
    it = Control(what["type_"], what["name"], what["box"], framework="Chrome", aria=what["aria"], **extra)
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [it]))
    assert reader.Worker().at(soon(), 5, 5, [])["role"] == expected


def test_a_box_of_an_ordinary_program_has_its_words_on_it():
    box = Control(T.CHECK_BOX, "Delete files after sending", (0, 0, 220, 20), framework="Win32", TOGGLED=0)
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [box]))
    assert reader.Worker().at(soon(), 5, 5, [])["role"] == "checkbox"


def test_a_title_bar_answers_for_its_buttons():
    close = Control(T.BUTTON, "Close", (960, 0, 40, 30), focusable=False)
    bar = Control(T.TITLE_BAR, "", (0, 0, 1000, 30), [close], focusable=False)
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [bar])).does["ElementFromPointBuildCache"] = lambda p, r: bar
    got = reader.Worker().at(soon(), 980, 10, [])
    assert (got["role"], got["name"]) == ("button", "Close")


def test_the_desktop_and_the_taskbar(desktop):
    """Nobody has the keyboard but the system itself: what one can press is on the taskbar, and in Start."""
    desktop.cls |= {0x10: "Shell_TrayWnd", 0x11: "Windows.UI.Core.CoreWindow"}
    desktop.rect |= {0x10: (0, 760, 1000, 40), 0x11: (200, 100, 600, 600)}
    desktop.front = 0x11
    parts = {0x10: Control(T.PANE, "", desktop.rect[0x10], [Control(T.BUTTON, "Start", (0, 760, 50, 40))]),
             0x11: Control(T.WINDOW, "", desktop.rect[0x11], [Control(T.EDIT, "Search box", (210, 110, 300, 30), READ_ONLY=False)])}
    Automation(parts[0x10]).does["ElementFromHandleBuildCache"] = lambda h, r: parts[h]
    assert [e["name"] for e in reader.Worker().snapshot(soon(), 0, 60, [])] == ["Search box", "Start"]


def test_a_program_that_hangs_costs_no_more_than_the_time(desktop):
    root = Control(T.WINDOW, "", (0, 0, 1000, 800))
    Automation(root).does["ElementFromHandleBuildCache"] = lambda h, r: time.sleep(0.6) or root
    worker, begun = reader.Worker(), time.monotonic()
    assert worker.snapshot(soon(0.13), WINDOW, 60, []) == [] and time.monotonic() - begun < 0.5


def test_our_own_program_is_not_read_ahead(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(names_windows, "process_of", lambda h: h)
    monkeypatch.setattr(programs_list, "path_of", lambda pid: {7: sys.executable.upper(), 8: r"C:\x\chrome.exe"}.get(pid, ""))
    assert [reader._is_ours(h) for h in (7, 8)] == [True, False]


def test_it_looks_ahead_only_while_somebody_uses_us(desktop, monkeypatch, capsys):
    monkeypatch.setattr(reader, "LOOK", 0.01)
    root = Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.BUTTON, "Send", (10, 10, 90, 20))])
    Automation(root)
    worker, mishaps = reader.Worker(), []
    real = worker.client.focused
    monkeypatch.setattr(worker.client, "focused", lambda: real() if mishaps else mishaps.append(1) or {}["not there"])
    threading.Thread(target=worker.look_ahead, daemon=True).start()
    time.sleep(0.1)
    assert not worker.met and not mishaps
    worker.used.set()
    until = time.monotonic() + 3
    while not worker.met and time.monotonic() < until:
        time.sleep(0.01)
    worker.used.clear()
    assert worker.met == {WINDOW: True} and "KeyError" in capsys.readouterr().err, "it goes on after a mishap, and says so"
    time.sleep(0.05)


def test_what_has_the_keyboard_while_ours_has_it(desktop):
    field = Control(T.EDIT, "PIN", (0, 0, 90, 20), password=True, focus=True)
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [field]), field)
    worker = reader.Worker()
    told = worker.focused(soon(), [OURS])
    desktop.front = OURS
    assert worker.focused(soon(), [OURS]) == told == {"role": "password field", "name": "PIN", "password": True, "editable": True}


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
        got = reader.Worker().focused(soon(), [])
        assert (got["role"], got["password"], got["editable"]) == (role, secret, True)


# ------------------------------------------------------------------ what the guard has to know


def test_a_file_whose_name_windows_does_not_show_to_its_end(desktop, monkeypatch, tmp_path):
    for name in ("invoice.pdf.exe", "Plan.txt", "Plan.scr", "letter.docx", "Chrome.lnk"):
        (tmp_path / name).touch()
    monkeypatch.setattr(names_files, "folders_of", lambda h: [str(tmp_path)])
    monkeypatch.setattr(names_files, "runs_code", lambda n: n.endswith((".exe", ".scr", ".lnk")))
    items = [Control(T.LIST_ITEM, n, (0, 100 + 20 * i, 400, 20)) for i, n in enumerate(("invoice.pdf", "Plan", "letter", "letter.docx", "Chrome", "gone"))]
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.LIST, "", (0, 100, 400, 200), items)]))
    worker = reader.Worker()

    def files():
        return [worker.at(soon(), 50, 110 + 20 * i, [OURS]).get("file") for i in range(len(items))]
    desktop.cls[WINDOW] = "CabinetWClass"
    assert files() == ["invoice.pdf.exe", "Plan.scr", "letter.docx", None, "Chrome.lnk", None], "of two that look the same, the one that runs"
    desktop.cls[WINDOW] = "Progman"
    assert files()[4] is None, "a shortcut on the desktop is what it is called"


def test_a_column_of_a_file_is_the_file(desktop, monkeypatch, tmp_path):
    """The middle of a row is its date, which is a field that nobody can write into. A double click there opens the file as well."""
    (tmp_path / "invoice.pdf.exe").touch()
    monkeypatch.setattr(names_files, "_ask", lambda h: [str(tmp_path)])
    monkeypatch.setattr(names_files, "_known", {})
    monkeypatch.setattr(names_files.windows, "title_of", lambda h: "Downloads")
    monkeypatch.setattr(names_files, "runs_code", lambda n: n.endswith(".exe"))
    date = Control(T.EDIT, "Date modified", (300, 100, 100, 20), READ_ONLY=True)
    Automation(Control(T.WINDOW, "", (0, 0, 1000, 800), [Control(T.LIST, "", (0, 100, 600, 200), [Control(T.LIST_ITEM, "invoice.pdf", (0, 100, 600, 20), [date])])]))
    worker = reader.Worker()
    desktop.cls[WINDOW] = "CabinetWClass"
    found = worker.at(soon(), 350, 110, [OURS])
    assert (found["role"], found["name"], found["file"]) == ("list item", "invoice.pdf", "invoice.pdf.exe")
    desktop.cls[WINDOW] = "Notepad"
    assert worker.at(soon(), 350, 110, [OURS])["name"] == "Date modified"


def test_the_address_of_a_folder():
    assert names_files.path_in("https://example.com/x") == "" == names_files.path_in("")
    assert names_files.path_in("file:///C:/My%20files").endswith("My files") and names_files.path_in("file://nas/scans").startswith("\\\\nas")


def test_the_window_for_commands_in_any_language(desktop, monkeypatch):
    field = Control(T.EDIT, "Öffnen:", (10, 10, 100, 20), READ_ONLY=False)
    Automation(Control(T.WINDOW, "Ausführen", (0, 0, 1000, 800), [field]), field)
    monkeypatch.setattr(names_files, "user32", types.SimpleNamespace(GetDlgItem=lambda h, n: 7 if n == 12298 else 0))
    worker = reader.Worker()
    assert "commands" not in worker.focused(soon(), [OURS]), "this one is of another kind"
    desktop.cls[WINDOW] = "#32770"
    assert worker.focused(soon(), [OURS])["commands"] is True
