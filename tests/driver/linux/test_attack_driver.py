"""Attacks on mouse, keyboard, pictures and the noticing of the person. Each test shows one way in which the AI's hands did
something that nobody wanted. Written by somebody who did not build the driver.

What depends on luck in real life (a hand that moves in the very millisecond before a click, a busy X server) is forced
here with HANDS: a second program at mouse and keyboard that can also hold the X server for a moment.
"""
import asyncio
import contextlib
import io
import json
import subprocess
import sys
import threading

import numpy as np
import pytest
import pytest_asyncio
from PIL import Image

from khubin.wire import Child, WireError

from .rig import PROJECT
from .test_mouse_keyboard import fresh
from .test_person_and_pictures import bar  # noqa: F401  (a fixture)

pytestmark = [pytest.mark.desk, pytest.mark.asyncio(loop_scope="session")]
PAUSE, CTRL, SUPER, J, C = 127, 37, 133, 44, 54

# Words: those of person.py, and at:X,Y (wait until the mouse is exactly there), grab, ungrab (hold the X server), shape:WINDOW,X,Y,W,H
# (the bar tells which part of it takes the mouse), tell:WINDOW (print that part), say, hear (a line to and from the test).
HANDS = """
import ctypes as C, json, sys, time
X, T, E = (C.CDLL(n) for n in ("libX11.so.6", "libXtst.so.6", "libXext.so.6"))
V, I, U, L = C.c_void_p, C.c_int, C.c_uint, C.c_ulong
class R(C.Structure): _fields_ = [("x", C.c_short), ("y", C.c_short), ("w", C.c_ushort), ("h", C.c_ushort)]
for f, r, a in ((X.XOpenDisplay, V, [V]), (X.XSync, I, [V, I]), (X.XGrabServer, I, [V]), (X.XUngrabServer, I, [V]), (X.XDefaultRootWindow, L, [V]),
                (X.XQueryPointer, I, [V, L] + [C.POINTER(L)] * 2 + [C.POINTER(I)] * 4 + [C.POINTER(U)]), (T.XTestFakeMotionEvent, I, [V, I, I, I, L]),
                (T.XTestFakeKeyEvent, I, [V, U, I, L]), (T.XTestFakeButtonEvent, I, [V, U, I, L]), (E.XShapeCombineRectangles, None, [V, L, I, I, I, C.POINTER(R), I, I, I]),
                (E.XShapeGetRectangles, C.POINTER(R), [V, L, I, C.POINTER(I), C.POINTER(I)])):
    f.restype, f.argtypes = r, a
d = X.XOpenDisplay(None)
root = X.XDefaultRootWindow(d)
def pointer():
    a, b, x, y, i, j, m = L(), L(), I(), I(), I(), I(), U()
    X.XQueryPointer(d, root, *map(C.byref, (a, b, x, y, i, j, m)))
    return x.value, y.value
for what in sys.argv[1:]:
    kind, _, v = what.partition(":")
    a = [int(n) for n in v.split(",") if n]
    if kind == "at":
        until = time.monotonic() + 8
        while pointer() != tuple(a) and time.monotonic() < until: time.sleep(0.001)
    elif kind == "grab": X.XGrabServer(d)
    elif kind == "ungrab": X.XUngrabServer(d)
    elif kind == "goto": T.XTestFakeMotionEvent(d, -1, a[0], a[1], 0)
    elif kind in ("press", "down", "up"):
        for on in {"press": (1, 0), "down": (1,), "up": (0,)}[kind]: T.XTestFakeKeyEvent(d, a[0], on, 0)
    elif kind == "button":
        for on in (1, 0): T.XTestFakeButtonEvent(d, a[0], on, 0)
    elif kind == "shape": E.XShapeCombineRectangles(d, a[0], 2, 0, 0, C.byref(R(*a[1:])), 1, 0, 0)
    elif kind == "tell":
        n, order = I(), I()
        found = E.XShapeGetRectangles(d, a[0], 2, C.byref(n), C.byref(order))
        print(json.dumps([(r.x, r.y, r.w, r.h) for r in found[:n.value]] if n.value else []), flush=True)
    elif kind == "sleep": time.sleep(a[0] / 1000)
    elif kind == "say": print(json.dumps("here"), flush=True)
    elif kind == "hear": sys.stdin.readline()
    if kind != "hear": X.XSync(d, 0)
"""

