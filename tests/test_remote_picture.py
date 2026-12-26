"""Looking around in the picture with fingers and mouse, and how it gets onto the screen."""
import asyncio
import math
import time

import pytest

from tests.remote_pages.browser import MAC, PHONE, PHONE_FLAT, browser, tab
from tests.remote_pages.kit import at_rest, calm, FakeHub, page_server, picture, until


async def double_tap(t, x, y):
    """Two taps 90 ms apart by the clock of the glass; the page is busy in between and hears of the second one only half a second later."""
    c = await t.page.context.new_cdp_session(t.page)
    began = time.time()
    await t.page.evaluate("""() => addEventListener("pointerup", () => { const until = performance.now() + 500; while (performance.now() < until); }, { once: true })""")
    for at, what in ((0, "touchStart"), (0.05, "touchEnd"), (0.14, "touchStart"), (0.19, "touchEnd")):
        await c.send("Input.dispatchTouchEvent", {"type": what, "touchPoints": [{"x": x, "y": y}] if what == "touchStart" else [], "timestamp": began + at})
    await c.detach()


VIEW = "(() => { const m = new DOMMatrix(getComputedStyle(document.getElementById('film')).transform); return [m.a, m.e, m.f] })()"


async def view(t):
    await asyncio.sleep(0.45)                   # until it has begun to glide, and mostly stopped
    await calm(t.page)
    return await at_rest(lambda: t.page.evaluate(VIEW))


async def fingers(t, *paths, steps=8):
    """Move one or two fingers at once, each from one place to another."""
    c = await t.page.context.new_cdp_session(t.page)
    def points(k):
        return [{"x": a[0] + (b[0] - a[0]) * k, "y": a[1] + (b[1] - a[1]) * k, "id": i} for i, (a, b) in enumerate(paths)]
    await c.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": points(0)})
    for i in range(1, steps + 1):
        await c.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": points(i / steps)})
        await asyncio.sleep(0.016)
    await asyncio.sleep(0.1)                    # held still before letting go, so that it does not run on
    await c.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    await c.detach()


async def test_pinch_pan_and_double_tap():
    async with page_server() as r, browser("chrome") as b, tab(b, r, PHONE) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await t.gone("#cover p")
        fit, x, y = await view(t)
        assert math.isclose(fit, 390 / 1920, rel_tol=0.01) and (round(x), round(y)) == (0, 0), "the whole screen to begin with"
        # the place between the fingers stays between them
        await fingers(t, ((150, 170), (90, 170)), ((210, 170), (270, 170)))
        scale, x, y = await view(t)
        assert math.isclose(scale, 3 * fit, rel_tol=0.05)
        assert math.isclose((180 - x) / scale, 180 / fit, rel_tol=0.03), "it grew around the fingers"
        await fingers(t, ((200, 170), (140, 150)))
        assert [round(v) for v in (await view(t))[1:]] == [round(x - 60), round(y - 20)]
        for _ in range(3):
            await fingers(t, ((100, 170), (380, 280)), steps=4)
        assert (await view(t))[1:] == [0, 0], "never past the edge"
        await double_tap(t, 195, 170)
        assert math.isclose((await view(t))[0], fit, rel_tol=0.01), "a double tap shows everything again"
        await double_tap(t, 300, 200)
        assert (await view(t))[0] > 2 * fit, "and the next one enlarges"
        await fingers(t, ((150, 170), (190, 170)), ((250, 170), (210, 170)), steps=4)
        assert await t.page.evaluate("visualViewport.scale") == 1, "the page itself is never enlarged"


