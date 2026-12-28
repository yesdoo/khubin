"""The page as a busy person uses it: an iPhone in one hand, its keyboard open, turned on its side, with a signal that comes and
goes. Nearly all of this went wrong once."""
import asyncio
import contextlib
import dataclasses
import socket
import time

import pytest

from khubin.core.texts import tr
from khubin.remote import address, server
from tests.remote_pages.browser import MAC, PHONE, PHONE_FLAT, SMALL_PHONE, browser, tab
from tests.remote_pages.kit import FakeHub, free_port, page_server, picture, until
from tests.test_app import running      # noqa: F401  the running core, a fixture

# What an iPhone does when its keyboard opens: the page keeps its size, but only the part above the keyboard can be seen.
KEYBOARD = """
const real = window.visualViewport, view = new EventTarget();
let lost = 0;
for (const k of ["width", "scale", "offsetLeft", "offsetTop"]) Object.defineProperty(view, k, { get: () => real[k] });
Object.defineProperty(view, "height", { get: () => real.height - lost });
real.addEventListener("resize", () => view.dispatchEvent(new Event("resize")));
Object.defineProperty(window, "visualViewport", { get: () => view });
window.keyboard = (height) => { lost = height; view.dispatchEvent(new Event("resize")); };
"""
SEEN = """(what) => { const e = document.querySelector(what), r = e.getBoundingClientRect();
  return e.checkVisibility() && r.top >= -1 && r.bottom <= visualViewport.height + 1 }"""
COMMAND = "\n".join(["cd ~/Documents/quotations && tar czf ~/backup/quotations-2026-12.tar.gz ./2026", "find ~/Downloads -name '*.tmp' -mtime +30 -delete", "rm -rf ~/Documents/quotations/2024",
                     "rsync -a --delete ~/backup/ /media/backup/khubin/", "du -sh ~/backup /media/backup/khubin", "journalctl --user --since today | grep -i error | tail -n 20", "echo done"])


def ask(r, hub, n=1, **more):
    card = {"id": f"c{n}", "title": "This may be gone for good. Delete it?", "detail": "“Delete forever” in quotation_2024-01.pdf", "note": "", "kind": "delete", "seconds": None, "offer_all": False} | more
    hub.card = {"card": "confirm", **card}
    r.event("state", state="confirm", text=card["title"], sub="")
    r.event("confirm", **card)


async def write(t, text, keyboard):
    """Tap the field, and the phone's keyboard comes up."""
    if await t.page.is_visible("#write"):
        await t.page.click("#write")
    else:
        await t.page.tap("#text")
    await t.page.evaluate("keyboard", keyboard)
    await t.page.keyboard.type(text)


@contextlib.asynccontextmanager
async def on_a_phone(size=PHONE, hub=None, **more):
    hub = hub or FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r, size, **more) as t:
        await t.page.add_init_script(KEYBOARD)
        await t.pair()
        r.frame(picture(), (1920, 1080))
        yield r, hub, t


class QuietLine:
    """A signal that can go away without anybody being told. New connections find the way again."""

    def __init__(self, to):
        self.to, self.port, self._alive = to, 0, []

    async def __aenter__(self):
        async def carry(reader, writer):
            alive = {"yes": True}
            self._alive.append(alive)
            there, back = await asyncio.open_connection("127.0.0.1", self.to)

            async def pump(a, b):
                with contextlib.suppress(ConnectionError):
                    while data := await a.read(65536):
                        if alive["yes"]:
                            b.write(data)
                    b.close()
            await asyncio.gather(pump(reader, back), pump(there, writer))

        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        self._server = await asyncio.start_server(carry, sock=s)
        return self

    async def __aexit__(self, *_):
        self._server.close()

    def goes_quiet(self):
        for a in self._alive:
            a["yes"] = False