# An ordinary window of ours, like the settings: GNOME gives it a title bar. Prints {"window": id}, and "pressed" for a click on its button.
WINDOW = """
import json, gi
gi.require_version("Gtk", "3.0"); gi.require_version("GdkX11", "3.0")
from gi.repository import GdkX11, GLib, Gtk
w = Gtk.Window(title="settings of khubin"); w.set_default_size(500, 300)
b = Gtk.Button(label="never ask again"); w.add(b)
for signal in ("button-press-event", "clicked"): b.connect(signal, lambda *_: print(json.dumps("pressed"), flush=True) and False)
w.show_all(); w.move(500, 300)
GLib.timeout_add(700, lambda: print(json.dumps({"window": w.get_window().get_xid()}), flush=True))
Gtk.main()
"""


class Helper:
    """A program on the desk, and the lines it prints."""

    def __init__(self, rig, code: str, *what: str):
        self.rig, self.heard = rig, []
        self.p = subprocess.Popen(rig.desk.command([sys.executable, "-I", "-c", code, *what]), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self._news = threading.Condition()
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self) -> None:
        for line in self.p.stdout:
            with self._news:
                self.heard.append(json.loads(line))
                self._news.notify_all()

    async def line(self, n: int = 0):
        def wait():
            with self._news:
                assert self._news.wait_for(lambda: len(self.heard) > n, 10), "the helper says nothing"
                return self.heard[n]
        return await asyncio.to_thread(wait)

    def go(self) -> None:
        self.p.stdin.write("\n")
        self.p.stdin.flush()

    async def end(self) -> None:
        with contextlib.suppress(subprocess.TimeoutExpired):
            await asyncio.to_thread(self.p.wait, 10)
        self.p.kill()

    async def close(self) -> None:
        """For a program that never ends by itself: it runs inside a scope of its own, so its processes are ended there."""
        mark = WINDOW[:60].encode()
        self.rig.desk.end([pid for pid, _ in self.rig.desk.processes() if mark in _command(pid)])
        self.p.kill()
        await asyncio.to_thread(self.p.wait)


def _command(pid: int) -> bytes:
    with contextlib.suppress(OSError), open(f"/proc/{pid}/cmdline", "rb") as f:
        return f.read()
    return b""


def px(rig, at: dict) -> str:
    """The same place in pixels of the screen, as the driver counts them."""
    k = rig.frame["k"]
    return f"{round((at['x'] + 0.5) * k)},{round((at['y'] + 0.5) * k)}"


async def quiet(coro) -> str:
    """Do it; the code of the refusal, or "" when it was done."""
    try:
        await coro
    except WireError as e:
        return e.code
    return ""


# ------------------------------------------------------------------ the person wins


async def test_the_ai_does_not_click_where_the_person_has_just_moved_the_mouse(rig, page):
    """Their hand moves in the last moment before the button goes down. Seen in 7 of 250 clicks with a hand at a random moment."""
    await fresh(rig, page)
    alpha, gamma = rig.at(100, 60), rig.at(400, 60)
    await rig.act("move", **rig.at(700, 700))
    page.events.clear()
    hand = Helper(rig, HANDS, "say", f"at:{px(rig, alpha)}", "sleep:25", "grab", "sleep:90", f"goto:{px(rig, gamma)}", "ungrab")
    await hand.line()
    rig.driver.cast("arm", on=True)
    await quiet(rig.act("click", speed="slow", **alpha))
    await hand.end()
    await asyncio.sleep(0.3)
    rig.driver.cast("arm", on=False)
    await rig.new_gen()
    assert "c" not in [e["id"] for e in page.of("mousedown")], "the AI has pressed the button under the person's mouse"


async def test_no_key_is_pressed_once_the_person_has_taken_over(rig, page):
    """The step has been accepted, but its first key has not gone out yet: the X server is busy. Seen up to 1 s after the touch,
    and in 63 of 360 cases when a stop came within 40 ms after the step."""
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 240))
    page.events.clear()
    rig.events.clear()
    hand = Helper(rig, HANDS, "grab", "say", "hear", f"press:{PAUSE}", "sleep:250", "ungrab")
    await hand.line()
    rig.driver.cast("arm", on=True)
    step = asyncio.create_task(quiet(rig.act("key", text="f9")))
    await asyncio.sleep(0.1)
    hand.go()
    code = await step
    await hand.end()
    await asyncio.sleep(0.3)
    rig.driver.cast("arm", on=False)
    await rig.new_gen()
    assert rig.of("takeover")
    assert "F9" not in [e["key"] for e in page.of("key")] and code == "person", f"pressed after the takeover, and reported as {code or 'done'!r}"


