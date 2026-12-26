"""LibreOffice, Files, the terminal, Help and GNOME's own bar and dock."""
import json
import time

import pytest

from . import a11y_kit as kit
from .a11y_kit import item, middle

pytestmark = pytest.mark.desk


@pytest.fixture(scope="module", params=[2, 1], ids=["x2", "x1"])
def on(request):
    b = kit.on(request.param).fresh()
    yield b
    assert "Traceback" not in (log := b.complaints()), log


def names(items):
    return [i["name"] for i in items]


def focused(b, tries=20):
    """What has the keyboard, once the program has said so."""
    for _ in range(tries):
        if now := b.focused()["value"]:
            return now
        time.sleep(0.1)
    return {}


def test_libreoffice(on):
    b = on
    b.show("LibreOffice Calc", "libreoffice", "--norestore", "--nologo", "--calc", seconds=60)
    time.sleep(2)
    for w in b.windows():
        if "Tip of the Day" in w["title"]:
            b.desk.probe("window", "close", w["xid"])
    b.show("LibreOffice Calc")
    items = b.items("LibreOffice Calc", limit=150)
    for name in ("File", "Edit", "Format", "Bold", "Font Name", "Font Size", "Sheet1", "Save"):
        assert name in names(items), names(items)
    assert item(items, "File")["role"] == "menu" and item(items, "Sheet1")["state"] == "selected" and names(items).count("Formula Tool Bar") == 2
    # Its places are repaired by us: the buttons must react where we say they are.
    b.click(*middle(item(items, "Bold", "toggle button")))
    assert "pressed" in item(b.items("LibreOffice Calc", limit=150), "Bold", "toggle button")["state"]
    # A sheet has two thousand million cells. They are not listed, but known one by one.
    x, y = middle(item(items, "Bold", "toggle button"))
    cell = b.at(x=x, y=y + 200 * b.scale)["value"]
    assert cell["role"] == "cell" and cell["editable"] and cell["name"][0].isalpha() and cell["name"][-1].isdigit()
    b.click(x, y + 200 * b.scale)
    assert focused(b)["name"] == cell["name"]
    b.key("Down")
    assert focused(b)["name"] == cell["name"][0] + str(int(cell["name"][1:]) + 1)
    b.person(["type", "abc"])
    typing = focused(b)
    assert typing["editable"] and "abc" not in typing["name"]                   # the text itself is not a name
    b.key("Escape")
    assert focused(b)["role"] == "cell"


def test_a_menu_and_a_dialog_of_libreoffice(on):
    b = on
    b.click(*middle(item(b.items("LibreOffice Calc"), "File", "menu")))
    items = b.items("LibreOffice Calc")
    wanted = item(items, "Save As...", "menu item")
    assert names(items)[0] == "New" and items[0]["role"] == "menu" and "Open..." in names(items)[:4]
    assert b.at(x=middle(wanted)[0], y=middle(wanted)[1])["value"]["name"] == "Save As..."
    b.click(*middle(wanted))
    until = time.monotonic() + 15
    while not (dialog := b.window(title="Save")):
        assert time.monotonic() < until
        time.sleep(0.2)
    b.quiet()
    b.activate(title="Save")
    now = focused(b)
    assert now["editable"] and now["window"] == dialog["title"] and now["role"] == "field", now
    items = b.items("Save")
    assert {"Cancel", "Save"} <= set(names(items)), names(items)
    # The password for the file: LibreOffice asks for it in a dialog of its own.
    b.click(*middle(item(items, "Save with password", "checkbox")))
    b.click(*middle(item(b.items("Save"), "Save", "button")))
    until = time.monotonic() + 15
    while not (dialog := b.window(title="Password")):
        assert time.monotonic() < until, [w["title"] for w in b.windows()]
        time.sleep(0.2)
    b.quiet()
    b.activate(title=dialog["title"])
    b.person(["type", "hunter2"])
    now, items = focused(b), b.items(dialog["title"])
    assert now["password"] and now["editable"] and now["role"] == "password field", now
    assert "password field" in [i["role"] for i in items] and "hunter2" not in json.dumps([now, items])
    b.key("Escape")
    b.key("Escape")
    b.end("soffice.bin", "oosplash")