@contextlib.asynccontextmanager
async def on_the_way(hub, size=PHONE, **more):
    port = free_port()
    async with QuietLine(port) as line, page_server(hub, port=port, origin=f"http://localhost:{line.port}") as r, browser("chrome") as b, tab(b, r, size, **more) as t:
        await t.pair()
        await asyncio.sleep(2.2)                                    # until the page knows how quick this line is
        yield line, r, t


# ---------------------------------------------------------------- the keyboard is open

@pytest.mark.parametrize("size, keyboard", [(PHONE, 335), (SMALL_PHONE, 253), (PHONE_FLAT, 209)], ids=["phone", "small", "on its side"])
async def test_stop_stays_in_sight_above_the_keyboard(size, keyboard):
    async with on_a_phone(size) as (r, hub, t):
        await write(t, "Do not forget to add the newest quotation, and tell him that I am away tomorrow. " * 3, keyboard)
        assert await t.page.evaluate(SEEN, "#stop") and await t.page.evaluate(SEEN, "#send")
        ask(r, hub, offer_all=True)
        await asyncio.sleep(0.3)
        assert await t.page.evaluate(SEEN, "#stop") and await t.page.evaluate(SEEN, "#send")
        if size is PHONE_FLAT:                                      # no room for a card, so its question stands at the top
            assert "Delete it?" in await t.words("#now") and await t.page.evaluate(SEEN, "#now")


async def test_a_phone_that_is_turned_while_its_keyboard_is_open():
    async with on_a_phone() as (r, hub, t):
        await write(t, "wait", 335)
        for size, keyboard in ((PHONE_FLAT, 209), (PHONE, 335)):
            await t.page.set_viewport_size(size["viewport"])
            await t.page.evaluate("keyboard", keyboard)
            await asyncio.sleep(0.2)
            assert await t.page.evaluate(SEEN, "#stop") and await t.page.evaluate(SEEN, "#text")


async def test_nothing_can_be_allowed_that_was_not_on_the_screen():
    """Its name lay behind the answers, and "Go ahead" counted."""
    async with on_a_phone() as (r, hub, t):
        await write(t, "Do not forget to add the newest quotation, and tell him that I am away tomorrow. " * 2, 335)
        ask(r, hub)
        await asyncio.sleep(1)
        assert await t.page.evaluate("(() => { const r = document.querySelector('#card .thing p').getBoundingClientRect(); return !!document.elementFromPoint(r.x + 20, r.y + r.height / 2)?.closest('.thing') })()")
        await t.page.click("#card .choices button:last-child")
        await until(lambda: hub.all("answer") == [("c1", True, False)])
        assert await t.page.evaluate("document.activeElement.id") == "text", "and they can go on writing"
        assert await t.page.evaluate("(() => { const e = document.getElementById('text'); return e.scrollHeight - e.scrollTop - e.clientHeight })()") < 3, "with the line they are writing in sight"


async def test_a_question_that_came_while_they_wrote_is_new_when_it_can_be_seen():
    """On its side there is no room for it beside the keyboard. The tap that ends the writing must not be an answer to it."""
    async with on_a_phone(PHONE_FLAT) as (r, hub, t):
        await write(t, "wait", 209)
        ask(r, hub)
        await asyncio.sleep(1.2)
        assert not await t.page.is_visible("#card")
        # The first tap from inside the page, at the first moment: before a slow computer has found the button, the 0.7 s may be over.
        await t.page.evaluate("""async () => { document.activeElement.blur(); keyboard(0);
          const yes = [...document.querySelectorAll("#card .choices button")].at(-1);
          while (!yes.checkVisibility() || !yes.getBoundingClientRect().width) await new Promise(requestAnimationFrame);
          yes.click() }""")
        yes = t.page.locator("#card .choices button").last
        await asyncio.sleep(0.2)
        assert not hub.all("answer")
        await asyncio.sleep(0.8)
        await yes.click()
        await until(lambda: hub.all("answer") == [("c1", True, False)])