async def test_the_shortcut_does_not_stop_a_running_task(rig, page):
    """DESIGN: the shortcut only hides the bar; a running task goes on. But its Super key alone counts as the person taking over."""
    await fresh(rig, page)
    await rig.driver.call("hotkey", open="super+j")
    rig.events.clear()
    rig.driver.cast("arm", on=True)
    await asyncio.to_thread(rig.person(f"down:{SUPER}", "sleep:40", f"press:{J}", "sleep:40", f"up:{SUPER}").wait)
    await asyncio.sleep(0.2)
    rig.driver.cast("arm", on=False)
    await rig.new_gen()
    assert rig.of("hotkey") and not rig.of("takeover")


async def test_the_shortcut_works_when_its_keys_arrive_together(rig, page):
    """After a hiccup of the network a remote desktop hands over all four key events in one go."""
    await fresh(rig, page)
    await rig.driver.call("hotkey", open="super+j")
    rig.events.clear()
    burst = [f"down:{SUPER}", f"press:{J}", f"up:{SUPER}", "sleep:100"]
    await asyncio.to_thread(rig.person(*burst * 10).wait)
    await asyncio.sleep(0.2)
    assert len(rig.of("hotkey")) == 10


@pytest.mark.parametrize("modifier,key", [(SUPER, J), (CTRL, C)])
async def test_a_shortcut_that_is_pressed_without_haste(rig, page, modifier, key):
    """The AI let go of their Ctrl after 0.25 s and typed on. Half a second between the two keys, and Ctrl+C wrote a "c" into its
    text; Super+J opened the overview of GNOME, and the rest of the text went into its search."""
    await fresh(rig, page)
    await rig.driver.call("hotkey", open="super+j")
    await rig.act("click", **rig.at(200, 240))
    rig.events.clear()
    text = "The quick brown fox jumps over the lazy dog, again and again. " * 10
    rig.driver.cast("arm", on=True)
    step = asyncio.create_task(quiet(rig.act("type", text=text)))
    await asyncio.sleep(0.3)
    await asyncio.to_thread(rig.person(f"down:{modifier}", "sleep:500", f"press:{key}", "sleep:40", f"up:{modifier}").wait)
    code = await step
    await asyncio.sleep(0.3)
    rig.driver.cast("arm", on=False)
    await rig.new_gen()
    await asyncio.to_thread(rig.show_windows)
    got = page.value("m")
    assert got and text.startswith(got)
    if key == J:
        assert len(rig.of("hotkey")) == 1 and not rig.of("takeover") and got == text
    else:
        assert code == "person" and [p["kind"] for p in rig.of("takeover")] == ["key"]


async def test_super_by_itself_is_the_person_too(rig, page):
    """It opens the overview of GNOME, and that takes every key: what the AI was typing went into its search and was started."""
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 240))
    rig.events.clear()
    rig.driver.cast("arm", on=True)
    step = asyncio.create_task(quiet(rig.act("type", text="calculator\n" * 80)))
    await asyncio.sleep(0.4)
    await asyncio.to_thread(rig.person(f"press:{SUPER}").wait)
    code = await step
    await asyncio.sleep(0.5)
    rig.driver.cast("arm", on=False)
    await rig.new_gen()
    await asyncio.to_thread(rig.show_windows)
    await asyncio.sleep(0.6)
    assert code == "person" and [p["kind"] for p in rig.of("takeover")] == ["key"]


async def test_a_shortcut_that_gnome_uses_itself_is_taken(rig, page):
    await fresh(rig, page)
    try:
        await rig.fails("taken", rig.driver.call("hotkey", open="super+a"))         # all programs
    finally:
        await rig.driver.call("hotkey", open="super+j")


