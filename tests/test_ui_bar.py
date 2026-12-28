"""The whole ui on a virtual desktop, started like the core starts it, used with a real mouse and keyboard.

The rules that matter most: the bar never takes the keyboard uninvited, never blocks what lies below it, and is there at
once when it is called.

KHUBIN_TEST_CALM=1 runs them on a desktop with animations switched off, where the bar must not move either.
"""
import asyncio
import json
import os
import re
import subprocess
import sys
import time

import pytest

if sys.platform != "linux":
    pytest.skip("the windows of GNOME", allow_module_level=True)

from bench import desk as desks
from bench.ui_gallery import OPTIONS, VALUES, Player, close_overview
from khubin.ui.words import words

EDITOR = "Catcher"
# A program for the person to work in: it fills the screen, writes down every click and key, and has a menu below the right button.
CATCHER = """
import sys, gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk
GLib.set_prgname("catcher")
Gdk.set_program_class("Catcher")
w = Gtk.Window(title="Work")
w.set_default_size(1200, 800)
w.set_decorated(False)
css = Gtk.CssProvider()
css.load_from_data(b"window { background: #fafafa; }")
w.get_style_context().add_provider(css, 800)
w.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
say = lambda *a: print(*a, flush=True)
menu = Gtk.Menu()
for name in ("One", "Two", "Three", "Four", "Five", "Six"):
    menu.append(Gtk.MenuItem(label=name))
menu.show_all()
w.connect("button-press-event", lambda _w, e: e.button == 3 and menu.popup_at_pointer(e))
w.connect("button-press-event", lambda _w, e: say("click", round(e.x_root), round(e.y_root)) or True)      # True: handled, or it comes twice
w.connect("key-press-event", lambda _w, e: say("key", Gdk.keyval_name(e.keyval)))
whole = lambda: w.get_window().get_state() & Gdk.WindowState.FULLSCREEN
w.connect("key-press-event", lambda _w, e: (w.unfullscreen() if whole() else w.fullscreen()) if e.keyval == Gdk.KEY_F11 else None)
w.show_all()
GLib.timeout_add(300, lambda: w.maximize() or not w.is_maximized())
Gtk.main()
"""
# Another program, whose window lies in front of that one, below the bar.
ABOVE = """
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk
GLib.set_prgname("above")
Gdk.set_program_class("Above")
w = Gtk.Window(title="Above")
w.set_default_size(900, 500)
w.set_keep_above(True)
w.move(500, 90)
w.show_all()
w.present()
Gtk.main()
"""
# Watches one pixel of the screen (real pixels) and tells when it has the colour of the bar.
WATCH = """
import ctypes as C, sys, time
x = C.CDLL("libX11.so.6")
x.XOpenDisplay.restype, x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = C.c_void_p, C.c_ulong, [C.c_void_p]
x.XGetImage.restype, x.XGetImage.argtypes = C.c_void_p, [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_ulong, C.c_int]
x.XGetPixel.restype, x.XGetPixel.argtypes = C.c_ulong, [C.c_void_p, C.c_int, C.c_int]
d = x.XOpenDisplay(None); root = x.XDefaultRootWindow(d); px, py = int(sys.argv[1]), int(sys.argv[2])
print("watching", flush=True)
end = time.monotonic() + 5
while time.monotonic() < end:
    v = x.XGetPixel(x.XGetImage(d, root, px, py, 1, 1, 0xFFFFFFFF, 2), 0, 0) & 0xFFFFFF
    if max(v >> 16, v >> 8 & 255, v & 255) < 48 and (v & 255) >= (v >> 16):
        print(time.monotonic(), flush=True)
        break
    time.sleep(0.001)
"""


@pytest.fixture(scope="module")
def desk():
    try:
        d, _ = desks.start(os.environ.get("KHUBIN_TEST_DESK", "ui-tests"), desks.Options(animations=not os.environ.get("KHUBIN_TEST_CALM")), owner=os.getpid())
    except desks.DeskError as e:
        pytest.skip(f"no virtual desktop: {e}")
    for w in d.probe("windows"):                    # left on a desk that an earlier run of these tests used
        if w["app"] == EDITOR:
            d.probe("window", "close", w["id"])
    close_overview(d)
    d.spawn([sys.executable, "-c", CATCHER], log="catcher")
    for _ in range(100):
        time.sleep(0.1)
        w = next((w for w in d.probe("windows") if w["app"] == EDITOR), None)
        if w and w["active"] and w["maximized"]:
            return d
        if w:
            d.probe("window", "front", w["id"])
    pytest.fail("the window to work in did not come up")