def test_files(on):
    b = on
    folder = b.desk.home / "Documents/many"
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(1, 301):
        (folder / f"ใบเสนอราคา {i:03d}.txt").write_text(str(i))
    b.show("many", "nautilus", "--new-window", folder)
    b.desk.probe("window", "place", b.window(title="many")["xid"], 100 * b.scale, 60 * b.scale, 1000 * b.scale, 700 * b.scale)
    b.quiet()
    for view in ("1", "2"):                         # as a list and as icons
        b.key(f"ctrl+{view}")
        looks = [b.snapshot(title="many", budget=140) for _ in range(3)]
        items = b.items("many")
        print("Files, 300 files:", ", ".join(f"{len(r['value'])} of {len(items)} things in {r['ms']:.0f} ms" for r in looks))
        files = [i for i in items if i["name"].startswith("ใบเสนอราคา") and i["role"] in ("row", "cell")]
        assert max(r["ms"] for r in looks) <= 160 and len(files) > 8 and names(files)[:2] == ["ใบเสนอราคา 001.txt", "ใบเสนอราคา 002.txt"] and "Documents" in names(items)
        for i in (files[1], files[-2]):
            assert b.at(x=middle(i)[0], y=middle(i)[1])["value"]["name"] == i["name"]
        b.click(*middle(files[1]))
        until = time.monotonic() + 3
        while "selected" not in item(b.items("many"), files[1]["name"], files[1]["role"])["state"]:
            assert time.monotonic() < until, "the click did not select the file"
    b.click(*middle(files[1]), 3)
    items = b.items("many")
    trash = item(items, "Move to Trash")
    assert trash["role"] == "menu item" and items[0]["role"] == "menu item" and "disabled" not in trash["state"]
    assert b.at(x=middle(trash)[0], y=middle(trash)[1])["value"]["name"] == "Move to Trash"
    b.key("Escape")
    b.end("nautilus")


def test_a_terminal_that_asks_for_a_password(on):
    b = on
    b.show("Terminal", "gnome-terminal")
    now = focused(b)
    assert (now["role"], now["editable"], now["password"]) == ("terminal", True, False), now
    b.person(["type", 'read -s -p "[sudo] password for me: " x'], ["key", "Return"], ["wait", 0.5])
    now, there = focused(b), b.at(x=b.window(title="Terminal")["rect"][0] + 300 * b.scale, y=b.window(title="Terminal")["rect"][1] + 200 * b.scale)["value"]
    assert now["password"] and there["password"] and there["role"] == "terminal"
    b.key("Return")
    time.sleep(0.3)
    assert not focused(b)["password"]
    b.end("gnome-terminal-server", "gnome-terminal")


def test_a_page_in_a_webkit_program(on):
    b = on
    b.show("Help", "yelp", seconds=30)
    until = time.monotonic() + 15
    while not (links := [i for i in b.items("Help") if i["role"] == "link"]):
        assert time.monotonic() < until, names(b.items("Help"))
        time.sleep(0.5)
    b.quiet()
    first = [i for i in b.items("Help") if i["role"] == "link"][0]
    assert b.at(x=middle(first)[0], y=middle(first)[1])["value"]["name"] == first["name"]
    before = b.window(title="Help") or {"title": ""}
    b.click(*middle(first))
    time.sleep(1)
    assert [i["name"] for i in b.items(before["title"]) if i["role"] == "link"] != [i["name"] for i in links]       # the link was there
    b.end("yelp")


def test_the_desktop_itself(on):
    b = on
    r, items = b.snapshot(budget=140), b.items()
    print(f"the desktop itself: {len(r['value'])} of {len(items)} things in {r['ms']:.0f} ms")
    assert {"Files", "Google Chrome", "System"} <= set(names(items)) and r["ms"] <= 160, names(items)
    files, system = item(items, "Files"), item(items, "System")
    w, h = b.desk.size
    assert files["x"] < 80 * b.scale and system["x"] > w - 100 * b.scale and system["y"] < 40 * b.scale
    assert b.at(x=middle(files)[0], y=middle(files)[1])["value"]["name"] == "Files"
    b.click(*middle(system))
    items = b.items()
    try:
        assert "Dark Style" in names(items)[:9] and "" not in names(items), names(items)
        dark = item(items, "Dark Style")
        there = b.at(x=middle(dark)[0], y=middle(dark)[1])["value"]
        assert (there["name"], there["app"], there["window"]) == ("Dark Style", "gnome-shell", "")
    finally:
        b.key("Escape")


MUTE = """import ctypes as C, time
x = C.CDLL('libX11.so.6'); x.XOpenDisplay.restype = C.c_void_p; d = C.c_void_p(x.XOpenDisplay(None)); x.XCreateSimpleWindow.restype = C.c_ulong
w = C.c_ulong(x.XCreateSimpleWindow(d, C.c_ulong(x.XDefaultRootWindow(d)), 0, 0, 800, 600, 0, C.c_ulong(0), C.c_ulong(0x336699)))
x.XStoreName(d, w, b'Mute program'); x.XMapWindow(d, w); x.XSync(d, 0); time.sleep(600)"""


def test_a_program_that_tells_nothing(on):
    b = on
    b.show("Mute program", "/usr/bin/python3", "-c", MUTE)
    r, w = b.snapshot(title="Mute program", budget=140), b.window(title="Mute program")["rect"]
    there = b.at(x=w[0] + w[2] // 2, y=w[1] + w[3] // 2, budget=80)
    assert there["value"] == {} and there["ms"] < 80 and b.focused(budget=80)["value"] == {} and r["ms"] <= 160
    # But the buttons of the title bar, which GNOME draws, are known and where we say they are.
    assert names(r["value"]) == ["Minimize", "Maximize", "Close"]
    x, y = middle(item(r["value"], "Close"))
    assert b.at(x=x, y=y)["value"]["name"] == "Close"
    b.click(x, y)
    assert not b.window(title="Mute program")