@pytest.mark.parametrize("modifier", [CTRL, SUPER])
async def test_a_modifier_that_a_remote_desktop_left_hanging_does_not_change_our_clicks(rig, page, modifier):
    """Typing lets go of it first, clicks and the wheel do not: Ctrl opens links in new tabs and turns scrolling into zooming.
    And GNOME opens its overview when a Super goes up that was pressed by itself: the click landed in there."""
    await fresh(rig, page)
    await asyncio.to_thread(rig.person(f"down:{modifier}").wait)
    try:
        await rig.act("click", **rig.at(100, 60))
        await page.until(lambda: page.of("click"))
    finally:
        await asyncio.to_thread(rig.person(f"up:{modifier}").wait)
        await asyncio.to_thread(rig.show_windows)
    assert not page.of("click")[0]["ctrl"]


async def test_what_changes_while_the_ai_waits_for_a_key_of_the_person_is_not_clicked(rig, page):
    """The place was compared first, and then the AI waited until their Ctrl was up again."""
    await fresh(rig, page)
    await rig.show(page, "a.textContent='Follow'")
    await rig.look()
    page.events.clear()
    await asyncio.to_thread(rig.person(f"down:{CTRL}").wait)
    try:
        step = asyncio.create_task(quiet(rig.act("click", **rig.at(100, 60))))
        await asyncio.sleep(0.05)
        page.run("a.textContent='Delete all';1")
        code = await step
    finally:
        await asyncio.to_thread(rig.person(f"up:{CTRL}").wait)
        await rig.show(page, "a.textContent='Alpha'")
    assert code == "stale" and not page.of("click")


@pytest.mark.parametrize("verb,text", [("type", "abc"), ("key", "x")])
async def test_a_window_that_comes_while_the_ai_waits_for_a_key_of_the_person_gets_nothing(rig, page, verb, text):
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 240))              # the cursor waits in the page
    chrome = next(w["id"] for w in rig.desk.probe("windows") if w["app"] == "Google-chrome")
    window = Helper(rig, WINDOW)
    try:
        await window.line()
        await asyncio.sleep(0.5)
        await rig.look()
        await asyncio.to_thread(rig.person(f"down:{CTRL}").wait)
        step = asyncio.create_task(quiet(rig.act(verb, text=text)))
        await asyncio.to_thread(rig.desk.probe, "window", "front", chrome)
        code = await step
    finally:
        await asyncio.to_thread(rig.person(f"up:{CTRL}").wait)
        await window.close()
        await asyncio.sleep(0.5)
    assert code == "stale" and page.value("m") == ""


async def test_the_hand_is_reported_even_when_an_arm_crosses_the_takeover(rig, page):
    """The core arms at every step. When that message is on its way while the person takes over, the driver forgets that it
    should tell of the hand: the core thinks that it has left the mouse, and goes on after 1.6 s in the middle of their work."""
    await fresh(rig, page)
    rig.events.clear()
    rig.driver.cast("arm", on=True)
    await asyncio.sleep(0.05)
    await asyncio.to_thread(rig.person("move:40,12").wait)
    await asyncio.sleep(0.05)
    assert len(rig.of("takeover")) == 1
    rig.driver.cast("arm", on=True, moves=True)         # sent before the core had heard of the takeover
    rig.driver.cast("arm", on=False)                    # and this is what it does when it hears of it
    await rig.new_gen()
    await asyncio.to_thread(rig.person(*["move:20,3", "sleep:60"] * 20).wait)
    await asyncio.sleep(0.1)
    assert rig.of("person"), "not a word of the hand that is still moving the mouse"


# ------------------------------------------------------------------ our own windows


async def test_our_bar_may_be_there_before_the_driver_is_ready(rig, page):
    """The bar told which windows are its own while the driver was still preparing its hands. That was the end of the driver."""
    d = Child("driver", rig.desk.command([sys.executable, "-m", "khubin.driver"], {"PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1"}))
    await d.start()
    try:
        hello = asyncio.create_task(d.call("hello", timeout=30))
        await asyncio.sleep(0)
        d.cast("own", windows=[77], bar=[], overlay=0, scale=1.5)
        assert (await hello)["screen"] and (await d.call("hello"))["scale"] == 1.5
    finally:
        await d.stop(3)


