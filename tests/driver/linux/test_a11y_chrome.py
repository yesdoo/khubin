"""Web pages in Chrome: true places, and nothing that a click in its middle would miss."""
import json
import time
import warnings

import pytest

from . import a11y_kit as kit
from .a11y_kit import coloured, item, middle, same_box

pytestmark = pytest.mark.desk
PAGE = kit.HERE.as_uri() + "/a11y_page.html"
COLOURS = {"Send now": "#ff0101", "Disabled one": "#02ff02", "A link": "#0303ff", "Your name": "#ffff04", "Password": "#ff05ff", "Province": "#06ffff", "General": "#880707",
           "Advanced": "#088808", "Item one": "#113355", "Item two": "#335511", "Message": "#ffddaa", "ตกลง": "#aa09ff", "Rich editor": "#ccffcc", "In frame": "#ff880a",
           "Frame secret": "#88ff0b", "Icon only": "#0f3f77", "Search here": "#abcdef", "Bold": "#fedcba", "Options": "#badcfe", "One-time code": "#dcbafe", "Open dialog": "#cafe0c"}


def chrome(b, address, *flags):
    b.desk.spawn(["google-chrome", "--start-maximized", *flags, address])


@pytest.fixture(scope="module", params=[2, 1], ids=["x2", "x1"])
def on(request):
    b = kit.on(request.param).fresh()
    chrome(b, PAGE, "--force-renderer-accessibility")
    b.title = "Coloured page"
    b.show(b.title)
    until = time.monotonic() + 15
    while "Send now" not in [i["name"] for i in b.items(b.title)]:
        assert time.monotonic() < until, "the page does not show up"
        time.sleep(0.2)
    b.quiet()
    yield b
    assert "Traceback" not in (log := b.complaints()), log


def open_page(b, name, html):
    """Another page in the same window, in front when this returns."""
    f = b.desk.home / f"{name}.html"
    f.write_text(f"<!doctype html><meta charset=utf-8><title>{name}</title>{html}", "utf-8")
    chrome(b, f.as_uri())
    b.show(name)


def test_every_place_is_right_to_the_pixel(on):
    def wrong():
        window, items, picture = on.window(title=on.title), on.items(on.title), on.picture()
        return [bad for name, colour in COLOURS.items() if (bad := same_box(item(items, name), coloured(picture, colour, window), 1))]
    began, first = time.monotonic(), wrong()
    if first:           # Of a button in whose middle a busy Chrome still names something else, the reader tells only the third that it is sure of (_edges in
        # a11y_pages.py). A click there is right, but when Chrome has time the button has to be there as a whole.
        while (left := wrong()) and time.monotonic() - began < 8:
            time.sleep(0.1)
        assert not left, "\n".join(left)
        warnings.warn(f"right only after {time.monotonic() - began:.1f} s; before: {first}")


def test_what_they_are_called_and_how_they_are(on):
    items = on.items(on.title)
    said = {(i["role"], i["name"]): i["state"] for i in items}
    assert said["tab", "Coloured page"] == "selected"                       # the browser's own tab, without its memory use
    assert said["button", "Back"] == "disabled" and said["field", "Address and search bar"] == "" and ("button", "Reload") in said
    assert said["button", "Send now"] == "" and said["button", "Disabled one"] == "disabled" and ("link", "A link") in said
    assert said["field", "Your name"] == '"สมชาย"' and said["field", "Search here"] == "empty" and said["field", "Message"] == ""
    assert said["checkbox", "Remember me"] == "checked" and said["radio button", "Red"] == "checked" and said["radio button", "Blue"] == ""
    assert said["combo box", "Province"] == '"Bangkok"' and said["tab", "General"] == "selected" and said["slider", "Volume"] == '"30"'
    assert said["toggle button", "Bold"] == "pressed" and said["field", "One-time code"] == 'read-only "123"' and said["button", "ตกลง"] == ""
    names = [n for _, n in said]
    assert "Far below" not in names and "Item hidden by scroll" not in names and "ยกเลิก" not in names and "Head" not in names and "Chiang Mai" not in names


def test_a_point_gives_the_same_answer_as_the_list(on):
    for i in on.items(on.title):
        there = on.at(x=middle(i)[0], y=middle(i)[1])["value"]
        if there["role"] == "document web":     # so Chrome answers as long as it has no time to look; see the beginning of a11y_pages.py
            time.sleep(0.5)
            there = on.at(x=middle(i)[0], y=middle(i)[1])["value"]
        said = "button" if i["role"] == "toggle button" else i["role"]          # on a page only an <input> is believed to be a mere switch
        assert (there["role"], there["name"], there["password"]) == (said, i["name"], i["role"] == "password field"), (i, there)
        assert there["app"] == "Google-chrome" and there["window"].startswith("Coloured page")


def test_the_title_of_a_page_is_not_the_name_of_what_is_on_it(on):
    x, y, w, h = on.window(title=on.title)["rect"]
    assert on.at(x=x + w - 40 * on.scale, y=y + h - 40 * on.scale)["value"]["name"] == ""


def test_passwords_are_never_told(on):
    heard = [on.items(on.title)]
    for name in ("Password", "Frame secret"):
        on.click(*middle(item(on.items(on.title), name)))
        now = on.focused()["value"]
        assert (now["role"], now["name"], now["password"], now["editable"]) == ("password field", name, True, True)
        heard += [now, on.items(on.title)]
    assert "hunter2" not in json.dumps(heard) and '"abc"' not in json.dumps(heard, ensure_ascii=False)
    on.key("ctrl+l")                            # the page goes on calling its field focused
    now = on.focused()["value"]
    assert (now["name"], now["password"], now["editable"]) == ("Address and search bar", False, True)
    assert [i["name"] for i in on.items(on.title) if "focused" in i["state"]] == ["Address and search bar"]
    on.key("Escape", "Escape")