@pytest.fixture
async def ui(desk):
    for w in desk.probe("windows"):
        if w["app"] == EDITOR:
            desk.probe("window", "front", w["id"])
    p = await Player(desk).start()
    p.cast("settings", values={**VALUES, "language": "en"}, options=OPTIONS, open=False)
    p.cast("theme", background="", text="", accent="")
    await p.away(0.1)
    yield p
    await p.stop()
    assert not [line for line in p.log if "went" in line or "Traceback" in line or "Error" in line], p.log


def caught(desk) -> list[str]:
    return (desk.dir / "log" / "catcher.log").read_text().splitlines()


async def shown(ui, focus=False) -> tuple:
    ui.cast("show", focus=focus)
    await asyncio.sleep(0.5)
    return ui.shape()[0]


async def test_it_starts_like_the_core_expects(ui):
    assert ui.ids["ready"] and len({ui.ids[n] for n in ("bar", "overlay", "settings")}) == 3
    told = ui.got("ready")[-1]
    assert {k: told[k] for k in ("bar", "overlay", "settings")} == {k: ui.ids[k] for k in ("bar", "overlay", "settings")}
    assert ui.shape() == [] and ui.shape("overlay") == []
    with pytest.raises(Exception, match="knows no request"):
        await ui.ui.call("launch")


async def test_the_bar_is_there_at_once(ui):
    took = []
    for _ in range(5):
        w = await asyncio.create_subprocess_exec(*ui.desk.command([sys.executable, "-c", WATCH, 1880, 100]), stdout=asyncio.subprocess.PIPE)
        await w.stdout.readline()
        t = time.monotonic()
        ui.cast("show", focus=False)
        took.append(float(await w.stdout.readline()) - t)
        await asyncio.sleep(0.3)
        ui.cast("hide")
        await asyncio.sleep(0.5)
    print("visible after", [f"{v * 1000:.0f} ms" for v in took])
    assert sorted(took)[2] < 0.15


async def test_it_is_no_ordinary_window(ui):
    await shown(ui)
    w = next(w for w in ui.windows() if w["id"] == ui.ids["bar"])
    assert w["skip"] and w["kind"] == "utility" and not w["active"]
    assert ui.ids["overlay"] not in [w["id"] for w in ui.windows()]


async def test_it_stays_above_a_program_that_fills_the_screen(ui):
    ui.person(["key", "F11"])
    await asyncio.sleep(1.0)
    left, top, right, bottom = await shown(ui)
    assert max(ui.picture((left + 60, top + 2, right - 60, top + 6)).getextrema()[0]) < 60          # ink, not the program's white
    ui.person(["key", "F11"])
    await asyncio.sleep(0.6)
    assert not any(w["fullscreen"] for w in ui.windows())                        # the tests that follow need GNOME's panel


async def test_the_mouse_goes_through_everywhere_else(ui):
    left, top, right, bottom = await shown(ui)
    assert (round(right - left), bottom - top) == (300, 44) and abs((left + right) / 2 - 960) <= 0.5
    ui.cast("confirm", id="c", title="Ready to send. Send it?", detail="“Send” in Mail", kind="send", seconds=None, offer_all=False)
    await asyncio.sleep(0.6)
    card = ui.shape()[-1]
    before = len(caught(ui.desk))
    outside = [(left - 60, 64), (960, 89.5), (card[0] + 2, card[1] + 2), (card[2] + 6, card[1] + 40), (960, card[3] + 6)]
    for x, y in outside:
        await ui.click(x, y, 0.1)
    await ui.click(card[0] + 60, card[1] + 24, 0.1)                              # the card itself keeps its clicks
    got = caught(ui.desk)[before:]
    assert [line.split()[0] for line in got] == ["click"] * len(outside), got