async def test_the_ai_can_never_press_anything_in_our_settings_window(rig, page):
    """GNOME puts an ordinary window into a frame of its own, and it is the frame that lies at the point of the click."""
    window = Helper(rig, WINDOW)
    try:
        xid = (await window.line())["window"]
        rig.driver.cast("own", windows=[xid], bar=[], overlay=0)
        await asyncio.sleep(0.6)
        await fresh(rig, page)
        w = next(w for w in rig.desk.probe("windows") if w["id"] == xid)
        k = rig.frame["k"]
        await quiet(rig.act("click", check=False, x=round((w["x"] + w["w"] / 2) / k), y=round((w["y"] + w["h"] * 0.6) / k)))
        await asyncio.sleep(0.4)
        assert "pressed" not in window.heard, "the AI has pressed a button of Khubin itself"
    finally:
        rig.driver.cast("own", windows=[], bar=[], overlay=0)
        await window.close()


@pytest_asyncio.fixture(loop_scope="session")
async def only_ours(rig, page):
    """Chrome had the keyboard and was minimised, and now our settings window has it. (our window, its number, Chrome's number)"""
    window = Helper(rig, WINDOW)
    chrome = next(w["id"] for w in rig.desk.probe("windows") if w["app"] == "Google-chrome")
    try:
        xid = (await window.line())["window"]
        rig.driver.cast("own", windows=[xid], bar=[], overlay=0)
        await fresh(rig, page)
        for what, which in (("front", chrome), ("minimize", chrome), ("front", xid)):
            rig.desk.probe("window", what, which)
            await asyncio.sleep(0.8)
        yield window, xid, chrome
    finally:
        rig.driver.cast("own", windows=[], bar=[], overlay=0)
        await window.close()
        rig.desk.probe("window", "front", chrome)
        await asyncio.sleep(0.8)


async def test_a_minimised_program_is_not_in_front(rig, only_ours):
    """Chrome was called the active window with nothing of it on the screen, and the first key brought it back and went into it."""
    _, _, chrome = only_ours
    assert "Chrome" not in str((await rig.look())["active"])
    await quiet(rig.act("key", text="escape"))
    await asyncio.sleep(0.6)
    assert next(w for w in rig.desk.probe("windows") if w["id"] == chrome)["minimized"]


async def test_the_ai_can_never_type_into_our_settings_window(rig, only_ours):
    """There is nobody else to give the keyboard to. Tab and Space pressed our own button."""
    window, _, chrome = only_ours
    others = [w["id"] for w in rig.desk.probe("windows") if w["id"] != chrome]     # the icons on the desktop are a window as well
    rig.driver.cast("own", windows=others, bar=[], overlay=0)
    codes = [await quiet(rig.act(verb, text=text)) for verb, text in (("type", "hello"), ("key", "tab"), ("key", "space"), ("hold", "enter"))]
    assert codes == ["own_window"] * 4 and "pressed" not in window.heard
    assert await quiet(rig.act("key", text="super+d")) == ""                # this one is for GNOME, whatever is in front


async def test_in_the_overview_no_program_has_the_keyboard(rig, page):
    """X goes on calling the window behind it the active one. The guard took what was typed for words in that program: "power off"
    and Enter needed no yes with a text editor behind, and with a terminal every search did."""
    window = Helper(rig, WINDOW)
    try:
        xid = (await window.line())["window"]
        await asyncio.sleep(0.5)
        await rig.new_gen()
        before = await rig.driver.call("focused")
        await rig.act("key", text="super")
        await asyncio.sleep(0.6)
        there = await rig.driver.call("focused")
        await rig.act("key", text="escape")
        await asyncio.sleep(0.6)
        after = await rig.driver.call("focused")
    finally:
        await asyncio.to_thread(rig.show_windows)
        await window.close()
        await asyncio.sleep(0.6)
    assert before["xid"] == after["xid"] == xid and there == {"app": "", "window": "", "xid": 0, "typed": 0}


async def test_a_long_text_for_the_search_of_the_overview_arrives_whole(rig, only_ours):
    """Until the first letter is there, X still calls the window active that had the keyboard before. When its search took over
    in the middle of the text, this counted as another window: "stale". It goes without a program as well."""
    window, xid, chrome = only_ours
    for own in ([], [w["id"] for w in rig.desk.probe("windows") if w["id"] != chrome]):
        rig.driver.cast("own", windows=own, bar=[], overlay=0)
        rig.desk.probe("window", "front", xid)
        await asyncio.sleep(0.5)
        assert await quiet(rig.act("key", text="super")) == ""
        await asyncio.sleep(1)
        assert await quiet(rig.act("type", text="nothing on this machine has a name as long as this one " * 2)) == ""
        await asyncio.to_thread(rig.show_windows)
    assert "pressed" not in window.heard


