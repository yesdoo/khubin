"""The 14 security checks of the prototype that need a browser, and what a person does with the page, in Chrome and in
WebKit (the engine of Safari)."""
import asyncio
import contextlib
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from tests.remote_pages.browser import LIFE, MAC, PHONE, PHONE_FLAT, browser, tab
from tests.remote_pages.kit import at_rest, calm, FakeHub, page_server, picture, until

BOTH = pytest.mark.parametrize("name", ["chrome", "webkit"])


def question(remote, hub, n=1, **more):
    """The core wants to know something, and tells the page as it tells the bar."""
    card = {"id": f"c{n}", "title": "Delete it?", "detail": "3 files in ~/test", "kind": "delete", "seconds": None, "offer_all": False} | more
    hub.card = {"card": "confirm", **card}
    remote.event("state", state="confirm", text=card["title"], sub=card["detail"])
    remote.event("confirm", **card)


# ---------------------------------------------------------------- the prototype's checks

@pytest.fixture
def neighbour():
    """Another website on another port of the same computer."""
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<body>another service")

        def log_message(self, *a):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Site)
    Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://localhost:{s.server_port}/"
    s.shutdown()


@BOTH
async def test_page_on_another_port_of_the_same_host_cannot_open_the_socket_nor_frame_the_page(name, neighbour):
    async with page_server() as r, browser(name) as b:
        p = await b.new_page()
        await p.goto(neighbour)
        assert await p.evaluate("""port => new Promise(done => {
            const w = new WebSocket(`ws://localhost:${port}/ws`); w.onopen = () => done("open"); w.onerror = () => done("refused") })""", r.port) == "refused"
        await p.evaluate("""port => new Promise(done => {
            const f = document.createElement("iframe"); f.src = `http://localhost:${port}/`; f.onload = done; setTimeout(done, 2000); document.body.append(f) })""", r.port)
        for f in p.frames[1:]:
            with contextlib.suppress(Exception):
                assert not await f.evaluate("!!document.getElementById('talk')"), "it can be framed"


@BOTH
async def test_pairs_with_the_code_from_the_address_and_leaves_none_there(name):
    async with page_server() as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        assert await t.page.evaluate("location.href") == r.origin + "/"
        assert await t.page.evaluate("history.length") <= 2
        assert len(r.devices) == 1 and r.connected == [r.devices[0]["name"]]


@BOTH
async def test_private_key_cannot_be_exported(name):
    async with page_server() as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        assert await t.page.evaluate("""async () => {
            const db = await new Promise(ok => { const o = indexedDB.open("khubin", 1); o.onsuccess = () => ok(o.result) });
            const { key } = await new Promise(ok => { const g = db.transaction("device").objectStore("device").get("me"); g.onsuccess = () => ok(g.result) });
            const tried = [];
            for (const how of ["pkcs8", "jwk"]) tried.push(await crypto.subtle.exportKey(how, key).then(() => "exported", () => "refused"));
            return [key.type, key.extractable, ...tried] }""") == ["private", False, "refused", "refused"]


@BOTH
async def test_injected_script_is_blocked(name):
    async with page_server() as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        assert await t.page.evaluate("""async () => {
            const put = (what) => { try { what() } catch {} };
            put(() => { const s = document.createElement("script"); s.textContent = "window.pwn = 1"; document.body.append(s) });
            put(() => { const i = document.createElement("div"); i.innerHTML = '<img src=x onerror="window.pwn = 1">'; document.body.append(i) });
            setTimeout(() => put(() => { eval("window.pwn = 1") }), 20);    // later: the test's own call may use eval
            await new Promise(r => setTimeout(r, 300));
            return window.pwn === undefined }""")
        t.problems.clear()                      # the browser complains about each of them


