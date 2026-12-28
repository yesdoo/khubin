"""What the reader tells about windows, fields and pages, and what it must never ask."""
import sys
import time

import pytest

from tests.pace import SLOW
from . import world
from .world import El


def text(words, at):
    return El("AXStaticText", at=at, AXValue=words)


def button(name, at, **more):
    return El("AXButton", at=at, AXTitle=name, **more)


def row(name, y, **more):
    """As the Finder shows a file: the name is a text field in a cell."""
    return El("AXRow", [El("AXCell", [El("AXImage", at=(210, y, 16, 20)), El("AXTextField", at=(230, y, 200, 20), AXValue=name)], at=(200, y, 300, 20)),
                        El("AXCell", [text("Today", (510, y, 80, 20))], at=(500, y, 100, 20))], at=(200, y, 600, 20), **more)


@pytest.fixture
def ask(mac):
    """ask.list(11) -> {"button:Close": {...}, ...}; ask.at(x, y); ask.focused(). They go through the worker, with the list of windows around it."""
    class Ask:
        worker = mac.reader.Worker()

        @staticmethod
        def clock(seconds=5.0):
            return mac.a11y_tree.Clock(time.monotonic() + seconds)

        def list(self, number, limit=60, seconds=5.0, skip=()):
            self.found = self.worker.snapshot(self.clock(seconds), number, limit, list(skip))
            return {f"{e['role']}:{e['name']}": e for e in self.found}

        def at(self, x, y, skip=()):
            return self.worker.at(self.clock(), x, y, list(skip))

        def focused(self, skip=()):
            return self.worker.focused(self.clock(), list(skip))
    return Ask()


# ------------------------------------------------------------------ ordinary windows


@pytest.fixture
def files(ask):
    """A window like the Finder's, with a list of 400 files of which 30 can be seen."""
    rows = [row(f"file {n}.txt", 100 + 20 * n) for n in range(400)]
    rows[1].more["AXSelected"] = True
    table = El("AXOutline", rows, at=(200, 100, 600, 8000), shown=rows[:30])
    bar = El("AXMenuBar", [El("AXMenuBarItem", [El("AXMenu", [El("AXMenuItem", AXTitle="Undo")], closed=True)], at=(60 + 60 * n, 0, 50, 24), AXTitle=t)
                           for n, t in enumerate(("File", "Edit"))], at=(0, 0, 1512, 24))
    window = El("AXWindow", [
        El("AXButton", at=(108, 58, 14, 14), AXSubrole="AXCloseButton"),
        El("AXToolbar", [button("", (300, 55, 30, 30), AXDescription="Share"), El("AXButton", at=(340, 55, 30, 30), AXHelp="New Folder"),
                         El("AXTextField", at=(600, 55, 150, 28), AXSubrole="AXSearchField", AXDescription="Search", AXValue="", settable=("AXValue",))],
           at=(100, 50, 800, 40)),
        El("AXSplitGroup", [
            El("AXScrollArea", [table, El("AXScrollBar", at=(790, 100, 10, 600))], at=(200, 100, 600, 600)),
            El("AXPopUpButton", [El("AXMenu", [El("AXMenuItem", AXTitle="By Name")], closed=True)], at=(110, 120, 80, 24), AXValue="By Date", AXTitle="Sort"),
            El("AXCheckBox", at=(110, 160, 80, 20), AXTitle="Hidden files", AXValue=1), El("AXCheckBox", at=(110, 190, 40, 20), AXSubrole="AXSwitch", AXValue=0, AXTitle="Sync"),
            El("AXTabGroup", [El("AXRadioButton", at=(110, 230, 40, 20), AXTitle="Info", AXValue=1), El("AXRadioButton", at=(150, 230, 40, 20), AXTitle="Tags", AXValue=0)],
               at=(105, 225, 90, 30)),
            El("AXSlider", at=(110, 270, 80, 20), AXTitle="Size", AXValue=0.5), button("Old", (110, 300, 60, 20), AXEnabled=False)], at=(100, 90, 800, 610))],
        at=(100, 50, 800, 650), AXTitle="Documents", number=11)
    world.window(5, 60, (0, 0, 1512, 24), layer=24)             # the menu bar is drawn by the window server
    world.window(11, 1, window.at)
    return world.program(1, "/x/Finder.app/Contents/MacOS/Finder", [window], AXMenuBar=bar, AXFocusedWindow=window)