async def test_the_clicks_of_the_ai_go_through_the_bar(ui):
    """The driver does this by itself here. On a Mac it has to ask us, and waits for the answer."""
    before = await shown(ui)
    x, count = before[0] + 60, len(caught(ui.desk))
    for n, on in ((1, True), (2, False)):
        ui.cast("aside", n=n, on=on)
        await ui.wait("aside_done", since=0)
        while ui.got("aside_done")[-1] != {"n": n}:
            await asyncio.sleep(0.01)
        assert (ui.shape() == []) is on
        if on:
            ui.cast("state", state="paused", text="Paused for you", sub="")         # it changes its shape in the middle of the click
            await asyncio.sleep(0.5)
            await ui.click(x, 64, 0.1)
            assert caught(ui.desk)[count:] == [f"click {round(x)} 64"] and ui.active() == EDITOR
    assert ui.shape() and ui.shape() != [before]                                    # and it has the new one now
    await ui.click(ui.shape()[0][0] + 60, 64)
    assert len(caught(ui.desk)) == count + 1 and ui.active() == "Khubin"


async def test_the_bar_gives_the_keyboard_back_when_the_ai_asks(ui):
    """The driver does this by itself here too. On a Mac nobody but us can, and it writes as soon as we have answered."""
    await shown(ui, focus=True)
    ui.person(["type", "half a"])
    assert ui.active() == "Khubin" and ui.got("keyboard")[-1] == {"on": True}
    before = len(caught(ui.desk))
    ui.cast("aside", n=1, on=True)
    ui.cast("aside", n=2, on=False)
    while ui.got("aside_done")[-1:] != [{"n": 2}]:      # on a busy computer the first one is answered as well
        await asyncio.sleep(0.01)
    ui.person(["type", "x"])
    assert ui.active() == EDITOR and ui.got("keyboard")[-1] == {"on": False} and ui.got("aside_done")[-1] == {"n": 2}
    await asyncio.sleep(0.2)
    assert caught(ui.desk)[before:] == ["key x"] and ui.shape()                     # and the bar takes the mouse again


async def test_buttons_never_take_the_keyboard(ui):
    await shown(ui)
    assert ui.active() == EDITOR
    ui.cast("state", state="acting", text="Click Send", sub="3")
    await asyncio.sleep(0.5)
    await ui.click(ui.shape()[0][2] - 22, 64)
    assert ui.got("stop") and ui.active() == EDITOR
    ui.cast("state", state="paused", text="Paused for you", sub="")
    await asyncio.sleep(0.6)
    await ui.away()
    await ui.click(ui.shape()[0][2] - 58, 64)
    assert ui.got("resume") and ui.active() == EDITOR
    for yes, x in ((True, 100), (False, -100)):
        ui.cast("state", state="confirm", text="x")
        ui.cast("confirm", id=f"c{yes}", title="Send it?", detail="“Send” in Mail", kind="send", seconds=None, offer_all=False)
        await asyncio.sleep(0.7)
        card = ui.shape()[-1]
        ui.person(["key", "Return"])                                            # typed into the program, so it is no answer
        await asyncio.sleep(0.1)
        assert not [a for a in ui.got("answer") if a["id"] == f"c{yes}"]
        await ui.click((card[0] + card[2]) / 2 + x, card[3] - 36)
        assert ui.got("answer")[-1] == {"id": f"c{yes}", "yes": yes, "all": False} and ui.active() == EDITOR
        ui.cast("close_card", id=f"c{yes}")


async def test_a_click_right_after_a_card_appears_does_not_answer(ui):
    await shown(ui)
    ui.cast("confirm", id="c0", title="Send it?", detail="“Send” in Mail", kind="send", seconds=None, offer_all=False)
    await asyncio.sleep(0.7)
    card = ui.shape()[-1]
    x, y = (card[0] + card[2]) / 2 + 100, card[3] - 36
    ui.person(["move", x * ui.k, y * ui.k])
    ui.cast("confirm", id="c1", title="Delete it?", detail="“Send” in Mail", kind="delete", seconds=None, offer_all=False)
    await ui.click(x, y, 0.1)
    assert not ui.got("answer")
    await asyncio.sleep(0.5)
    await ui.click(x, y)
    assert [a["id"] for a in ui.got("answer")] == ["c1"]


async def test_a_click_on_the_bar_writes_even_while_a_step_waits(ui):
    await shown(ui)
    ui.cast("state", state="confirm", text="x")
    ui.cast("confirm", id="c", title="Send it?", detail="“Send” in Mail", kind="send", seconds=None, offer_all=False)
    await asyncio.sleep(0.6)
    left, *_ = ui.shape()[0]
    await ui.click(left + 60, 64)
    assert ui.active() == "Khubin"
    ui.person(["type", "wait"], ["key", "Return"])
    assert await ui.wait("submit", since=0) == {"text": "wait"} and not ui.got("answer")