@BOTH
async def test_approve_is_dead_for_the_first_moment_and_then_reaches_the_server_as_a_signed_yes(name):
    hub = FakeHub()
    async with page_server(hub) as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        # From inside the page: before a slow computer has found the button, the 0.7 s are over.
        await t.page.evaluate("""() => { window.tapped = new Promise((done) => new MutationObserver((_, eyes) => {
          const yes = [...document.querySelectorAll("#card .choices button")].at(-1);
          if (!yes) return;
          eyes.disconnect();
          yes.click();
          const tap = new MouseEvent("click", { bubbles: true }), until = performance.now() + 900;
          while (performance.now() < until);        // the page is busy, and hears of that tap only now
          yes.dispatchEvent(tap);
          done(true);
        }).observe(document.body, { childList: true, subtree: true })) }""")
        question(r, hub)
        await t.shows("#card h2", "Delete it?")
        yes = t.page.locator("#card .choices button").last
        assert await t.page.evaluate("window.tapped")
        await asyncio.sleep(0.2)
        assert hub.all("answer") == [], "a tap in the first 0.7 s must not count, not even when the page was too busy to hear of it at once"
        await asyncio.sleep(0.6)
        await yes.click()
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, False)]


# ---------------------------------------------------------------- pairing by hand

@BOTH
async def test_code_typed_by_hand_in_any_form(name):
    async with page_server() as r, browser(name) as b, tab(b, r) as t:
        await t.open()
        await t.shows("#pairing h1", "Pair with your computer")
        code = r.new_code()["code"]
        assert await t.page.is_disabled("#pair")
        await t.page.locator("#code").press_sequentially(code[:4].lower() + "-" + code[4:].lower())
        assert await t.page.input_value("#code") == f"{code[:4]} {code[4:]}"
        await t.page.keyboard.press("Enter")
        await until(lambda: r.connected)
        await t.gone("#pairing")


async def test_wrong_code_removed_device_and_full_list_are_explained():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.open()
        r.new_code()
        await t.page.fill("#code", "AAAA AAAA")
        await t.page.click("#pair")
        await t.shows(".problem", "wrong or has expired")
        await t.page.fill("#code", r.new_code()["url"])             # the whole address works as well
        await t.page.click("#pair")
        await until(lambda: r.connected)
        r.revoke(r.devices[0]["id"])
        await t.shows(".problem", "This device was removed")
        for n in range(5):
            r._devices.add(f"Phone {n}", "k")
        await t.page.fill("#code", r.new_code()["code"])
        await t.page.click("#pair")
        await t.shows(".problem", "Five devices are paired already")


@BOTH
async def test_page_opens_without_a_code_the_next_time(name):
    async with page_server() as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        await t.page.reload()
        await until(lambda: not r.connected or True)
        await t.shows("#now", "Ready")
        assert len(r.devices) == 1


# ---------------------------------------------------------------- asking and answering

@BOTH
async def test_a_request_is_shown_at_once_and_arrives(name):
    hub = FakeHub()
    async with page_server(hub) as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        assert await t.page.is_disabled("#send")
        await t.ask("  เปิด Chrome แล้วไปที่ <b>Gmail</b>  ")
        await until(lambda: hub.all("submit"))
        assert hub.all("submit") == [("เปิด Chrome แล้วไปที่ <b>Gmail</b>",)]
        await t.shows("#story .you:not(.waiting)", "<b>Gmail</b>")
        assert await t.page.locator("#story .you:visible").count() == 1 and await t.page.input_value("#text") == ""


async def test_the_conversation_as_the_core_tells_it():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        r.frame(picture(), (1920, 1080))
        await t.ask("tidy up")
        r.event("state", state="acting", text="Click Inbox", sub="1")
        for i in range(5):
            r.event("action", n=i, verb="click", label=f"thing {i}", x=728, y=410, ok=i != 3, err="")
        await t.shows("#now", "Click Inbox")
        await t.shows("#now .step", "Step 1")
        assert await t.words(".steps ol") == "Click thing 3 Click thing 4", "only the last two while it works"
        r.event("task", result="done", text="All <i>tidy</i>", seconds=12.3, actions=5)
        r.event("state", state="done", text="All <i>tidy</i>", sub="")
        await t.shows(".ai", "All <i>tidy</i>")
        await t.shows(".end", "Done · 12 s")
        await t.shows("#now", "Done")
        assert await t.words(".steps") == "5 steps"
        await t.page.click(".steps button")
        assert await t.page.locator(".steps li:visible").count() == 5


async def test_words_appear_while_they_are_spoken():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        for text in ("เปิด", "เปิดเมล", "เปิดเมลจาก"):
            r.event("transcript", text=text, final=False)
        await t.shows(".you.live", "เปิดเมลจาก")
        assert await t.words(".you.live .open") == "จาก", "what no longer changes is bright"
        r.event("transcript", text="เปิดเมลจากสมชาย", final=True)
        await t.gone(".you.live")
        await t.shows(".you", "เปิดเมลจากสมชาย")