def test_an_ordinary_window(ask, files):
    e = ask.list(11)
    assert e["checkbox:Hidden files"]["state"] == "checked" and e["switch:Sync"]["state"] == ""
    assert e["combo box:Sort"]["state"] == '"By Date"' and e["slider:Size"]["state"] == '"0.5"'
    assert e["tab:Info"]["state"] == "selected" and e["button:Old"]["state"] == "disabled" and e["field:Search"]["state"] == "empty"
    assert e["row:file 1.txt Today"] == {"role": "row", "name": "file 1.txt Today", "x": 200, "y": 120, "w": 600, "h": 20, "state": "selected"}
    assert {"button:New Folder", "menu:File", "button:Share"} <= set(e)
    assert "field:file 1.txt" not in e, "the name of a file is not a field"
    assert len(ask.found) == 43 and "button:Close" in e


def test_the_most_useful_stay_when_there_is_little_room(ask, files):
    e = ask.list(11, limit=14)
    assert len(ask.found) == 14 and "button:Close" not in e
    assert {"field:Search", "combo box:Sort", "button:Share", "checkbox:Hidden files", "switch:Sync"} <= set(e)


def test_a_question_hides_its_window(ask, files):
    place = (280, 180, 340, 130)
    sheet = files.kids[0].add(El("AXSheet", [text("Do you want to save?", (300, 200, 300, 20)), button("Save", (500, 260, 80, 28), AXFocused=True),
                                             button("Don't Save", (400, 260, 90, 28))], at=place, number=12))
    for as_a_window in (False, True):               # on a real Mac it has a window of its own, and the reader meets it before the other one
        if as_a_window:
            files.popups.append(sheet)
            world.window(12, 1, place)
        world.questions = 0
        e = ask.list(11)
        assert {k for k in e if not k.startswith("menu:")} == {"button:Save", "button:Don't Save"}
        assert e["button:Save"]["state"] == "focused" and world.questions < 40


def test_a_line_that_is_a_button_is_told_once(ask):
    """System Settings has a button in each line of its side bar. In front of its icon stands what the icon shows."""
    rows = [El("AXRow", [El("AXCell", [El("AXButton", at=(110, 100 + 32 * n, 80, 24), AXDescription=t)], at=(105, 96 + 32 * n, 190, 32))],
               at=(100, 96 + 32 * n, 200, 32), AXSubrole="AXOutlineRow") for n, t in enumerate(("General", "Displays"))]
    world.program(1, "/x/S.app/Contents/MacOS/S", [w := El("AXWindow", [El("AXOutline", rows, at=(100, 96, 200, 64), shown=rows)], at=(80, 50, 700, 500), number=3)])
    world.window(3, 1, w.at)
    assert set(ask.list(3)) == {"tree item:General", "tree item:Displays"}


def test_a_list_that_says_nothing_about_what_can_be_seen(ask):
    """It knows the word AXVisibleChildren and has no value for it; its entries are there all the same."""
    items = [El("AXGroup", [El("AXTextField", at=(100, 100 + 20 * n, 200, 16), AXValue=f"note {n}")], at=(100, 100 + 20 * n, 200, 18)) for n in range(4)]
    world.program(1, "/x/Notes.app/Contents/MacOS/Notes", [El("AXWindow", [El("AXList", items, at=(90, 90, 800, 200), shown=[])], at=(80, 60, 900, 700), number=5)])
    world.window(5, 1, (80, 60, 900, 700))
    assert set(ask.list(5)) == {f"list item:note {n}" for n in range(4)}


def test_an_open_menu_comes_first(ask, files):
    place = (400, 295, 200, 98)
    menu = files.kids[0].kids[2].add(El("AXMenu", [El("AXMenuItem", at=(400, 300 + 22 * n, 200, 22), AXTitle=t, AXEnabled=bool(t))
                                                   for n, t in enumerate(("Open", "", "Rename", "Move to Trash"))], at=place))
    files.popups.append(menu)                       # it is found at its place, and hangs somewhere in the window as well
    world.window(12, 1, place, layer=101)
    ask.list(11)
    assert [e["name"] for e in ask.found[:3]] == ["Open", "Rename", "Move to Trash"]
    assert sum(e["role"] == "menu item" for e in ask.found) == 3, "the line between them is no entry, and each is there once"
    assert not [e for e in ask.found if e["role"] == "row" and 295 < e["y"] + 10 < 393], "a row behind the menu cannot be clicked"