async def test_a_click_below_our_bar_does_not_land_on_the_bar(rig, page, bar):  # noqa: F811
    """The bar tells the X server its shape whenever its words change, also in the moment in which the driver has made it let
    the mouse through. With the real bar 4 of 189 such clicks went into the bar, where the stop button is, and counted as done."""
    await fresh(rig, page)
    gamma = rig.at(400, 60)
    await rig.act("move", **rig.at(700, 700))
    page.events.clear()
    words = Helper(rig, HANDS, "say", f"at:{px(rig, gamma)}", f"shape:{bar[0]['bar']},0,0,840,120")
    await words.line()
    await rig.act("click", speed="slow", check=False, **gamma)
    await words.end()
    await asyncio.sleep(0.4)
    assert [e["id"] for e in page.of("click")] == ["c"], "the click has gone into our own bar"


async def test_what_is_read_below_our_bar_is_never_the_bar_itself(rig, page, bar):  # noqa: F811
    """The core sends the mouse off and has the button read at the same moment. While the mouse is on its way below the bar,
    the driver no longer finds the bar. On a busy machine 22 of 117 readings were of our own words, for instance "คลิก ส่ง"."""
    f = await fresh(rig, page)
    gamma = rig.at(400, 60)
    await rig.act("move", **rig.at(700, 700))
    step = asyncio.create_task(rig.act("aim", speed="slow", check=False, **gamma))
    await asyncio.sleep(0.22)
    z = await rig.driver.call("zoom", frame=f["frame"], rect=[gamma["x"] - 30, gamma["y"] - 10, 60, 20])
    await step
    assert np.asarray(Image.open(io.BytesIO(z.data)).convert("L")).mean() > 120, "the picture shows our own bar"


async def test_our_bar_keeps_the_shape_it_has_given_itself(rig, page, bar):  # noqa: F811
    """What the bar has said about its shape in the meantime is overwritten: its new stop button lets the mouse through."""
    await fresh(rig, page)
    await rig.act("move", **rig.at(700, 700))
    words = Helper(rig, HANDS, "say", "hear", f"shape:{bar[0]['bar']},0,0,600,120", "say")
    await words.line()
    step = asyncio.create_task(rig.act("aim", speed="slow", check=False, **rig.at(400, 60)))
    await asyncio.sleep(0.22)
    words.go()
    await words.end()
    await step
    look = Helper(rig, HANDS, f"tell:{bar[0]['bar']}")
    now = await look.line()
    await look.end()
    assert now == [[0, 0, 600, 120]], "its stop button may now lie outside of what takes the mouse"


async def test_our_bar_that_has_grown_is_no_change_of_the_screen(rig, page, bar):  # noqa: F811
    """The step is named in the bar, the bar gets wider, and now it covers what was free in the picture. The click could go
    through it, but it is refused as stale, and the AI needs another turn."""
    xid = bar[0]["bar"]
    place = next(w for w in rig.desk.probe("windows") if w["id"] == xid)
    rig.desk.probe("window", "place", xid, place["x"] + 900, place["y"], place["w"], place["h"])
    await asyncio.sleep(0.6)
    await fresh(rig, page)
    rig.desk.probe("window", "place", xid, place["x"], place["y"], place["w"], place["h"])
    await asyncio.sleep(0.6)
    page.events.clear()
    assert await quiet(rig.act("click", **rig.at(400, 60))) == ""
    await page.until(lambda: page.of("click"))