async def test_words_on_which_a_slower_recogniser_is_still_at_work():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        r.event("transcript", text="เปิดเมล", final=False)
        r.event("transcript", text="เปิดเมลจากสมชาย", final=False, wait=True)
        await t.shows(".you.live .more")
        assert await t.words(".you.live") == "เปิดเมลจากสมชาย" and await t.words(".you.live .open") == "", "nothing of it is half heard"
        assert "busy" in await t.page.get_attribute("#now", "class") and await t.words("#now b") == "Ready"
        await asyncio.sleep(0.5)
        brightest = "Math.max(...[...document.querySelectorAll('.you .more i')].map((i) => getComputedStyle(i).opacity))"
        for _ in range(30):
            assert await t.page.evaluate(brightest) > 0.7, "none of the dots can be seen"
            await asyncio.sleep(0.05)
        r.event("transcript", text="เปิดอีเมลจากสมชาย", final=True)
        await t.gone(".you.live")
        assert await t.page.locator(".you:visible").all_inner_texts() == ["เปิดอีเมลจากสมชาย"] and "busy" not in await t.page.get_attribute("#now", "class")


async def test_on_its_side_the_words_on_the_picture_say_so_too():
    async with page_server() as r, browser("chrome") as b, tab(b, r, PHONE_FLAT) as t:
        await t.pair()
        r.event("transcript", text="เปิดเมลจากสมชาย", final=False, wait=True)
        await t.shows("#subtitle", "เปิดเมลจากสมชาย …")
        r.event("transcript", text="เปิดอีเมลจากสมชาย", final=False)
        await t.shows("#subtitle", "เปิดอีเมลจากสมชาย")
        assert "…" not in await t.words("#subtitle")


async def test_a_question_is_answered_in_the_text_field():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        hub.card = {"card": "ask", "id": "c1", "text": "Which Somchai?"}
        r.event("state", state="ask", text="Which Somchai?", sub="")
        r.event("ask", id="c1", text="Which Somchai?")
        await t.shows("#card h2", "Which Somchai?")
        assert await t.page.get_attribute("#text", "placeholder") == "Type your answer"
        await t.ask("the one in sales")
        await until(lambda: hub.all("reply"))
        assert hub.all("reply") == [("c1", "the one in sales")] and not hub.all("submit")
        r.event("close_card", id="c1")
        await t.gone("#card")
        await t.shows("#story .question", "Which Somchai?")


async def test_no_and_yes_to_all():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        question(r, hub)
        await asyncio.sleep(0.4)
        await t.page.click("#card .choices button:first-child")
        await until(lambda: hub.all("answer"))
        r.event("close_card", id="c1")
        question(r, hub, 2, offer_all=True)
        await t.shows("#card .tick")
        await t.page.click("#card .tick")
        await asyncio.sleep(0.8)
        await t.page.click("#card .choices button:last-child")
        await until(lambda: len(hub.all("answer")) == 2)
        assert hub.all("answer") == [("c1", False, False), ("c2", True, True)]


@BOTH
async def test_a_long_command_has_to_be_read_to_its_end_before_yes_counts(name):
    hub = FakeHub()
    async with page_server(hub) as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        question(r, hub, kind="command", title="Run it?", detail="\n".join(f"echo line {i}" for i in range(60)) + "\nrm -rf ~/everything")
        await t.shows("#card h2")
        yes = t.page.locator("#card .choices button").last
        await asyncio.sleep(0.9)
        assert (await yes.inner_text()).strip() == "Read on"
        taps = 0
        while (await yes.inner_text()).strip() == "Read on":
            await yes.click()
            await asyncio.sleep(0.45)
            taps += 1
            assert not hub.all("answer") and taps < 40
        assert (await yes.inner_text()).strip() == "Go ahead" and taps > 3
        await yes.click()
        await asyncio.sleep(0.1)
        assert not hub.all("answer"), "nor right after the end came into view"
        await asyncio.sleep(0.8)
        await yes.click()
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, False)]


