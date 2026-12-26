"""Programs made with GTK 4 and GTK 3: every place against the pixels, and what must never be told."""
import json

import pytest

from . import a11y_kit as kit
from .a11y_colours import COLOURS, NAMES
from .a11y_kit import coloured, item, middle, same_box

pytestmark = pytest.mark.desk
SECRETS = ("hunter2", "topsecret")


@pytest.fixture(scope="module", params=[(4, 2), (3, 2), (4, 1), (3, 1)], ids=lambda p: f"gtk{p[0]}-x{p[1]}")
def on(request):
    version, scale = request.param
    b = kit.on(scale).fresh()
    b.version, b.title = version, f"GTK {version} widgets"
    b.show(b.title, "/usr/bin/python3", kit.HERE / "a11y_window.py", version)
    b.first = b.snapshot(title=b.title, budget=140)
    b.press = lambda name, role="": b.click(*middle(item(b.items(b.title), name, role)))
    yield b
    assert "Traceback" not in (log := b.complaints()), log


def test_every_place_is_right_to_the_pixel(on):
    window, items, picture = on.window(title=on.title), on.items(on.title), on.picture()
    # GTK 3 has names of its own for these two.
    names = NAMES | ({"search": "Search", "save": "Save"} if on.version == 3 else {})
    wrong = []
    for key, colour in COLOURS.items():
        true = coloured(picture, colour, window)
        if key == "count":                      # only the part with the number is told, not the buttons beside it
            found = [i for i in items if i["role"] == "number field"]
            true = true[0], true[1], found[0]["w"], true[3]
        elif key == "volume":
            found = [i for i in items if i["role"] == "slider"]
        else:
            found = [i for i in items if i["name"] == names[key]]
        if key == "switch":                     # its white knob covers the right half
            true = true[0], true[1], found[0]["w"], true[3]
        assert len(found) == 1, (key, found)
        wrong += [bad] if (bad := same_box(found[0], true, 2 * on.scale)) else []
    assert not wrong, "\n".join(wrong)


def test_what_they_are_called_and_how_they_are(on):
    items = on.items(on.title)
    said = {(i["role"], i["name"]): i["state"] for i in items}
    assert said["field", "Name"] == 'focused "Somchai"' and said["field", "A note"] == "empty"
    assert said["password field", "Secret word"] == "" and said["password field", "Password again"] == ""
    assert said["checkbox", "Remember me"] == "checked" and said["toggle button", "Bold"] == "pressed"
    assert said["button", "ส่งเลย"] == "" and said["button", "Disabled"] == "disabled"
    assert said["tab", "General"] == "selected" and said["tab", "Advanced"] == ""
    assert next(i for i in items if i["role"] == "slider")["state"] == '"30"' and next(i for i in items if i["role"] == "number field")["state"] == '"7"'
    lines = [i for i in items if i["name"].startswith("line ") and i["role"] in ("row", "cell")]
    assert [i["name"] for i in lines[:3]] == ["line 0", "line 1", "line 2"] and len(lines) < 9
    assert len({(i["name"], i["x"], i["y"]) for i in items}) == len(items) and all(len(i["name"]) <= 60 for i in items)


def test_passwords_are_never_told(on):
    heard = [on.items(on.title), on.focused()]
    for name in ("Secret word", "Password again"):
        x, y = middle(item(on.items(on.title), name))
        there = on.at(x=x, y=y)["value"]
        assert there["password"] and there["editable"] and there["name"] == name, there
        on.click(x, y)
        now = on.focused()["value"]
        assert now["password"] and now["editable"] and now["name"] in (name, ""), now
        heard += [there, now, on.items(on.title)]
    assert not any(s in json.dumps(heard, ensure_ascii=False) for s in SECRETS)
    on.press("Name", "field")
    now = on.focused()["value"]
    assert (now["role"], now["name"], now["password"], now["editable"], now["window"]) == ("field", "Name", False, True, on.title)


def test_a_point_gives_the_same_answer_as_the_list(on):
    for i in on.items(on.title):
        x, y = middle(i)
        there = on.at(x=x, y=y)["value"]
        assert there and there["window"] == on.title, (i, there)
        # A line of a table is a row in one and a cell in the other.
        assert there["name"] == i["name"] and (there["role"] == i["role"] or {there["role"], i["role"]} == {"row", "cell"}), (i, there)
    x, y, w, h = on.window(title=on.title)["rect"]
    empty = on.at(x=x + w - 30 * on.scale, y=y + h - 30 * on.scale)["value"]
    assert empty["name"] == "" and not empty["password"] and not empty["editable"]