async def test_the_shortcut_opens_the_bar_ready_to_type(ui):
    await shown(ui, focus=True)
    assert ui.active() == "Khubin"
    ui.person(["type", "open my mail"], ["key", "Return"])
    assert await ui.wait("submit", since=0) == {"text": "open my mail"}
    await asyncio.sleep(0.3)
    assert ui.active() == EDITOR                                                # the keyboard is back where it was
    before = len(caught(ui.desk))
    ui.person(["type", "x"])
    await asyncio.sleep(0.2)
    assert caught(ui.desk)[before:] == ["key x"]


async def test_who_speaks_to_the_open_bar_can_write_all_the_same(ui):
    """What is heard, and then the steps, take the place of the empty field. No letter that is typed meanwhile may get lost, or land in the program."""
    await shown(ui, focus=True)
    before = len(caught(ui.desk))
    ui.cast("mic", on=True, available=True, **{"from": ""})
    ui.cast("state", state="listening", text="Listening", sub="")
    ui.cast("transcript", text="open my mail", final=False)
    await asyncio.sleep(0.5)
    ui.person(["type", "no, the calendar"], ["key", "Return"])
    assert await ui.wait("submit", since=0) == {"text": "no, the calendar"}
    ui.cast("state", state="listening", text="Listening", sub="")
    await asyncio.sleep(0.3)
    await shown(ui, focus=True)
    ui.cast("transcript", text="open my mail", final=True)
    ui.cast("state", state="thinking", text="Looking at the screen", sub="")
    await asyncio.sleep(1.6)
    assert ui.active() == "Khubin"
    ui.person(["type", "and my calendar"], ["key", "Return"])
    await asyncio.sleep(0.5)
    assert [p["text"] for p in ui.got("submit")] == ["no, the calendar", "and my calendar"] and caught(ui.desk)[before:] == []


async def test_thai_by_paste_new_lines_and_the_last_request(ui):
    left, _, right, _ = await shown(ui)
    await ui.click(left + 120, 64)
    text = "ตอบเมลคุณสมชายว่า “โอเค” ที่นี่ น้ำใจ ปฏิทิน ฤๅ"
    ui.desk.probe("setclip", input=text)
    ui.person(["key", "ctrl+v"], ["wait", 0.2], ["key", "shift+Return"], ["type", "ok"], ["key", "Return"])
    assert (await ui.wait("submit", since=0))["text"] == text + "\nok"
    ui.cast("state", state="idle")
    await asyncio.sleep(0.3)
    await shown(ui, focus=True)
    ui.person(["key", "Up"], ["wait", 0.1], ["key", "Return"])
    await asyncio.sleep(0.4)
    assert [p["text"] for p in ui.got("submit")] == [text + "\nok"] * 2


async def test_escape_gives_the_keyboard_back_and_keeps_the_draft(ui):
    await shown(ui, focus=True)
    ui.person(["type", "half a thought"], ["key", "Escape"])
    await asyncio.sleep(0.4)
    assert ui.active() == EDITOR and ui.got("drafting") == [{"on": True}, {"on": False}]
    await shown(ui, focus=True)
    ui.person(["key", "Return"])
    assert (await ui.wait("submit", since=0))["text"] == "half a thought"


async def test_who_has_just_started_it_finds_the_keyboard_in_it_unless_they_use_it_elsewhere(ui):
    """It takes a second or two to start. Whoever goes on writing a letter meanwhile must not find half of it in our bar."""
    await asyncio.sleep(1.2)                                                     # what the test before this one has pressed is older then
    ui.cast("show", focus=True, age=1)
    await asyncio.sleep(1)
    assert ui.active() == "Khubin"
    ui.cast("hide")
    await asyncio.sleep(1.2)
    for before, after in ((["key", "a"], ["wait", 0]), (["click", 1960, 1500], ["wait", 0]), (["wait", 0], ["click", 1960, 700])):
        assert ui.active() == EDITOR
        ui.person(before)
        ui.cast("show", focus=True, age=1)
        for _ in range(100):
            if any(w["id"] == ui.ids["bar"] for w in ui.windows()):
                break
            await asyncio.sleep(0.01)
        ui.person(after)                                                         # when GNOME does not know yet that this is not meant for us
        await asyncio.sleep(1.6)
        assert ui.shape() and ui.active() == EDITOR, (before, after)
        shape = ui.shape()[0]
        await ui.click((shape[0] + shape[2]) / 2 - 40, (shape[1] + shape[3]) / 2)       # but it takes it as soon as it is asked to
        assert ui.active() == "Khubin", (before, after)
        ui.cast("hide")
        await asyncio.sleep(1.2)