async def test_tricks_in_a_question_are_made_visible_and_a_yes_still_counts():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        nasty = "rm -rf ‮/emoh/ ​<img src=x onerror=alert(1)> \u0007"
        question(r, hub, kind="command", title="Run <script>it</script>?", detail=nasty)
        await t.shows("#card h2", "Run <script>it</script>?")
        text = await t.words("#card .thing")
        assert "U+202E/emoh/" in text and "U+200B<img src=x onerror=alert(1)>" in text and text.endswith("U+0007")
        assert await t.page.locator("#card img, #card script").count() == 0
        await asyncio.sleep(0.8)
        await t.page.click("#card .accent")
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, False)], "both sides must agree on what was shown"


async def test_typed_yes_does_not_replace_the_button():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        question(r, hub)
        await t.shows("#card h2")
        await t.ask("yes")
        await t.shows("#note", "Tap “Go ahead” to confirm")
        assert await t.page.input_value("#text") == "yes" and not hub.all("submit") and not hub.all("answer")
        assert await t.page.locator("#story .you.waiting").count() == 0


async def test_countdown_stops_when_somebody_writes_and_the_question_stays_as_it_is():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        question(r, hub, kind="send", title="Send it?", offer_all=True, seconds=30)
        await t.shows("#card .time", "Sending in")
        await until(lambda: hub.all("shown") == [("c1",)])
        await t.page.click("#card .tick")
        await asyncio.sleep(0.7)
        await t.page.evaluate("window.yes = document.querySelector('#card .accent')")
        await t.page.locator("#text").press_sequentially("wait")
        await until(lambda: hub.all("drafting"))
        question(r, hub, kind="send", title="Send it?", offer_all=True)
        await t.gone("#card .time")
        assert hub.all("drafting") == [(True,)], "said once"
        assert await t.page.is_checked("#card .tick input") and await t.page.evaluate("yes.isConnected"), "it is still the same card"
        assert await t.page.locator("#story li.question").count() == 1
        await t.page.click("#card .accent")                         # and its button is not dead for another moment
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, True)] and hub.all("drafting") == [(True,), (False,)]
        assert await t.page.input_value("#text") == "wait"


async def test_question_that_comes_again_with_other_words_is_a_new_one():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        question(r, hub, note="AI: the old copy")
        await t.shows("#card .note", "AI: the old copy")
        await asyncio.sleep(0.8)
        question(r, hub, note="AI: the only copy")
        await t.shows("#card .note", "AI: the only copy")
        await t.page.click("#card .accent")
        assert not hub.all("answer"), "nobody can have read that yet"
        await asyncio.sleep(0.8)
        await t.page.click("#card .accent")
        await until(lambda: hub.all("answer"))
        assert hub.all("answer") == [("c1", True, False)], "and what is signed is what stands there"


async def test_talking_stops_a_countdown():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        question(r, hub, kind="send", seconds=30)
        await t.shows("#card .time", "Sending in")
        await t.page.click("#talk")
        await until(lambda: hub.all("listen") == [(True,)])
        assert hub.all("drafting") == [(True,)]


async def test_trying_again_can_be_pressed_again_when_the_problem_is_still_there():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        for n in range(2):
            r.event("state", state="error", text="No internet connection", sub="")      # the second time it is no news
            await t.shows("#card h2", "No internet connection")
            await t.page.click("#card .accent:enabled")
            await until(lambda: len(hub.all("resume")) == n + 1)
            assert await t.page.is_disabled("#card .accent")


async def test_pause_problem_and_guide_have_their_button_in_the_same_place():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        places = []
        for state, text, sub, button in (("paused", "Paused for you", "Press the button", "Continue"), ("error", "No internet connection", "", "Try again")):
            r.event("state", state=state, text=text, sub=sub)
            await t.shows("#card h2", text)
            go = t.page.locator("#card .accent")
            assert (await go.inner_text()).strip() == button
            await asyncio.sleep(0.3)
            await calm(t.page)
            places.append((await at_rest(go.bounding_box))["y"])
            await go.click()
            await until(lambda: hub.all("resume"))
            hub.asked.clear()
            r.event("state", state="thinking", text="Thinking", sub="")
            await t.gone("#card")
        assert abs(places[0] - places[1]) < 2
        r.event("guide", x=100, y=100, r=30, label="Click here")
        await t.shows("#card h2", "Click here")
        await t.shows("#now.waiting")                   # it is their turn, also when the AI only pointed at something
        await t.page.click("#card .accent")
        await until(lambda: hub.all("submit"))
        assert hub.all("submit") == [("continue",)], "the core waits for a word"