def test_another_window_above(ask, files):
    world.window(20, 2, (100, 100, 95, 100))
    world.window(21, 2, (0, 0, 1512, 982), alpha=0.5)
    e = ask.list(11)
    assert "checkbox:Hidden files" not in e and "slider:Size" in e, "a drawing over the whole screen hides nothing"
    assert "checkbox:Hidden files" in ask.list(11, skip=[20])


def test_what_the_dock_covers(ask, files, bundle):
    """The window that it is drawn in is as large as the screen, so that alone says nothing."""
    world.program(70, bundle("Dock", "com.apple.dock"), [El("AXList", [El("AXDockItem", at=(110, 560, 60, 60), AXTitle="Finder")], at=(100, 550, 700, 70))])
    world.window(20, 70, (0, 0, 1512, 982), layer=20)
    e = ask.list(11)
    assert "row:file 10.txt Today" in e and "row:file 23.txt Today" not in e and "icon:Finder" not in e
    world.windows[:] = [w for w in world.windows if w["kCGWindowNumber"] == 20]
    assert "icon:Finder" in ask.list(0), "and without a window it is told itself"


def test_icons(ask):
    items = [El("AXGroup", [El("AXImage", at=(100 + 90 * n, 100, 64, 64), AXDescription="picture"), El("AXTextField", at=(100 + 90 * n, 170, 64, 16), AXValue=f"photo {n}")],
                at=(100 + 90 * n, 100, 64, 90), AXSelected=n == 2) for n in range(5)]
    world.program(1, "/x/Finder.app/Contents/MacOS/Finder", [
        El("AXWindow", [El("AXScrollArea", [El("AXList", [El("AXList", items, at=(90, 90, 800, 200), AXSubrole="AXSectionList")], at=(90, 90, 800, 200))], at=(90, 90, 800, 600))],
           at=(80, 60, 900, 700), number=5)])
    world.window(5, 1, (80, 60, 900, 700))
    e = ask.list(5)
    assert len(e) == 5 and {x["role"] for x in ask.found} == {"list item"}, "the name below a picture is no field to write in"
    assert next(x for k, x in e.items() if "photo 2" in k)["state"] == "selected"
    assert ask.at(120, 175) == {"role": "list item", "name": "photo 0", "password": False, "editable": False}
    items[0].kids[1].more["AXFocused"] = True       # it is being renamed
    assert ask.at(120, 175)["role"] == "field" and "field" in {x["role"] for x in ask.list(5).values()}


def test_an_entry_that_is_only_there_with_option(ask, files):
    """"Close All" has the place of "Close" and comes after it."""
    place = (60, 24, 200, 66)
    files.popups.append(files.kids[0].add(El("AXMenu", [El("AXMenuItem", at=(60, 24 + 22 * n, 200, 22), AXTitle=t) for n, t in ((0, "Open"), (1, "Close"), (1, "Close All"))],
                                             at=place)))
    world.window(12, 1, place, layer=101)
    ask.list(11)
    assert [e["name"] for e in ask.found if e["role"] == "menu item"] == ["Open", "Close"]


def test_a_program_that_says_only_that_there_is_a_group(ask, monkeypatch):
    """So does System Settings about the right half of its window, and every program about the question where to save."""
    window = El("AXWindow", [El("AXGroup", [El("AXGroup", [button("About", (400, 300, 400, 48)), button("Storage", (400, 350, 400, 48))], at=(380, 100, 440, 500)),
                                            El("AXGroup", at=(100, 50, 740, 600))], at=(100, 50, 740, 600))], at=(100, 50, 740, 600), number=3)
    app = world.program(1, "/x/S.app/Contents/MacOS/S", [window])
    world.window(3, 1, window.at)
    app.popups.append(El("AXGroup", at=window.at))
    app.popups[0].kids, app.popups[0].pid = window.kids, 1
    monkeypatch.setattr(world, "hit", lambda el, x, y: el if el is app.popups[0] else None)
    assert ask.at(500, 370) == {"role": "button", "name": "Storage", "password": False, "editable": False}
    assert ask.at(120, 60)["role"] == "part"