async def test_read_on_puts_the_keyboard_away():
    async with on_a_phone(SMALL_PHONE) as (r, hub, t):
        await write(t, "wait", 253)
        ask(r, hub)
        yes = t.page.locator("#card .choices button").last
        await asyncio.sleep(1)
        assert (await yes.inner_text()).strip() == "Read on"
        await yes.click()
        assert await t.page.evaluate("document.activeElement.id") == ""
        await t.page.evaluate("keyboard(0)")
        await asyncio.sleep(0.9)
        assert (await yes.inner_text()).strip() == "Go ahead" and not hub.all("answer")


@pytest.mark.parametrize("size", [SMALL_PHONE, PHONE], ids=["small", "phone"])
async def test_a_question_is_read_in_a_few_taps(size):
    """It took thirty: every tap went on by a line, or by less."""
    async with on_a_phone(size) as (r, hub, t):
        ask(r, hub, kind="command", title="About to run this command. Run it?", detail=COMMAND, note="AI: Makes a backup of the quotations of 2026, then deletes those of 2024")
        yes, taps = t.page.locator("#card .choices button").last, 0
        await asyncio.sleep(0.4)
        while (await yes.inner_text()).strip() == "Read on" and taps < 10:
            await yes.click()
            await asyncio.sleep(0.45)
            taps += 1
        assert taps <= 5


# ---------------------------------------------------------------- questions

async def test_a_countdown_waits_for_whoever_reads_or_writes():
    async with on_a_phone() as (r, hub, t):
        ask(r, hub, kind="send", title="Ready to send. Send it?", detail="“Send” in Mail\n" + "A long letter. " * 60, seconds=30)
        await t.shows("#card .time", "Sending in")
        assert not hub.all("drafting")
        await t.page.locator("#card .read").tap()
        await until(lambda: hub.all("drafting") == [(True,)])
        r.event("close_card", id="c1")
        await write(t, "wait", 335)
        hub.asked.clear()
        ask(r, hub, 2, kind="send", seconds=30)
        await until(lambda: hub.all("drafting") == [(True,)])


@pytest.mark.parametrize("size", [PHONE, PHONE_FLAT, MAC], ids=["phone", "on its side", "mac"])
async def test_a_note_never_lies_on_the_answers(size):
    async with on_a_phone(size) as (r, hub, t):
        ask(r, hub)
        await t.shows("#card h2")
        r._page.send("hint", key="use_button")
        await t.shows("#note", "Tap “Go ahead” to confirm")
        await asyncio.sleep(0.3)
        assert await t.page.evaluate("""[...document.querySelectorAll("#card .choices button")].every((b) => {
          const r = b.getBoundingClientRect(); return b.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)) })""")


async def test_nothing_begins_above_the_screen_of_a_phone_on_its_side():
    """An iPhone keeps 21 px at its lower end for itself. The card gave way, and left the screen at the top."""
    async with on_a_phone(PHONE_FLAT) as (r, hub, t):
        cdp = await t.page.context.new_cdp_session(t.page)
        await cdp.send("Emulation.setSafeAreaInsetsOverride", {"insets": {"left": 47, "right": 47, "bottom": 21}})
        ask(r, hub, kind="command", detail=COMMAND)
        await asyncio.sleep(0.5)
        assert (await t.page.locator("#card").bounding_box())["y"] >= 0


async def test_the_ai_can_be_asked_to_click_what_it_only_wanted_to_show():
    """The computer has no mouse, and a phone cannot click there."""
    async with on_a_phone() as (r, hub, t):
        r.event("guide", x=100, y=100, r=30, label="Click “Compose”")
        await t.page.click("#card button:has-text('Click it for me')")
        await until(lambda: hub.all("submit") == [("Click it for me",)])
        assert not await t.page.is_visible("#note")