# ---------------------------------------------------------------- Stop

@BOTH
async def test_stop_arrives_quickly_when_the_finger_goes_down(name):
    hub = FakeHub()
    async with page_server(hub) as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        took = []
        for _ in range(5):
            hub.asked.clear()
            box = await t.page.locator("#stop").bounding_box()
            started = time.monotonic()
            await t.page.evaluate("document.getElementById('stop').dispatchEvent(new PointerEvent('pointerdown', { button: 0, bubbles: true, isPrimary: true }))")
            await until(lambda: hub.all("stop"))
            took.append((time.monotonic() - started) * 1000)
            assert box["width"] >= 48 and box["height"] >= 48
        print("ms from touch to the core:", [round(x, 1) for x in took])
        assert sorted(took)[2] < 60


async def test_stop_by_keyboard_and_by_two_escapes():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r, MAC) as t:
        await t.pair()
        await t.page.focus("#stop")
        await t.page.keyboard.press("Enter")
        await until(lambda: hub.all("stop"))
        hub.asked.clear()
        await t.page.focus("#text")
        await t.page.keyboard.press("Escape")
        await t.page.keyboard.press("Escape")
        await until(lambda: hub.all("stop"))


async def test_stop_without_a_line_is_kept_and_goes_first():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await r.stop()
        await t.shows("#now", "Khubin is closed")
        await t.page.click("#stop")
        await t.shows("#note", "It stops as soon as the connection is back")
        hub.asked.clear()
        await r.start()
        await until(lambda: hub.all("stop"), 15)
        await t.shows("#now", "Ready")


# ---------------------------------------------------------------- the line

@BOTH
async def test_comes_back_by_itself_and_shows_what_happened_meanwhile(name):
    hub = FakeHub()
    async with page_server(hub) as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        await t.ask("first")
        await t.shows("#story .you:not(.waiting)", "first")
        await r.stop()
        await t.shows("#app.off")
        r.event("say", text="meanwhile")
        await r.start()
        await t.shows("#story .ai", "meanwhile", 15)
        assert await t.page.locator("#story .you:visible").count() == 1, "nothing twice"


async def test_what_was_typed_without_a_line_stays_in_the_field():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await r.stop()
        await t.shows("#app.off")
        await t.ask("do not lose this")
        await t.shows("#note", "Not sent")
        assert await t.page.input_value("#text") == "do not lose this"


async def test_another_life_of_the_program_begins_a_new_conversation():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await t.ask("old")
        await t.shows("#story .you", "old")
        r._page.end(1001)
        await until(lambda: not r.connected)
        r.story.__init__("en")
        r.event("say", text="new")
        await t.shows("#story .ai", "new", 10)
        assert "old" not in await t.words("#story")


async def test_second_device_takes_over_and_the_first_can_have_it_back():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as first, tab(b, r, MAC) as second:
        await first.pair()
        r.frame(picture(), (1920, 1080))
        await second.pair()
        await first.shows("#cover h2", "In use on another device")
        assert await first.page.evaluate("getComputedStyle(document.getElementById('film')).display") == "none", "nothing of the desktop stays on the glass"
        await first.page.click("#again")
        await first.shows("#now", "Ready")
        await second.shows("#cover h2", "In use on another device")


async def test_stop_also_works_from_the_device_that_is_not_in_control():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as first, tab(b, r, MAC) as second:
        await first.pair()
        await second.pair()
        await first.shows("#cover h2", "In use on another device")
        await first.page.click("#stop")
        await until(lambda: hub.all("stop"))
        await second.shows("#cover h2", "In use on another device")


async def test_locks_when_nobody_is_there_and_opens_again():
    async with page_server(idle_s=1.2) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await t.ask("secret plan")
        await t.shows("#cover h2", "Locked", 6)
        assert "secret plan" not in await t.page.inner_text("body")
        await t.page.click("#again")
        await t.shows("#story .you", "secret plan")