async def test_a_bar_that_did_not_get_the_keyboard_never_gets_it_later(ui):
    """GNOME gives it to any window that would take it when the one in front closes."""
    other = ui.desk.spawn([sys.executable, "-c", ABOVE], log="above")
    until = time.monotonic() + 8
    while ui.active() != "Above" and time.monotonic() < until:
        await asyncio.sleep(0.1)
    ui.person(["key", "a"])
    ui.cast("show", focus=True, age=1)
    await asyncio.sleep(1.8)
    before = ui.active()
    other.kill()
    await asyncio.sleep(0.6)
    assert (before, ui.active()) == ("Above", EDITOR)


async def test_a_program_that_is_clicked_below_the_bar_gets_the_keyboard(ui):
    """GNOME took a mouse that rested where our window had come to be over us, until it left: a program that was clicked there
    did what it was told, but what they wrote next stood in the bar."""
    for n in range(4):
        ui.person(["move", 1930 + 8 * n, 700])
        await shown(ui, focus=True)
        assert ui.active() == "Khubin"
        before = len(caught(ui.desk))
        ui.person(["move", 1934 + 8 * n, 704], ["wait", 0.05], ["click", 1934 + 8 * n, 704], ["wait", 0.3], ["key", "a"], ["wait", 0.2])
        assert ui.active() == EDITOR and caught(ui.desk)[before:] == [f"click {967 + 4 * n} 352", "key a"], n
        ui.cast("hide")
        await asyncio.sleep(0.4)


async def test_with_no_window_to_go_back_to_the_keyboard_is_free(ui):
    work = next(w["id"] for w in ui.windows() if w["app"] == EDITOR)
    await shown(ui, focus=True)
    ui.person(["key", "Escape"])
    await asyncio.sleep(0.4)
    ui.desk.probe("window", "minimize", work)
    await asyncio.sleep(0.8)
    await shown(ui, focus=True)
    ui.person(["type", "hello"], ["key", "Return"])
    assert await ui.wait("submit", since=0) == {"text": "hello"}
    await asyncio.sleep(0.5)
    assert ui.active() != "Khubin" and next(w for w in ui.windows() if w["id"] == work)["minimized"]


async def test_a_question_takes_the_keyboard_only_when_clicked(ui):
    await shown(ui)
    ui.cast("state", state="ask", text="Which one?")
    ui.cast("ask", id="a", text="Which one?")
    await asyncio.sleep(0.6)
    assert ui.active() == EDITOR
    card = ui.shape()[-1]
    await ui.click(card[0] + 100, card[3] - 36)
    assert ui.active() == "Khubin"
    ui.person(["type", "sales"], ["key", "Return"])
    assert await ui.wait("reply", since=0) == {"id": "a", "text": "sales"}
    await asyncio.sleep(0.3)
    assert ui.active() == EDITOR


async def test_the_way_to_the_small_x_and_out_again(ui):
    left, top, right, bottom = await shown(ui)
    await ui.click(right - 160, 30, 0.2)                                         # on the panel, above the bar
    ui.person(["key", "Escape"], ["move", (right - 100) * 2, 128], ["wait", 0.4])
    assert ui.shape()[0][2] > right + 20
    await ui.away(0.9)
    assert ui.shape()[0][2] == right
    ui.person(["move", (right - 100) * 2, 128], ["wait", 0.4], ["move", (right + 10) * 2, 128], ["wait", 0.1])
    await ui.click(right + 22, 64, 0.6)
    assert ui.got("close") and ui.shape() == []


async def test_closed_while_working_it_leaves_a_badge(ui):
    await shown(ui)
    ui.cast("state", state="acting", text="Scroll", sub="2")
    await asyncio.sleep(0.3)
    ui.cast("hide")
    await asyncio.sleep(0.6)
    (left, top, right, bottom), = ui.shape()
    assert 52 <= right - left <= 54 and bottom - top == 54
    await ui.click(960, 72, 0.5)
    assert ui.got("open") and ui.shape()[0][2] - ui.shape()[0][0] > 100
    ui.cast("hide")
    ui.cast("state", state="idle")
    await asyncio.sleep(0.6)
    assert ui.shape() == [] and ui.ids["bar"] not in [w["id"] for w in ui.windows()]


