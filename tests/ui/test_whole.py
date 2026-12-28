"""The whole ui with its real pages on a desktop made of Chrome tabs: what a person does, on every computer and without a screen.
tests/test_ui_bar.py does the same, and more, with the real windows of GNOME."""
import asyncio

import pytest

from khubin.ui.words import words

from .desktop import Desktop
from .pages import chrome

VALUES = {"language": "en", "hotkey": "super+j", "position": "center", "theme": {"background": "", "text": "", "accent": ""}, "blocked_apps": [],
          "confirm": "ask"}
CONFIRM = {"id": "c", "title": "Ready to send. Send it?", "detail": "“Send” in Mail", "kind": "send", "seconds": None, "offer_all": False}
EN = words("en")


@pytest.fixture
async def d():
    async with chrome() as b, Desktop(b) as desktop:
        desktop.cast("settings", values=VALUES, options={"mics": []}, open=False)
        yield desktop
        assert not desktop.problems, desktop.problems


async def shown(d, focus=False) -> tuple:
    d.cast("show", focus=focus)
    await d.until(d.shape)
    await d.rest()
    return d.shape()[0]


async def test_the_shortcut_opens_it_ready_to_type_and_the_keyboard_goes_back(d):
    left, top, right, bottom = await shown(d, focus=True)
    assert (right - left, bottom - top) == (300, 44) and abs((left + right) / 2 - 960) <= 0.5 and top == 42
    await d.type("open my mail")
    await d.key("Return")
    await d.until(lambda: d.got("submit") == [{"text": "open my mail"}] and d.keyboard is None)
    await d.type("x")
    assert d.caught == [("key", "x")]


async def test_the_mouse_goes_through_everywhere_else(d):
    left, top, right, bottom = await shown(d)
    d.cast("confirm", **CONFIRM)
    await d.until(lambda: len(d.shape()) == 2)
    await d.rest()
    card = d.shape()[-1]
    outside = [(left - 60, 64), (960, 89.5), (card[2] + 6, card[1] + 40), (960, card[3] + 6)]
    for x, y in outside:
        await d.click(x, y)
    await d.click(card[0] + 60, card[1] + 24)
    assert len(d.caught) == len(outside)


async def test_buttons_never_take_the_keyboard(d):
    await shown(d)
    d.cast("state", state="acting", text="Click Send", sub="3")
    await d.until(lambda: d.shape()[0][2] - d.shape()[0][0] < 290)
    await d.rest()
    await d.click(d.shape()[0][2] - 22, 64)
    await d.until(lambda: d.got("stop"))
    assert d.keyboard is None
    d.cast("state", state="confirm", text="x")
    d.cast("confirm", **CONFIRM)
    await d.until(lambda: len(d.shape()) == 2)
    await d.rest()
    await d.key("Return")                                                               # typed into the program, so it is no answer
    card = d.shape()[-1]
    await d.click((card[0] + card[2]) / 2 + 100, card[3] - 36)
    await d.until(lambda: d.got("answer"))
    assert d.got("answer") == [{"id": "c", "yes": True, "all": False}] and d.keyboard is None and d.caught == [("key", "Enter")]


async def test_the_small_x_comes_with_the_mouse_and_goes_without_it(d):
    *_, right, _ = await shown(d)
    await d.move(right - 100, 64)
    await d.until(lambda: d.shape()[0][2] > right + 20)
    await d.move(300, 700)
    await d.until(lambda: d.shape()[0][2] == right)
    await d.move(right - 100, 64)
    await d.until(lambda: d.shape()[0][2] > right + 20)
    await d.click(right + 22, 64)
    await d.until(lambda: d.got("close") and not d.app.bar.host.visible())
    assert d.shape() == []