async def test_a_finger_that_rests_before_it_is_lifted_does_not_throw_the_picture():
    """The page is busy, and hears of the last movement and of the lifting at the same moment. By the clock of the glass there were 0.2 s in between."""
    async with page_server() as r, browser("chrome") as b, tab(b, r, PHONE) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await t.gone("#cover p")
        await double_tap(t, 195, 170)
        _, x, y = await view(t)
        c, began = await t.page.context.new_cdp_session(t.page), time.time()
        async def touch(what, at, *place):
            await c.send("Input.dispatchTouchEvent", {"type": what, "timestamp": began + at, "touchPoints": [{"x": px, "y": py} for px, py in place]})
        await touch("touchStart", 0, (200, 170))
        for n in range(1, 4):
            await touch("touchMove", 0.016 * n, (200 - 20 * n, 170))
        await t.page.evaluate("setTimeout(() => { const until = performance.now() + 400; while (performance.now() < until); }, 0)")
        await asyncio.gather(touch("touchMove", 0.064, (120, 170)), touch("touchEnd", 0.264))
        assert (await view(t))[1:] == [pytest.approx(x - 80, abs=1), pytest.approx(y, abs=1)]


async def test_mouse_wheel_and_buttons_on_a_mac():
    async with page_server() as r, browser("chrome") as b, tab(b, r, MAC) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await t.gone("#cover p")
        fit = (await view(t))[0]
        assert not await t.page.is_visible("#fit")
        await t.page.mouse.move(500, 400)
        await t.page.keyboard.down("Control")
        await t.page.mouse.wheel(0, -80)
        await t.page.keyboard.up("Control")
        scale, x, y = await view(t)
        assert scale > 1.3 * fit
        await t.page.mouse.wheel(30, 40)
        _, x2, y2 = await view(t)               # Chrome without a window halves the way of the wheel on such a screen
        assert x2 < x and y2 < y and math.isclose((x - x2) / (y - y2), 30 / 40, rel_tol=0.01)
        await t.page.click("#fit")
        assert math.isclose((await view(t))[0], fit, rel_tol=0.01)


async def test_turned_picture_follows_the_finger():
    async with page_server() as r, browser("chrome") as b, tab(b, r, PHONE) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await t.gone("#cover p")
        await t.page.click("#large")
        await t.page.click("#turn")
        fit = (await view(t))[0]
        assert fit > 0.27, "on its side the picture is larger"
        await fingers(t, ((200, 250), (200, 190)), ((200, 310), (200, 370)))
        scale, x, y = await view(t)
        assert scale > 2 * fit
        await fingers(t, ((200, 300), (170, 260)))          # up and to the left on the glass is left and down on the turned page
        assert [round(v) for v in (await view(t))[1:]] == [round(x - 40), round(y + 30)]


@pytest.mark.parametrize("size", [PHONE, MAC])
async def test_follows_the_ai_and_leaves_the_person_alone_after_a_touch(size):
    async with page_server() as r, browser("chrome") as b, tab(b, r, size) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await t.gone("#cover p")
        fit = (await view(t))[0]
        r.event("action", n=1, verb="click", label="x", x=1092, y=614, ok=True, err="")
        assert math.isclose((await view(t))[0], fit, rel_tol=0.01), "only when asked to"
        await t.shows("#spot i")
        await t.page.click("#more")
        await t.page.locator("#sheet [role=switch]").last.click()
        await t.page.click("#more")
        await asyncio.sleep(0.2)
        r.event("action", n=2, verb="click", label="x", x=1092, y=614, ok=True, err="")
        scale, x, y = await view(t)
        assert scale > 1.3 * fit
        box = await t.page.locator("#stage").bounding_box()
        assert abs(x + 1440 * scale - box["width"] / 2) < 3 or x + 1920 * scale - box["width"] < 1, "the place is in the middle, as far as the edge allows"
        await t.page.mouse.move(box["x"] + 100, box["y"] + 100)
        await t.page.mouse.down()
        await t.page.mouse.move(box["x"] + 60, box["y"] + 100, steps=4)
        await t.page.mouse.up()
        moved = await view(t)
        r.event("action", n=3, verb="click", label="x", x=100, y=100, ok=True, err="")
        assert await view(t) == moved
        await t.page.reload()
        await until(lambda: r.connected)
        await t.page.click("#more")
        assert await t.page.locator("#sheet [role=switch]").last.get_attribute("aria-checked") == "true", "the browser remembers the wish"