def test_a_long_letter_is_a_field(ask):
    """One sees little of it at a time."""
    letter = El("AXTextArea", at=(100, -9000, 600, 20000), AXValue="x" * 5000, settable=("AXValue",))
    world.program(1, "/x/T.app/Contents/MacOS/T", [El("AXWindow", [El("AXScrollArea", [letter], at=(100, 100, 600, 400))], at=(80, 50, 700, 500), number=3)])
    world.window(3, 1, (80, 50, 700, 500))
    assert [(e["role"], e["y"], e["h"]) for e in [*ask.list(3).values()]] == [("field", 100, 400)]


# ------------------------------------------------------------------ fields


@pytest.fixture
def form(ask):
    writes = {"settable": ("AXValue",)}
    window = El("AXWindow", [El("AXGroup", [
        text("Email:", (200, 122, 80, 20)), El("AXTextField", at=(300, 120, 200, 24), AXValue="a@b.th", AXFocused=True, **writes),
        text("Password:", (200, 162, 80, 20)), El("AXTextField", at=(300, 160, 200, 24), AXSubrole="AXSecureTextField", AXValue="hunter2", **writes),
        text("PIN", (300, 186, 60, 12)), El("AXTextField", at=(300, 200, 200, 24), AXValue="4711", **writes),
        El("AXTextField", at=(300, 240, 200, 24), AXValue="C-00017", AXTitleUIElement=text("Customer no.", (120, 240, 90, 20))),
        El("AXTextArea", at=(300, 280, 300, 100), AXValue="x" * 5000, AXDescription="Notes", **writes)], at=(100, 100, 600, 400))],
        at=(80, 60, 700, 500), AXTitle="Sign in", number=3)
    world.window(3, 1, window.at)
    inside = window.kids[0].kids
    app = world.program(1, "/x/Form.app/Contents/MacOS/Form", [window], AXFocusedUIElement=inside[1])
    app.email, app.secret, app.pin = inside[1], inside[3], inside[5]
    return app


def test_names_from_labels_and_no_secrets(ask, form):
    e = ask.list(3)
    assert e["field:Email"]["state"] == 'focused "a@b.th"'
    assert e["password field:Password"]["state"] == e["password field:PIN"]["state"] == "", "what sounds like a secret is not read"
    assert e["field:Customer no."]["state"] == 'read-only "C-00017"'
    assert e["field:Notes"]["state"] == "", "a long text is not sent"


def test_what_has_the_keyboard(ask, form):
    assert ask.focused() == {"role": "field", "name": "Email", "password": False, "editable": True}
    form.more["AXFocusedUIElement"] = form.secret
    assert ask.focused() == {"role": "password field", "name": "Password", "password": True, "editable": True}
    form.more["AXFocusedUIElement"] = form.pin
    assert ask.focused()["password"]


def test_our_own_bar_has_the_keyboard(ask, form, mac):
    world.program(50, "/x/Khubin.app/Contents/MacOS/Khubin", [El("AXWindow", at=(600, 0, 300, 60))])
    world.window(99, 50, (300, 100, 300, 60), layer=25)
    mac.front = 50
    assert ask.focused([99])["name"] == "Email", "the program behind it gets it back"
    assert ask.at(350, 130, [99])["name"] == "Email"


@pytest.mark.parametrize("typed, secret", [("", False), ("ab", False), ("••", True), ("•••••••", True), ("abcdef", False)])
def test_dots_instead_of_letters(ask, form, typed, secret):
    """A short text is not asked for beyond its end: Chrome's address bar would throw an exception."""
    form.email.more["AXValue"] = typed
    assert ask.focused()["password"] == secret
    assert ("password field:Email" in ask.list(3)) == secret


def test_what_a_click_reaches(ask, files):
    send = El("AXButton", [El("AXImage", at=(405, 610, 12, 12)), text("Send", (420, 610, 40, 16))], at=(400, 600, 80, 36))
    files.kids[0].kids = [El("AXGroup", [send, El("AXTable", [row("invoice.pdf", 650)], at=(200, 650, 600, 40))], at=(100, 90, 900, 700))]
    world.program(1, "/x/Mail.app/Contents/MacOS/Mail", files.kids, AXMenuBar=files.more["AXMenuBar"])
    assert ask.at(425, 612) == {"role": "button", "name": "Send", "password": False, "editable": False}
    assert ask.at(240, 655) == {"role": "row", "name": "invoice.pdf Today", "password": False, "editable": False}
    assert ask.at(110, 110)["role"] == "part" and ask.at(1500, 900) == {}
    assert ask.at(70, 10)["name"] == "File", "the window of the menu bar belongs to nobody that could be asked"