async def test_it_can_be_dragged_and_remembers_the_place(d):
    await shown(d)
    await d.move(1000, 64)
    await d.press()
    for n in range(1, 25):
        await d.move(1000 + 34 * n, 66)
        await asyncio.sleep(0.016)
    await d.release()
    await d.until(lambda: d.got("set"))
    await d.rest()
    assert d.got("set") == [{"key": "position", "value": "right"}] and d.shape()[0][2] == pytest.approx(1920 - 12, abs=1)
    assert not d.got("submit") and d.keyboard is None


async def test_drawings_let_the_mouse_through_except_at_the_x(d):
    d.cast("mark", ops=[{"op": "circle", "x": 700, "y": 600, "r": 50, "label": "Here"}, {"op": "arrow", "x": 1500, "y": 300, "x2": 1700, "y2": 8, "label": ""}])
    await d.until(lambda: len(d.shape("overlay")) == 2)
    await asyncio.sleep(0.4)                                                            # the pen needs 0.3 s
    seen = (await d.picture((640, 540, 760, 660))).getcolors(1 << 20)
    assert sum(n for n, (r, g, b) in seen if r > 200 and 60 < g < 190 and b < 110) > 1500        # the ring
    await d.click(700, 600)
    assert d.caught == [("click", 700, 600)]
    x0, y0, x1, y1 = min(d.shape("overlay"), key=lambda s: abs(s[0] - 700))
    await d.click((x0 + x1) / 2, (y0 + y1) / 2)
    await d.until(lambda: len(d.shape("overlay")) == 1)
    assert len(d.caught) == 1
    d.cast("state", state="thinking", text="Looking")
    await d.until(lambda: d.shape("overlay") == [])                                     # the AI's clicks must never find an x


async def test_the_settings_window(d):
    d.cast("settings", values=VALUES, options={"mics": []}, open=True)
    await d.until(lambda: d.app.panel.page and d.app.panel.page._waiting is None)
    await d.rest()
    panel = d.app.panel.host
    left, top, w, h = panel.box()
    assert panel.visible() and panel.text == EN["settings"] and d.keyboard is panel
    await d.click(left + w - 90, top + 180)                                             # the shortcut
    await d.until(lambda: d.got("recording") == [{"on": True}])
    d.app.panel._keys.press("super", "k")
    await d.until(lambda: d.got("set") == [{"key": "hotkey", "value": "super+k"}])
    await d.click(left + 120, top + 123)                                                # how it works
    await d.rest()
    await d.click(left + 560, top + 440)
    await d.type("always use chrome")
    panel.closed()                                                                      # nothing that was typed is lost
    await d.until(lambda: {"key": "instructions", "value": "always use chrome"} in d.got("set"))
    await d.until(lambda: panel.view is None)
    assert not panel.visible() and d.keyboard is None


async def test_a_page_that_dies_comes_back_as_it_was(d):
    await shown(d)
    d.cast("state", state="acting", text="Click Send", sub="7")
    await d.until(lambda: d.shape()[0][2] - d.shape()[0][0] < 290)
    await d.rest()
    before = d.shape()
    view = d.app.bar.page.view
    view.died("ended")
    await d.until(lambda: len(d.got("ready")) == 2)
    await d.until(lambda: d.shape() == before)                                          # it grows into it for a quarter of a second
    await d.rest()
    assert await view.page.evaluate("$('#line').textContent") == "Click Send" + EN["step_n"].format(7)


async def test_a_click_of_the_ai_goes_to_what_lies_below(d):
    left, *_ = await shown(d)
    d.cast("aside", n=1, on=True)
    await d.until(lambda: d.got("aside_done") == [{"n": 1}])
    await d.click(left + 60, 64)
    d.cast("aside", n=2, on=False)
    await d.until(lambda: len(d.got("aside_done")) == 2)
    assert d.caught == [("click", left + 60, 64)] and d.keyboard is None
    await d.click(left + 60, 64)
    await d.until(lambda: d.keyboard is d.app.bar.host)
    assert len(d.caught) == 1