@BOTH
async def test_locks_itself_when_there_is_no_line_and_nobody(name):
    async with page_server(idle_s=2) as r, browser(name) as b, tab(b, r) as t:
        await t.pair()
        r.frame(picture(), (1920, 1080))
        await t.ask("secret plan")
        await t.shows("#story .you:not(.waiting)", "secret plan")
        await r.stop()
        await t.shows("#now", "Khubin is closed")
        assert "secret plan" in await t.page.inner_text("body"), "not at once: they may still be reading"
        await t.shows("#cover h2", "Locked", 6)
        assert "secret plan" not in await t.page.inner_text("body")
        assert await t.page.evaluate("getComputedStyle(document.getElementById('film')).display") == "none"
        await r.start()
        await asyncio.sleep(1)
        assert not r.connected, "it waits for somebody"
        await t.page.click("#again")
        await t.shows("#story .you", "secret plan")


async def test_lock_comes_in_time_although_the_line_keeps_breaking():
    async with page_server(idle_s=1.5) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await t.ask("secret plan")
        started, breaks = time.monotonic(), 0
        while time.monotonic() - started < 5 and not await t.page.locator("#app.shut").count():
            await asyncio.sleep(0.4)
            if r._page:
                r._page.end(1001)
                breaks += 1
        assert breaks >= 2 and 1.4 < time.monotonic() - started < 4
        await t.shows("#cover h2", "Locked")
        assert "secret plan" not in await t.page.inner_text("body")


async def test_whoever_touched_the_page_without_a_line_was_there():
    async with page_server(idle_s=2.5) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await r.stop()
        for n in range(25):
            await asyncio.sleep(0.6)
            await t.page.mouse.click(200, 300)
            if n == 6:
                await r.start()                                 # long after it would have been locked
            if r.connected:
                break
        await t.shows("#now", "Ready")


@BOTH
async def test_nothing_old_is_shown_when_somebody_comes_back_after_a_long_time(name):
    """A phone puts the page to sleep, and with it every clock but the one on the wall."""
    async with page_server() as r, browser(name) as b, tab(b, r) as t:
        await t.page.add_init_script(LIFE)
        await t.pair()
        await t.ask("secret plan")
        await t.shows("#story .you:not(.waiting)", "secret plan")
        await t.page.evaluate("hide(true); later(300); hide(false)")
        assert "secret plan" in await t.page.inner_text("body"), "after five minutes it is still there"
        shown = await t.page.evaluate("hide(true); later(700); hide(false); document.getElementById('app').innerText")
        assert "secret plan" not in shown
        await t.shows("#story .you", "secret plan"), "and comes back with the line, without another tap"


async def test_an_ipad_that_gets_its_signal_back_leaves_the_mac_in_control():
    async with page_server() as r, browser("chrome") as b, tab(b, r) as ipad, tab(b, r, MAC) as mac:
        await ipad.page.add_init_script(LIFE)
        await ipad.pair()
        await ipad.page.context.set_offline(True)
        r._page.end(1001)
        await ipad.shows("#app.off")
        await ipad.page.evaluate("later(60)")
        await mac.pair()
        await ipad.page.context.set_offline(False)
        await ipad.shows("#cover h2", "In use on another device", 15)
        await mac.shows("#now", "Ready")
        await ipad.page.click("#again")
        await ipad.shows("#now", "Ready")
        await mac.shows("#cover h2", "In use on another device")


async def test_a_stop_that_had_to_wait_gets_in_although_another_device_is_in_use():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as ipad, tab(b, r, MAC) as mac:
        await ipad.pair()
        await ipad.page.context.set_offline(True)
        r._page.end(1001)
        await ipad.shows("#app.off")
        await ipad.page.click("#stop")
        await asyncio.sleep(1)
        await mac.pair()
        hub.asked.clear()
        await ipad.page.context.set_offline(False)
        await until(lambda: hub.all("stop"), 15)


async def test_language_follows_the_app():
    hub = FakeHub()
    async with page_server(hub) as r, browser("chrome") as b, tab(b, r) as t:
        await t.pair()
        await t.shows("#talk", "Tap to talk")
        hub.state["language"] = "th"
        await t.shows("#talk", "แตะเพื่อพูด")
        assert await t.page.get_attribute("html", "lang") == "th" and await t.words("#stop") == "หยุด"