async def test_it_can_be_dragged_and_remembers_the_place(ui):
    left, top, right, _ = await shown(ui)
    path = [["wait", 0.02], *[step for i in range(1, 25) for step in (["move", (1000 + 34 * i) * 2, 132], ["wait", 0.016])]]
    drag(ui, 1000, 64, path)
    await asyncio.sleep(0.6)
    now = ui.shape()[0]
    assert ui.got("set") == [{"key": "position", "value": "right"}] and now[0] > left + 300 and now[2] <= 1920 - 12 + 0.5
    ui.cast("settings", values={**VALUES, "language": "en", "position": "left"}, options=OPTIONS, open=False)
    await ui.away(1.0)
    now = ui.shape()[0]
    assert now[0] == pytest.approx(66 + 12, abs=2)                               # clear of the dock


def drag(ui, x, y, path) -> None:
    """Press the button, go along the path, let go."""
    code = """
import ctypes as C, json, sys, time
x, t = C.CDLL("libX11.so.6"), C.CDLL("libXtst.so.6")
x.XOpenDisplay.restype = C.c_void_p
d = C.c_void_p(x.XOpenDisplay(None))
def move(a, b): t.XTestFakeMotionEvent(d, -1, round(a), round(b), 0); x.XSync(d, 0)
start, path = json.loads(sys.argv[1])
move(*start); time.sleep(.05); t.XTestFakeButtonEvent(d, 1, 1, 0); x.XSync(d, 0)
for what, *a in path: move(*a) if what == "move" else time.sleep(a[0])
t.XTestFakeButtonEvent(d, 1, 0, 0); x.XSync(d, 0)
"""
    subprocess.run([sys.executable, "-c", code, json.dumps([[x * ui.k, y * ui.k], path])], env=ui.desk.env, check=True, timeout=20)


async def test_drawings_let_the_mouse_through_except_at_the_x(ui):
    ui.cast("mark", ops=[{"op": "circle", "x": 700, "y": 600, "r": 50, "label": "Here"}, {"op": "arrow", "x": 1500, "y": 300, "x2": 1700, "y2": 8, "label": ""}])
    await asyncio.sleep(1.0)
    spots = ui.shape("overlay")
    assert len(spots) == 2 and all(r - l_ <= 27 and b - t <= 27 for l_, t, r, b in spots)
    tip = ui.picture((1694, 4, 1704, 14)).resize((1, 1)).getpixel((0, 0))
    assert tip[0] > 150 and tip[2] < 100, tip                                    # above the panel
    before = len(caught(ui.desk))
    await ui.click(700, 600, 0.2)
    assert len(caught(ui.desk)) == before + 1
    l_, t, r, b = min(spots, key=lambda s: abs(s[0] - 700))
    await ui.click((l_ + r) / 2, (t + b) / 2, 0.5)
    assert len(caught(ui.desk)) == before + 1 and len(ui.shape("overlay")) == 1
    ui.cast("state", state="thinking", text="Looking")                           # the AI's clicks must never find an x
    await asyncio.sleep(0.4)
    assert ui.shape("overlay") == []
    ui.cast("state", state="idle")
    ui.cast("unmark")
    await ui.away()
    assert ui.picture((600, 500, 800, 700)).getcolors(4) is not None             # nothing is left behind


def orange(picture) -> int:
    """How many pixels have the colour of the drawings."""
    return sum(n for n, (r, g, b) in picture.getcolors(1 << 24) if r > 200 and 60 < g < 190 and b < 110)


async def test_the_panel_and_the_dock_take_clicks_while_something_is_drawn(ui):
    """GNOME takes the mouse to be over our window until some window comes or goes: it had looked when ours came, before it could know
    that ours lets the mouse through. Every click on the clock or on a program in the dock came to nothing then, theirs and the AI's."""
    for n in range(3):
        ui.cast("mark", ops=[{"op": "circle", "x": 700, "y": 700, "r": 50, "label": "Here"}])
        await asyncio.sleep(1.3)
        closed = opened = ui.picture((960, 200, 962, 202)).getpixel((0, 0))
        await ui.click(960, 14)                                                  # the clock: the calendar opens below it, the first time slowly
        for _ in range(12):
            opened = ui.picture((960, 200, 962, 202)).getpixel((0, 0))
            if opens := sum(abs(a - b) for a, b in zip(closed, opened)) > 90:
                break
            await asyncio.sleep(0.2)
        ui.person(["key", "Escape"])
        ui.cast("unmark")
        await ui.away()
        assert opens, (n, closed, opened)