async def test_decoder_that_swallows_everything_is_given_up():
    """It says that it can, takes every picture and never gives one back: nobody should look at a black rectangle for long."""
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.page.add_init_script("VideoDecoder.prototype.decode = function () { window.taken = (window.taken ?? 0) + 1 }")
        await t.pair()
        for n in range(100):
            r.frame(picture(n), (1920, 1080))
            await asyncio.sleep(0.08)
            if r._page and r._page._film and r._page._film._encoder.kind == 1 and r._page._film._n:
                break
        else:
            raise AssertionError("still waiting for the decoder")
        assert n < 70 and await t.page.evaluate("window.taken") == 2, "two are on their way, then nothing more is sent"
        await t.gone("#cover p")


async def test_decoder_that_fails_gets_a_new_start_and_then_jpeg():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.page.add_init_script("""const Real = VideoDecoder; window.VideoDecoder = class extends Real {
            constructor(o) { super({ output: o.output, error: o.error }); this.tell = o.error; }
            decode(chunk) { if (window.broken) { window.failed = (window.failed ?? 0) + 1; this.tell(new DOMException("broken", "EncodingError")); } else super.decode(chunk); } };""")
        await t.pair()
        n = 0

        async def film(done, seconds=6):
            nonlocal n
            for _ in range(int(seconds * 12)):
                n += 1
                r.frame(picture(n), (1920, 1080))
                await asyncio.sleep(0.08)
                if done():
                    return
            raise AssertionError("it did not come so far")

        await film(lambda: r._page and r._page._film and r._page._film._n > 3)
        assert r._page._film._encoder.kind == 2, "H.264 to begin with"
        await t.page.evaluate("window.broken = true")
        await film(lambda: r._page and r._page._film and r._page._film._encoder.kind == 1 and r._page._film._n > 2, 12)
        assert await t.page.evaluate("window.failed") == 3
        await t.gone("#cover p")


async def test_h264_colours_and_text_arrive_as_they_were():
    """A picture with large areas of our own colours, through the encoder and Chrome's decoder."""
    from PIL import Image
    import io
    colours = [(255, 122, 26), (18, 21, 28), (60, 203, 127), (255, 77, 77), (244, 245, 247), (40, 90, 220)]
    im = Image.new("RGB", (1920, 1080))
    for i, c in enumerate(colours):
        im.paste(c, (i * 320, 0, i * 320 + 320, 1080))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=90, subsampling=0)
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        r.frame(out.getvalue(), (1920, 1080))
        await t.gone("#cover p")
        await asyncio.sleep(0.5)
        seen = await t.page.evaluate("""() => { const c = document.getElementById("film").getContext("2d");
            return [0, 1, 2, 3, 4, 5].map((i) => [...c.getImageData(i * 320 + 160, 540, 1, 1).data].slice(0, 3)) }""")
        for got, want in zip(seen, colours):
            assert max(abs(a - b) for a, b in zip(got, want)) <= 12, (got, want)


async def test_question_on_a_phone_on_its_side_leaves_the_button_in_view():
    """The card lies on one half of the picture, so the picture makes room on the other."""
    async with page_server() as r, browser("chrome") as b, tab(b, r, PHONE_FLAT) as t:
        await t.pair()
        r.frame(picture(1), (1920, 1080))
        await t.gone("#cover p")
        middle = await view(t)
        for n, at in enumerate((0.62, 0.3)):
            r.event("action", n=n, verb="click", label="x", x=round(1456 * at), y=700, ok=True, err="")
            r.event("confirm", id=f"c{n}", title="Send it?", detail="“Send” in Mail\nTo: someone@example.com", kind="send", seconds=None, offer_all=False)
            await t.shows("#card h2")
            scale, x, _ = await view(t)
            card, stage = await t.page.locator("#card").bounding_box(), await t.page.locator("#stage").bounding_box()
            button = stage["x"] + x + 1920 * at * scale
            assert not card["x"] - 10 < button < card["x"] + card["width"] + 10
            r.event("close_card", id=f"c{n}")
            await t.gone("#card")
            assert await view(t) == middle