async def test_a_problem_that_was_closed_stays_closed():
    """It came back with every new line, and a phone gets a new one whenever somebody looks at it again."""
    async with on_a_phone() as (r, hub, t):
        hub.state |= {"state": "error", "text": "Claude is very busy"}
        r.event("state", state="error", text="Claude is very busy", sub="")
        await t.page.click("#card button:has-text('Close')")
        r._page.end(1001)
        await until(lambda: not r.connected)
        await until(lambda: r.connected, 6)
        await asyncio.sleep(0.4)
        assert not await t.page.is_visible("#card")
        r.event("state", state="thinking", text="Thinking", sub="")
        r.event("state", state="error", text="Claude is very busy", sub="")
        await t.shows("#card h2", "Claude is very busy")


# ---------------------------------------------------------------- the signal goes away

async def test_an_old_picture_does_not_pass_for_a_live_one():
    async with on_the_way(FakeHub()) as (line, r, t):
        line.goes_quiet()
        started = time.monotonic()
        await t.shows("#now .step", "Weak signal", 12)
        assert time.monotonic() - started < 5.5


async def test_a_line_that_keeps_breaking_is_back_just_as_quickly():
    """Every break made the wait before the next try longer, up to twelve seconds, although each try had worked."""
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        for _ in range(6):
            await asyncio.sleep(0.2)
            r._page.end(1001)
            started = time.monotonic()
            await until(lambda: not r.connected)
            await until(lambda: r.connected, 12)
        assert time.monotonic() - started < 2.5


async def test_whoever_presses_stop_hears_that_it_has_not_arrived():
    hub = FakeHub()
    async with on_the_way(hub) as (line, r, t):
        # Written down by the page itself: when the way back is found quickly, it stands there for less time than Playwright takes between two looks.
        await t.page.evaluate("""() => { const box = document.getElementById("note"); window.said = [];
          new MutationObserver(() => box.hidden || window.said.push(box.textContent)).observe(box, { attributes: true, childList: true }) }""")
        line.goes_quiet()
        await t.page.click("#stop")
        await until(lambda: hub.all("stop"), 8)
        assert "It stops as soon as the connection is back" in await t.page.evaluate("window.said")
        await t.gone("#note", 2)


async def test_an_answer_that_got_lost_is_asked_for_again():
    hub = FakeHub()
    async with on_the_way(hub) as (line, r, t):
        ask(r, hub)
        await asyncio.sleep(1)
        line.goes_quiet()
        await t.page.click("#card .choices button:last-child")
        await asyncio.sleep(0.3)
        r._page.end(1001)
        await t.page.evaluate("dispatchEvent(new Event('online'))")
        await t.shows("#note", "Your answer did not reach the computer", 6)
        await asyncio.sleep(0.9)                                    # it is a new question, and its yes is not ready at once
        await t.page.click("#card .choices button:last-child")
        await until(lambda: hub.all("answer") == [("c1", True, False)], 3)


async def test_it_never_says_that_it_listens_when_nobody_does():
    """From Wi-Fi to mobile data in the middle of a sentence: a new line followed without a word, and the computer was deaf."""
    hub = FakeHub()
    async with on_the_way(hub, MAC, permissions=["microphone"]) as (line, r, t):
        await t.page.click("#talk")
        await until(lambda: hub.mic)
        line.goes_quiet()
        await t.page.evaluate("dispatchEvent(new Event('online'))")
        await t.shows("#note", "Please say it again", 6)
        await t.shows("#talk", "Tap to talk")


@pytest.fixture
async def core(running, monkeypatch):       # noqa: F811
    """The page with the real core behind it."""
    port = free_port()

    async def here(_):
        return {"origin": f"http://localhost:{port}", "owner": None, "published": False, "command": "", "problem": ""}

    monkeypatch.setattr(address, "find_address", here)
    monkeypatch.setattr(server, "PORT", port)
    monkeypatch.setattr(server.Remote.__init__, "__kwdefaults__", server.Remote.__init__.__kwdefaults__ | {"port": port})
    await running.remote_switch(True)
    async with browser("chrome") as b, tab(b, running.remote, PHONE, permissions=["microphone"]) as t:
        await t.pair()
        await t.page.click("#talk")
        await until(lambda: running.session.mic_on)
        yield running, t