async def test_a_ring_around_a_line_of_a_menu_is_seen(ui):
    """GNOME draws a menu above what was there before it, and our window often was. In a lesson the ring lay hidden behind the menu."""
    ui.cast("mark", ops=[{"op": "circle", "x": 1500, "y": 800, "r": 50, "label": "Open the menu"}])
    await asyncio.sleep(0.8)
    ui.person(["move", 1392, 800], ["wait", 0.05], ["click", 1400, 800, 3])
    await asyncio.sleep(0.6)
    assert orange(ui.picture((700, 400, 900, 640))) < 400                        # a few edges of letters
    ui.cast("mark", ops=[{"op": "box", "x": 704, "y": 440, "w": 70, "h": 28, "label": ""}])
    await asyncio.sleep(0.9)
    seen = orange(ui.picture((700, 400, 900, 640)))
    ui.person(["key", "Escape"])
    ui.cast("unmark")
    await ui.away()
    assert seen > 1500, seen


# Counts how often a window leaves the screen, until a line is written to it.
LEAVES = """
import ctypes as C, select, sys
x = C.CDLL("libX11.so.6")
x.XOpenDisplay.restype = C.c_void_p
x.XSelectInput.argtypes, x.XNextEvent.argtypes = [C.c_void_p, C.c_ulong, C.c_long], [C.c_void_p, C.c_void_p]
x.XPending.argtypes = x.XSync.argtypes = [C.c_void_p]
d, event, n = x.XOpenDisplay(None), C.create_string_buffer(256), 0
x.XSelectInput(d, int(sys.argv[1]), 1 << 17)
x.XSync(d, 0)
print("counting", flush=True)
while not select.select([sys.stdin], [], [], 0.01)[0]:
    while x.XPending(d):
        x.XNextEvent(d, event)
        n += C.cast(event, C.POINTER(C.c_int))[0] == 18
print(n)
"""