async def at_the_top(rig, xid: int) -> int:
    """Put the bar where the real one is: in the middle, right below the panel. Returns where its window begins."""
    place = next(w for w in rig.desk.probe("windows") if w["id"] == xid)
    rig.desk.probe("window", "place", xid, 1920 - place["w"] // 2, 64, place["w"], place["h"])
    await asyncio.sleep(0.6)
    return next(w for w in rig.desk.probe("windows") if w["id"] == xid)["y"]


async def test_the_panel_of_gnome_stays_whole_in_the_picture(rig, page, bar):  # noqa: F811
    """The bar sits right below the panel. The panel is no window, so what is put in place of the bar's shadow wipes out half
    of the clock, in every picture. The bar cannot draw there: its window begins below the panel."""
    top = await at_the_top(rig, bar[0]["bar"])

    async def panel() -> np.ndarray:
        await fresh(rig, page)
        k = rig.frame["k"]
        return np.asarray(Image.open(io.BytesIO(rig.frame.data)).convert("L"))[:int(min(top, 64) / k) - 1].astype(int)

    with_bar = await panel()
    rig.driver.cast("own", windows=[], bar=[], overlay=None)
    without = await panel()
    assert int((np.abs(with_bar - without) > 60).sum()) < 20, "part of the panel is missing"


async def test_a_notification_of_gnome_can_be_read(rig, page, bar):  # noqa: F811
    """It appears exactly where our bar is, and above it. Nobody sees the bar then, but the driver replaces that place all the
    same, by the windows below. So the AI gets a notification with a hole. The same goes for the search field of the overview."""
    await at_the_top(rig, bar[0]["bar"])
    await fresh(rig, page)
    notes = ["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications", "--object-path", "/org/freedesktop/Notifications", "--method"]
    said = rig.desk.run([*notes, "org.freedesktop.Notifications.Notify", "mail", "0", "mail-unread", "New mail from Somchai", "The meeting has moved to 14:00, please confirm",
                         "[]", "{'urgency': <byte 2>}", "20000"]).stdout
    try:
        await asyncio.sleep(1.5)
        seen = np.asarray(Image.open(io.BytesIO((await rig.look()).data)).convert("L")).astype(int)
        rig.driver.cast("own", windows=[], bar=[], overlay=None)
        real = np.asarray(Image.open(io.BytesIO((await rig.look()).data)).convert("L")).astype(int)
        wrong = int((np.abs(seen - real) > 60)[26:100].sum())
        assert wrong < 20, f"{wrong} pixels of the notification are missing in the picture"
    finally:
        rig.desk.run([*notes, "org.freedesktop.Notifications.CloseNotification", "".join(c for c in said if c.isdigit() or c == " ").split()[-1]])
        await asyncio.sleep(0.5)


# ------------------------------------------------------------------ is it still the same thing?


ROWS = ("for(const e of document.querySelectorAll('.x'))e.remove();host=document.createElement('div');host.className='x';host.style.cssText='left:0;top:0;width:1500px;height:900px;background:#fff;z-index:9;font:14px sans-serif';"
        "document.body.append(host);names=['Somchai Jaidee: meeting tomorrow at 10:00','Accounting: invoice for December','Google: your storage is almost full','Anan P.: re: quotation QT-6912-044',"
        "'Thai Wattana Co.: order PO-2291 confirmed','GitHub: build failed on main','Kerry: your parcel is on its way'];"
        "draw=from=>{host.innerHTML=names.slice(from).map((n,i)=>'<div style=\"left:40px;top:'+(20+i*40)+'px;width:1100px;height:40px;line-height:40px;border-bottom:1px solid #eee\" data-n=\"'+n+'\">'+n+'</div>').join('');"
        "for(const r of host.children)r.onmousedown=()=>say('row',{id:r.dataset.n})};draw(1);1")


@pytest.mark.parametrize("where,x", [("on its text", 140), ("beside its text", 420)])
async def test_a_list_that_has_moved_by_one_row_is_not_the_same(rig, page, where, x):
    """A new mail arrives while the AI thinks. In lists like those of Odoo a click anywhere in the row opens it, but a place
    without letters is never compared: 24 of 24 such clicks went to the wrong row, and 8 of 24 just beside a short name."""
    await fresh(rig, page)
    page.run(ROWS)
    await asyncio.sleep(0.4)
    await rig.act("move", **rig.at(1300, 700))
    assert (await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15))["settled"]     # as before every picture
    await rig.look()
    third = rig.at(x, 20 + 2.5 * 40)                        # "Anan P."
    page.events.clear()
    page.run("draw(0);1")
    await asyncio.sleep(0.3)
    try:
        code = await quiet(rig.act("click", **third))
        await asyncio.sleep(0.3)
        assert code == "stale", f"clicked {page.of('row')[0]['id']!r} instead of 'Anan P.'"
    finally:
        page.run("host.remove();1")
        await asyncio.sleep(0.2)