async def test_when_the_recogniser_fails_the_page_stops_listening_too(core):
    app, t = core
    app._on_ears("trouble", {"code": "engine", "msg": "x"}, None)
    await t.shows("#talk", "แตะเพื่อพูด" if app.settings["language"] == "th" else "Tap to talk")


async def test_a_question_that_nobody_answers_can_be_gone_on_with(core):
    """After a minute the AI heard that they had said no, and the request ended with a green "Done"."""
    app, t = core
    app.remote.limits = dataclasses.replace(app.remote.limits, card_s=1)
    app.answers[:] = ['click 5 5 "Send"\nlook\n'] + ['done "sent"\n'] * 20
    await t.ask("send it for me now please")
    await t.shows("#card .choices")
    await until(lambda: app.session.task.told_end, 5)
    assert app.session.state == "error" and app.session.task.steps[-1].why == "no_answer"
    await t.shows("#card h2", tr(app.settings["language"], "no_answer"))


async def test_words_that_were_called_off_are_gone(core):
    """After Stop in the middle of a sentence they stood there as if they were still being said."""
    app, t = core
    app._on_ears("speech_start", {}, None)
    app._on_ears("partial", {"text": "open the"}, None)
    await t.shows(".you.live", "open the")
    await t.page.click("#stop")
    await t.gone(".you.live", 2)


async def test_no_minute_of_silence_when_they_said_stop_listening(core):
    app, t = core
    app._on_ears("final", {"text": "stop listening"}, None)
    await until(lambda: not app.session.mic_on)
    await asyncio.sleep(0.4)
    assert not await t.page.is_visible("#note")


# ---------------------------------------------------------------- the first minutes

async def test_another_tab_is_not_called_another_device():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        second = await t.page.context.new_page()
        await second.goto(r.origin)
        await t.shows("#cover h2", "Open in another tab")


async def test_pairing_in_the_app_from_the_home_screen_and_with_a_thai_keyboard():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.page.add_init_script(KEYBOARD + "Object.defineProperty(navigator, 'standalone', { get: () => true });")
        await t.open()
        await t.shows("#pairing p", "Scanning the QR code would open the browser")     # and this app would still not be paired
        await t.page.tap("#code")
        await t.page.evaluate("keyboard(335)")
        assert await t.page.evaluate(SEEN, "#code") and await t.page.evaluate(SEEN, "#pair") and (await t.page.locator("#code").bounding_box())["height"] == 64
        await t.page.locator("#code").press_sequentially("กดหฟ")
        await t.shows(".problem", "only English letters")
        await t.page.locator("#code").press_sequentially(r.new_code()["code"].lower())
        assert await t.words(".problem") == ""
        await t.page.keyboard.press("Enter")
        await until(lambda: r.connected)


async def test_every_word_fits_into_its_button_on_the_smallest_phone():
    async with on_a_phone(SMALL_PHONE, permissions=["microphone"]) as (r, hub, t):
        fits = """(what) => { const e = document.querySelector(what), o = document.createRange(); o.selectNodeContents(e);
          const a = o.getBoundingClientRect(), b = e.closest("button").getBoundingClientRect(); return a.top >= b.top + 2 && a.bottom <= b.bottom - 2 && a.height < 2 * parseFloat(getComputedStyle(e).fontSize) }"""
        await t.page.click("#talk")
        await t.shows("#talk", "Tap when finished")
        assert await t.page.evaluate(fits, "#talk b")
        await t.page.click("#talk")
        r.event("state", state="error", text="Claude is very busy", sub="")
        await t.shows("#card h2")
        assert await t.page.evaluate(fits, "#card .choices button:last-child")