async def test_one_drawing_after_the_other_without_any_flicker(ui):
    """The window comes anew only when a menu has come in between."""
    ui.cast("mark", ops=[{"op": "circle", "x": 500, "y": 700, "r": 50, "label": "First"}])
    await asyncio.sleep(1.0)
    p = await asyncio.create_subprocess_exec(*ui.desk.command([sys.executable, "-c", LEAVES, ui.ids["overlay"]]), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    await p.stdout.readline()
    for x in (700, 900, 1100):
        ui.cast("mark", ops=[{"op": "circle", "x": x, "y": 700, "r": 50, "label": "Next"}])
        await asyncio.sleep(0.2)
    out, _ = await p.communicate(b"\n")
    ui.cast("unmark")
    await ui.away()
    assert int(out) == 0


async def test_the_bar_makes_room_for_what_is_pointed_at_and_comes_back(ui):
    """The sentence of a lesson opens below the bar, and lay on the very button that it was about."""
    before = await shown(ui)
    ui.cast("state", state="paused", text="Click here to merge the cells", sub="Your turn")
    ui.cast("mark", ops=[{"op": "circle", "x": 960, "y": 130, "r": 20, "label": ""}])
    await asyncio.sleep(0.7)
    now = ui.shape()
    assert all(right < 930 or left > 990 for left, _, right, _ in now), now
    ui.cast("mark", ops=[{"op": "circle", "x": 1500 if now[0][0] > 990 else 420, "y": 130, "r": 20, "label": ""}])       # and there too
    await asyncio.sleep(0.7)
    assert not any(left < x < right and top < 130 < bottom for left, top, right, bottom in ui.shape()
                   for x in (960, 1500 if now[0][0] > 990 else 420)), ui.shape()
    ui.cast("unmark")
    await asyncio.sleep(1.0)
    ui.cast("mark", ops=[{"op": "circle", "x": 960, "y": 130, "r": 20, "label": ""}])      # the next step of the lesson: it has waited
    await asyncio.sleep(0.5)
    assert all(right < 930 or left > 990 for left, _, right, _ in ui.shape())
    ui.cast("unmark")
    ui.cast("state", state="idle")
    await asyncio.sleep(4.2)
    assert ui.shape()[0] == pytest.approx(before, abs=2) and not ui.got("set")   # it has not taken this for the person's choice


async def test_what_is_drawn_far_away_leaves_the_bar_where_it_is(ui):
    before = await shown(ui)
    ui.cast("mark", ops=[{"op": "circle", "x": 960, "y": 700, "r": 40, "label": "Here"}, {"op": "text", "x": 960, "y": 120, "label": "Only a note"}])
    await asyncio.sleep(0.6)
    assert ui.shape()[0] == pytest.approx(before, abs=2)
    ui.cast("unmark")
    await ui.away()


async def test_the_settings_window(ui):
    await shown(ui)
    for _ in range(2):
        ui.cast("settings", values={**VALUES, "language": "en"}, options=OPTIONS, open=True)
        await asyncio.sleep(1.2)
        w = ui.panel()
        assert w and w["active"] and w["title"] == words("en")["settings"] and not w["skip"] and (w["w"], w["h"] > 600) == (900, True)
        ui.person(["key", "Escape"])
        await asyncio.sleep(0.5)
        assert ui.panel() is None and ui.active() == EDITOR
    ui.cast("settings", values={**VALUES, "language": "en"}, options=OPTIONS, open=True)
    await asyncio.sleep(1.2)
    w = ui.panel()
    await ui.click(w["x"] + w["w"] - 90, w["y"] + 218)                           # the shortcut: GNOME's own must neither act nor be taken away
    ui.person(["key", "super+space"], ["wait", 0.2], ["key", "super+s"])
    await asyncio.sleep(0.4)
    assert not ui.got("set") and ui.panel()["active"]
    ui.person(["key", "super+k"])
    assert await ui.wait("set", since=0) == {"key": "hotkey", "value": "super+k"}
    ui.desk.probe("window", "close", ui.ids["settings"])
    await asyncio.sleep(0.5)
    assert ui.panel() is None and ui.shape() != []                               # only that window is gone


async def test_closing_the_settings_loses_nothing_that_was_typed(ui):
    ui.cast("settings", values={**VALUES, "language": "en"}, options=OPTIONS, open=True)
    await asyncio.sleep(1.2)
    w = ui.panel()
    await ui.click(w["x"] + 120, w["y"] + 76 + 2 * 42)                           # how it works
    await ui.click(w["x"] + 560, w["y"] + 480)                                   # the big field
    ui.person(["type", "always use chrome"])
    ui.desk.probe("window", "close", ui.ids["settings"])
    assert await ui.wait("set", since=0) == {"key": "instructions", "value": "always use chrome"}


async def test_a_page_that_dies_comes_back_as_it_was(ui):
    await shown(ui)
    ui.cast("state", state="acting", text="Click Send", sub="7")
    await asyncio.sleep(0.4)
    before = ui.picture((760, 42, 1160, 88))
    pages = [pid for pid, name in ui.desk.processes() if name.startswith("WebKitWebProces")]
    assert pages
    ui.desk.end(pages)
    await asyncio.sleep(2.0)
    after = ui.picture((760, 42, 1160, 88))
    box = lambda im: im.convert("L").point(lambda v: 255 if v < 40 else 0).getbbox()  # noqa: E731
    assert box(before) == box(after) and ui.shape() and any("ended" in line for line in ui.log)


async def test_it_leaves_when_the_core_is_gone(ui):
    ui.ui.proc.stdin.close()
    await asyncio.wait_for(ui.ui.proc.wait(), 2)
    assert ui.ui.proc.returncode == 0


async def test_nonsense_from_the_core_does_no_harm(ui):
    await shown(ui)
    for event, p in (("mark", {}), ("state", {}), ("pointer", {"x": "a"}), ("settings", {}), ("warp", {}), ("history", {"items": [5]}), ("mark", {"ops": [{"op": "x"}]})):
        ui.cast(event, **p)
    ui.cast("say", text="still here")
    await asyncio.sleep(0.6)
    assert len(ui.shape()) == 2 and len([line for line in ui.log if re.search("unexpected|does not know|made no sense", line)]) >= 6
    ui.log.clear()