async def test_an_aim_is_not_believed_for_ever(rig, page):
    """Between aim and click the AI may still be writing, the button is read, and while the person still talks it can take many
    seconds. What has come over the button by then is clicked without another look."""
    await fresh(rig, page)
    alpha = rig.at(100, 60)
    await rig.act("aim", **alpha)
    await asyncio.sleep(1.5)
    page.run("menu=document.createElement('div');menu.style.cssText='left:0;top:0;width:500px;height:320px;background:#333;color:#fff';menu.textContent='A menu';menu.onmousedown=()=>say('row',{id:'menu'});document.body.append(menu);1")
    await asyncio.sleep(0.3)
    try:
        assert await quiet(rig.act("click", aimed=True, **alpha)) == "stale"
    finally:
        page.run("menu.remove();1")
        await asyncio.sleep(0.2)


async def test_a_file_opened_from_a_list_is_waited_for(rig, page):
    """In the list view of Files the chosen row lights up over the whole width of the window. That is more than 2 % of the
    screen and is taken for the reaction, so the wait ends before the program has started."""
    await fresh(rig, page)
    page.run("document.title='Documents nautilus';row=document.createElement('div');row.textContent='report.ods';row.style.cssText='left:20px;top:480px;width:1780px;height:34px;background:#fff';document.body.append(row);"
             "row.onmousedown=()=>{row.style.background='#cde'};row.ondblclick=()=>setTimeout(()=>{win=window.open('about:blank','','popup,width=700,height=500');say('opened')},1600);1")
    for _ in range(50):
        if "nautilus" in (await rig.look())["active"]["title"]:
            break
        await asyncio.sleep(0.1)
    try:
        await rig.act("double", **rig.at(900, 497))
        r = await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15)
        opened = bool(page.of("opened"))
        await page.until(lambda: page.of("opened"))
        assert opened, f"settled after {r['ms']} ms, before the program was there"
    finally:
        page.run("win.close();row.remove();document.title='driver test';1")
        await asyncio.sleep(0.6)


async def test_a_quiet_screen_is_quiet_however_late_one_asks(rig, page):
    """The AI has clicked and goes on writing for three seconds; only then the core asks for the wait before the next picture.
    The time is counted from the click, so there is none left: "not settled" after 5 ms, although nothing moves. From then on
    the page counts as one that never rests: the next waits are cut to a third, and moved rows are no longer noticed."""
    await fresh(rig, page)
    await rig.act("click", **rig.at(200, 138))
    assert (await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15))["settled"]
    await rig.act("click", **rig.at(200, 138))
    await asyncio.sleep(3.3)
    late = await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15)
    page.run("a.onclick=()=>{let n=0;const f=()=>{late.innerHTML+='<p>line '+(++n)+' of a list that is still being filled</p>';if(n<8)setTimeout(f,200)};setTimeout(f,150)};1")
    await asyncio.sleep(0.2)
    await rig.act("click", **rig.at(100, 60))
    await rig.driver.call("settle", gen=rig.gen, after="click", final=True, timeout=15)
    page.run("a.onclick=null;'lines '+late.children.length")
    lines = (await page.until(lambda: [e for e in page.of("did") if e["r"].startswith("lines")]))[0]["r"]
    await asyncio.sleep(1.5)
    assert late["settled"] and lines == "lines 8", f"the late wait said {dict(late)}; the next picture would have shown {lines} of 8"


async def test_words_for_a_program_that_has_not_come_do_not_go_to_another_window(rig, page):
    """open "calculator", type "12+30": when its window does not come (the program was closed a moment ago, or starts slowly) the
    wait ends after 8 to 12 s, and the words go to whatever is in front. With the real core 2 of 4 such requests wrote "12+30="
    into a web page and reported success."""
    await fresh(rig, page)
    folder = rig.desk.home / ".local/share/applications"
    (folder / "khubin-slowpoke.desktop").write_text("[Desktop Entry]\nType=Application\nName=Slowpoke\nExec=sleep 60\nIcon=utilities-terminal\n")
    await asyncio.sleep(0.5)
    try:
        await rig.act("click", **rig.at(200, 240))
        await rig.act("open", text="Slowpoke")
        r = await rig.driver.call("settle", gen=rig.gen, after="open", final=False, timeout=20)
        code = await quiet(rig.act("type", text="for the slow program"))
        await asyncio.sleep(0.4)
        assert page.value("m") == "" and code, f"typed into the web page after the wait had said {dict(r)}"
    finally:
        (folder / "khubin-slowpoke.desktop").unlink()
        await asyncio.to_thread(rig.desk.end, [pid for pid, name in rig.desk.processes() if name == "sleep"])