def test_a_menu_comes_first_and_hides_what_it_covers(on):
    before = on.items(on.title)
    on.press("Actions")
    try:
        items = on.items(on.title)
        entries = [i for i in items if i["role"] in ("menu item", "menu", "button") and i["name"] in ("First action", "ลบไฟล์", "More")]
        assert [i["name"] for i in items[:3]] == ["First action", "ลบไฟล์", "More"] and len(entries) == 3
        for i in entries:
            assert on.at(x=middle(i)[0], y=middle(i)[1])["value"]["name"] == i["name"]
        last = entries[-1]
        for i in items[3:]:
            x, y = middle(i)
            assert not (last["x"] <= x < last["x"] + last["w"] and entries[0]["y"] <= y < last["y"] + last["h"]), i
        on.click(*middle(entries[1]))
        assert [i["name"] for i in on.items(on.title)][:3] == [i["name"] for i in before][:3]      # it was the right place: the menu has closed
    finally:
        on.key("Escape")


def test_an_open_list(on):
    box = next(i for i in on.items(on.title) if i["role"] == "combo box")
    on.click(*middle(box))
    try:
        phuket = item(on.items(on.title), "Phuket")
        assert on.at(x=middle(phuket)[0], y=middle(phuket)[1])["value"]["name"] == "Phuket"
        on.click(*middle(phuket))
        assert next(i for i in on.items(on.title) if i["role"] == "combo box")["name"] == "Phuket"
    finally:
        on.key("Escape")


def test_under_another_window(on):
    """It is asked for as if it were in front, and tells only what one can see of it."""
    window, everything = on.window(title=on.title), on.items(on.title)
    try:
        on.show("Calculator", "gnome-calculator")
        calculator = on.window(title="Calculator")
        send = item(everything, "ส่งเลย")
        on.desk.probe("window", "place", calculator["xid"], send["x"] + 20, send["y"] - 20, 400 * on.scale, 500 * on.scale)
        on.quiet()
        left, top, w, h = on.window(title="Calculator")["rect"]
        seen = on.items(on.title)
        assert "Name" in [i["name"] for i in seen] and "ส่งเลย" not in [i["name"] for i in seen]
        assert not [i for i in seen if left <= middle(i)[0] < left + w and top <= middle(i)[1] < top + h]
        assert on.at(x=middle(send)[0], y=middle(send)[1])["value"]["window"] == "Calculator"
        assert on.focused()["value"].get("window", "Calculator") == "Calculator"
        # Our own windows do not count: told that the calculator is one of ours, the reader looks through it.
        on.ignore(windows=[calculator["xid"]])
        assert "ส่งเลย" in [i["name"] for i in on.items(on.title)]
        assert on.at(x=middle(send)[0], y=middle(send)[1])["value"]["name"] == "ส่งเลย"
        assert on.focused()["value"]["window"] == window["title"]
    finally:
        on.ignore(windows=[])
        on.end("gnome-calculator")
        on.activate(title=on.title)
        on.quiet()


def test_a_window_that_is_gone(on):
    assert on.snapshot_of(active={"xid": 0x1fffff0, "title": "x", "pid": 1})["value"] == []
    assert on.snapshot_of(active={})["ms"] < 1200


def test_quick_enough(on):
    # The very first look had been prepared by the reader itself when the window came up.
    print(f"first look: {len(on.first['value'])} of {len(on.items(on.title))} things in {on.first['ms']:.0f} ms")
    assert on.first["ms"] <= 160
    times = sorted(on.snapshot(title=on.title, budget=140)["ms"] for _ in range(15))
    hits = sorted(on.at(x=middle(i)[0], y=middle(i)[1], budget=80)["ms"] for i in on.items(on.title)[:15])
    print(f"snapshot {times[7]:.0f} ms (slowest {times[-1]:.0f}), point {hits[7]:.0f} ms (slowest {hits[-1]:.0f})")
    assert times[-1] <= 160 and hits[-1] <= 100