def test_a_terminal(ask):
    screen = El("AXTextArea", at=(0, 30, 800, 600), AXValue="Last login\n$ sudo ls\nPassword:\n\n\n", AXSelectedTextRange=(30, 0), settable=("AXValue",))
    world.program(1, "", [El("AXWindow", [screen], at=(0, 0, 800, 630), number=3)], AXFocusedUIElement=screen)
    world.window(3, 1, (0, 0, 800, 630))
    ask.worker._reader = lambda clock, pid, make=ask.worker._reader: setattr(r := make(clock, pid), "sort", "terminal") or r
    assert ask.focused() == {"role": "terminal", "name": "", "password": True, "editable": True}
    screen.more.update(AXValue="$ ls\nfile\n$ ", AXSelectedTextRange=(12, 0))
    assert not ask.focused()["password"] and "terminal:" in ask.list(3)


# ------------------------------------------------------------------ pages


@pytest.fixture
def page(ask, bundle):
    """page("com.google.Chrome", 80): a browser with a page of so many links."""
    def make(id_, many=80):
        found = [El("AXTextField", at=(100, 200, 300, 30), AXTitle="Search the web", AXValue="", settable=("AXValue",)), button("Go", (410, 200, 60, 30)),
                 El("AXStaticText", at=(100, 240, 100, 20), AXValue="Second choice", AXTitle="Second choice")]
        found += [El("AXLink", at=(100, 280 + 30 * n, 200, 20), AXTitle=f"Result {n}") for n in range(many)]
        page = El("AXWebArea", [El("AXGroup", list(found), at=(0, 100, 1512, 13000))], at=(0, 100, 1512, 13000), AXTitle="Results", found=found)
        address = El("AXTextField", at=(200, 60, 700, 30), AXDescription="Address and search bar", AXValue="example.com", settable=("AXValue",))
        window = El("AXWindow", [El("AXToolbar", [button("Reload", (60, 60, 30, 30)), address], at=(0, 50, 1512, 50)),
                                 El("AXGroup", [El("AXScrollArea", [page], at=(0, 100, 1512, 800))], at=(0, 100, 1512, 800))], at=(0, 24, 1512, 880), number=9)
        world.program(1, bundle("Browser", id_), [window])
        world.window(9, 1, window.at)
        return page
    return make


def test_a_page_is_searched_and_not_walked(ask, page):
    page("com.google.Chrome")
    e = ask.list(9)
    assert e["field:Search the web"]["state"] == "empty" and e["field:Address and search bar"]["state"] == '"example.com"'
    assert {"list item:Second choice", "link:Result 3"} <= set(e) and "link:Result 40" not in e, "scrolled out of sight"
    assert "AXStartElement" not in world.search
    assert (1, "AXApplication") == world.log[0], "it describes its pages only when somebody has asked the program itself for its role"


def test_firefox_begins_with_what_can_be_seen(ask, page):
    """It does not leave out what is scrolled away, and gives no more than so many of a kind."""
    p = page("org.mozilla.firefox", 400)
    for el in (*p.found, p.kids[0]):
        el.at = (el.at[0], el.at[1] - 9000, *el.at[2:])         # the person has scrolled down a long way
    e = ask.list(9)
    assert "AXStartElement" in world.search and "link:Result 295" in e and "link:Result 3" not in e


def test_a_browser_that_does_not_know_the_question(ask, page):
    page("com.apple.Safari", 8).found = None
    assert {"link:Result 3", "field:Search the web"} <= set(ask.list(9))


def test_a_button_that_calls_itself_a_tick(ask, page):
    """Nobody is asked before a click on something to tick, so a wide one with words on it does not count as one."""
    p = page("com.google.Chrome")
    p.kids[0].kids[0] = El("AXCheckBox", at=(100, 200, 300, 30), AXSubrole="AXSwitch", AXTitle="Delete the account")
    p.kids[0].kids[1] = El("AXCheckBox", at=(410, 200, 14, 14), AXTitle="Agree")
    for kid in p.kids[0].kids[:2]:
        kid.up, kid.pid = p.kids[0], 1
    assert ask.at(200, 210)["role"] == "button" and ask.at(415, 205)["role"] == "checkbox"


# ------------------------------------------------------------------ trouble