def test_an_entry_cut_off_by_the_box_it_scrolls_in(on):
    cut = item(on.items(on.title), "Item cut in half")
    x, y, w, h = coloured(on.picture(), "#551133", on.window(title=on.title))
    assert x <= middle(cut)[0] <= x + w and y <= middle(cut)[1] <= y + h


def test_an_open_list(on):
    on.click(*middle(item(on.items(on.title), "Province")))
    try:
        items = on.items(on.title)
        assert [i["name"] for i in items[:3]] == ["Bangkok", "Chiang Mai", "Phuket"] and items[0]["role"] == "menu item"
        assert on.at(x=middle(items[2])[0], y=middle(items[2])[1])["value"]["name"] == "Phuket"
        on.click(*middle(items[2]))
        assert item(on.items(on.title), "Province")["state"].endswith('"Phuket"')
    finally:
        on.key("Escape")


def test_a_dialog_hides_the_page_below_it(on):
    on.click(*middle(item(on.items(on.title), "Open dialog")))
    window, items, picture = on.window(title=on.title), on.items(on.title), on.picture()
    assert [i["name"] for i in items[:3]] == ["Reason", "ยกเลิก", "ลบ"]
    for name, colour in {"ยกเลิก": "#c0ffee", "ลบ": "#facade", "Reason": "#feed0d"}.items():
        assert not same_box(item(items, name), coloured(picture, colour, window), 1)
        assert on.at(x=middle(item(items, name))[0], y=middle(item(items, name))[1])["value"]["name"] == name
    on.key("Escape")
    assert "Reason" not in [i["name"] for i in on.items(on.title)]


def test_the_browsers_own_menu(on):
    on.click(*middle(item(on.items(on.title), "Chrome", "button")))
    try:
        items = on.items(on.title)
        new = next(i for i in items[:6] if i["role"] == "menu item" and i["name"].startswith("New window"))
        assert on.at(x=middle(new)[0], y=middle(new)[1])["value"]["name"] == new["name"]
    finally:
        on.key("Escape")


WRAPPED = """<style>body{margin:0;font:20px/34px sans-serif}p,button,div{position:absolute}</style>
<p style="left:40px;top:40px;width:400px">Some words come before the link <a href="#a" onclick="document.title='first hit'">this link wraps over</a> and it goes on after that.</p>
<p style="left:40px;top:240px;width:400px">More words that come before it <a href="#b" onclick="document.title='second hit'">this one is a link so long that it takes three whole lines in this column</a> end.</p>
<button style="left:600px;top:40px;width:200px;height:60px">Covered</button><div style="left:560px;top:20px;width:300px;height:100px;background:#fd8">A banner without any role</div>
<button style="left:600px;top:200px;width:200px;height:60px" onclick="document.title='half hit'">Half covered</button>
<div style="left:560px;top:225px;width:300px;height:100px;background:#fd8">Another one <button style="left:40px;top:40px">Got it</button></div>"""


def test_links_over_two_lines_and_things_under_a_banner(on):
    open_page(on, "Wrapped page", WRAPPED)
    listed = on.items("Wrapped page")
    names = {i["name"]: i for i in listed}
    assert "Covered" not in names and "Got it" in names
    for name, title in (("this link wraps over", "first hit"), ("Half covered", "half hit"), ("this one is a link so long that it takes three whole lines…", "second hit")):
        assert name in names, list(names)
        on.click(*middle(names[name]))
        assert on.window(title="hit")["title"].startswith(title)
    # Chrome remembers the last thing it was asked about; that must not hide what lies in it.
    x, y, w, h = on.window(title="hit")["rect"]
    on.at(x=x + w - 40 * on.scale, y=y + h - 40 * on.scale)
    now = {i["name"] for i in on.items("hit")}
    assert set(names) - {"Wrapped page"} <= now and "Covered" not in now


def test_a_giant_page(on):
    rows = "".join(f"<tr><td><input type=checkbox aria-label='tick {i}'><td><a href='#{i}'>Order QT-{i:05d}</a><td>Customer {i}<td><button>Open</button></tr>" for i in range(1500))
    open_page(on, "Giant page", f"<table>{rows}</table>")
    times = []
    for _ in range(6):                          # the first searches may be too late; what they find is there for the next
        r = on.snapshot(title="Giant page", budget=140)
        times.append(r["ms"])
        time.sleep(0.4)
    names = [i["name"] for i in r["value"]]
    print(f"a page with 4,500 controls: {[round(t) for t in times]} ms")
    assert max(times) <= 160 and len(names) >= 40 and "tick 0" in names and "Order QT-00003" in names and "tick 700" not in names


def test_quick_enough(on):
    on.show(on.title) if on.window(title=on.title) else (chrome(on, PAGE), on.show(on.title))
    times = sorted(on.snapshot(title=on.title, budget=140)["ms"] for _ in range(15))
    hits = sorted(on.at(x=middle(i)[0], y=middle(i)[1], budget=80)["ms"] for i in on.items(on.title)[:15])
    print(f"snapshot {times[7]:.0f} ms (slowest {times[-1]:.0f}), point {hits[7]:.0f} ms (slowest {hits[-1]:.0f})")
    assert times[-1] <= 160 and hits[-1] <= 100


def test_a_chrome_that_shows_only_its_own_buttons(on):
    """Without the option the page stays unknown, and that is quickly known."""
    on.fresh()
    chrome(on, PAGE)
    on.show(on.title)
    r = on.snapshot(title=on.title, budget=140)
    assert "Send now" not in [i["name"] for i in r["value"]] and r["ms"] <= 160