@pytest.fixture
def large(ask):
    deep = [El("AXGroup", [El("AXGroup", [button(f"b{i}-{j}", (10 + 14 * j, 40 + 9 * i, 12, 8)) for j in range(12)], at=(5, 40 + 9 * i, 1400, 9))], at=(5, 40 + 9 * i, 1400, 9))
            for i in range(100)]
    world.window(2, 1, (0, 24, 1512, 950))
    return world.program(1, "/x/Large.app/Contents/MacOS/Large", [El("AXWindow", deep, at=(0, 24, 1512, 950), number=2)])


@pytest.mark.skipif(sys.platform == "win32", reason="its shortest sleep is 15 ms")
@pytest.mark.parametrize("seconds, enough", [(0.13, 30), (0.06, 10)])
def test_the_time_is_kept(ask, large, seconds, enough):
    """And what there is by then is handed over. A computer that stands still for a moment may spoil a try or two, a reader that is late or finds too
    little spoils all of them."""
    world.LATENCY = 0.0004
    tries = []
    while not tries or tries[-1][0] >= seconds + 0.02 or tries[-1][1] < enough:
        assert len(tries) < 5, f"(seconds, found): {tries}"
        began = time.monotonic()
        ask.list(2, seconds=seconds)
        tries.append((round(time.monotonic() - began, 3), len(ask.found)))


def test_what_there_was_no_time_for_is_read_afterwards(ask, large):
    ask.worker.idle(), ask.worker.idle()
    ask.worker.ahead = True
    world.LATENCY = 0.0004
    ask.list(2, seconds=0.06)
    assert not ask.worker.ahead
    ask.list(2)
    ask.worker.ahead = True
    ask.list(2)
    assert ask.worker.ahead


def test_a_line_that_was_only_half_read_is_asked_again(ask, files, monkeypatch, mac):
    """The time was up between its cells. It must not be called after what is known by chance: "Today"."""
    plain = mac.a11y_tree.Reader.walk

    def walk(self, tops):
        plain(self, tops)
        line = next(n for n in self.nodes if n.role == "AXRow")
        line.kids, line.waiting = line.kids[1:], 1
    monkeypatch.setattr(mac.a11y_tree.Reader, "walk", walk)
    assert "row:file 0.txt Today" in ask.list(11)


def test_a_program_that_hangs(ask, large, mac):
    large.hangs = True
    mac.a11y_api.patience(0.05)
    began = time.monotonic()
    assert ask.list(2, seconds=0.13) == {}
    assert world.questions == 1 and time.monotonic() - began < 0.3 * SLOW, "one question, and no more after that"
    world.questions = 0
    assert ask.at(500, 400) == {} and world.questions == 1


def test_a_program_that_begins_to_hang(ask, large, mac, monkeypatch):
    plain, left = mac.a11y_api.several, iter(range(200))

    def later(*a):
        large.hangs = next(left, None) is None
        return plain(*a)
    monkeypatch.setattr(mac.a11y_api, "several", later)
    mac.a11y_api.patience(0.02)
    ask.list(2)
    assert len(ask.found) > 10


def test_nothing_is_asked_twice_ahead_of_a_question(ask, page):
    page("com.google.Chrome", 3)
    ask.worker.idle()
    assert world.log == [(1, "AXApplication")], "one that comes forward is asked for its role: that wakes its pages up"
    ask.worker.idle()
    assert len(world.log) == 1
    ask.worker.since -= 1
    ask.worker.idle()
    looked = len(world.log)
    assert looked > 5, "and then it is looked at"
    ask.worker.idle()
    assert len(world.log) == looked


def test_single_programs_only_is_not_enough(mac):
    assert mac.reader.allowed()
    world.trusted.update(all=False)
    assert not mac.reader.allowed(), "AXIsProcessTrusted alone would say yes"


def test_the_button_that_return_presses(ask, form):
    """A Mac says of no button that it has the keyboard."""
    window = form.kids[0]
    form.more["AXFocusedWindow"] = window
    assert "default" not in ask.focused()
    window.more["AXDefaultButton"] = El("AXButton", AXTitle="Send")
    assert ask.focused()["default"] == "Send" and ask.focused()["name"] == "Email"
    window.add(El("AXSheet", at=(300, 100, 300, 200), AXDefaultButton=El("AXButton", AXTitle="Delete")))
    assert ask.focused()["default"] == "Delete", "the sheet has the keyboard"
    del form.more["AXFocusedUIElement"]
    assert ask.focused() == {"default": "Delete"}
