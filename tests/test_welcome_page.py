"""The page of the first five minutes in a browser without a window: a person goes through it on a Mac and on Windows.

The logic is the real one (core/first_run.py). The system is played: permissions come when they are asked for.
KHUBIN_PICTURES=/some/folder keeps a picture of every page.
"""
import asyncio
import dataclasses
import json
import os
import re

import pytest

from khubin.core.first_run import AGREED, LINUX, MAC, WINDOWS, Facts, First
from khubin.core.first_words import WAYS
from khubin.ui.words import words

from .ui.pages import InChrome, chrome

PICTURES = os.environ.get("KHUBIN_PICTURES")
PAPER = {"background": "#FBF8F1", "text": "#23201A", "accent": "#B4532A"}         # the light set of colours in the settings
SIGN_IN = {"fetching": -1, "ai_says": "Your browser is open. Allow Khubin there, then come back", "address": "https://auth.example.com/authorize?" + "x" * 300}


class Played(InChrome):
    """The host, as far as the page sees it. does: how the system answers to an order."""

    def __init__(self, browser, first, facts, does):
        super().__init__(browser)
        self.first, self.facts, self.does, self.orders, self.only = first, facts, does, [], "ai" if first.done else ""

    async def opened(self, size=(900, 680), theme=None):
        await self.start("welcome")
        await self.page.set_viewport_size({"width": size[0], "height": size[1]})
        self.send("words", words=words(self.first.language), language=self.first.language)
        self.send("theme", **(theme or {}))
        self.tell()
        await self.until("document.querySelector('#card h1')")
        return self

    def tell(self, **facts):
        self.facts = dataclasses.replace(self.facts, **facts)
        self.send("welcome", **self.first.view(self.facts, self.only))

    def _said(self, text):
        super()._said(text)
        m = json.loads(text)
        p = m["p"]
        if m["e"] != "welcome":
            return
        if p["do"] == "try":
            if move := self.first.tried(p["value"], self.facts):
                self.send("scroll", **move)
            return
        for what, which in self.first.press(p["do"], self.facts, p["value"], self.only):
            order = f"{what} {json.loads(which)['way']}" if what == "connect" else f"{what} {which}"
            self.orders.append((what, which))
            self.facts = dataclasses.replace(self.facts, **self.does.get(order, {}))
        self.tell()

    async def rest(self):
        """The page has done what it was told, and nothing moves any more."""
        await asyncio.sleep(0.05)
        await self.js("true")
        await self.until("document.getAnimations().every((a) => a.playState !== 'running' || a.effect.getComputedTiming().iterations === Infinity)")


@pytest.fixture
async def browser():
    async with chrome() as b:
        yield b


@pytest.fixture
async def play(browser):
    all_ = []

    async def make(*a, size=(900, 680), theme=None):
        all_.append(p := Played(browser, *a))
        return await p.opened(size, theme)
    yield make
    for p in all_:
        log = [x for x in p.log if not x.startswith("[DOM]")]       # advice for web sites about password fields
        assert not p.got("problem") and not log, (p.got("problem"), log)
        await p.stop()


async def fits(played, name):
    """Nothing is cut off, and there is always a way on."""
    await played.rest()
    wide = await played.js("""[...document.querySelectorAll("body *")].filter((e) => !e.closest("svg") && e.scrollWidth > e.clientWidth + 1
        && getComputedStyle(e).display !== "inline" && !e.matches("input, .meter")).map((e) => e.className + ": " + e.textContent.slice(0, 60))""")
    assert not wide, (name, wide)
    assert await played.js("[...document.querySelectorAll('#foot button, .wish, .ways button')].filter((b) => b.getClientRects().length).length"), name
    if PICTURES:
        await played.page.screenshot(path=f"{PICTURES}/{name}.png")


JOURNEYS = {
    "mac": (Facts(system=MAC, version=(27, 3), screen="no", control="none", mic="unasked", ears="fetching", share=0.0, hotkey=("ctrl", "super", "j")),
            {"connect chatgpt": SIGN_IN, "ask screen": {"screen": "asking", "share": 0.62}, "ask control": {"control": "some"}, "ask mic": {"mic": "yes"}},
            ["hello", "try", "ai", "ai_wait", "see", "see_again", "show", "control_273", "control_some", "do", "voice_wait", "voice_mac", "voice_try", "ready"]),
    "windows": (Facts(system=WINDOWS, mic="unasked", ears="fetching", share=0.0, hotkey=("super", "j")),
                {"connect claude": {"ai": True, "ai_name": "Anthropic"}, "ask mic": {"mic": "yes"}},
                ["hello", "try", "ai", "ai_key", "show", "do", "voice_wait", "voice_other", "voice_try", "ready"]),
    "linux": (Facts(system=LINUX, mic="missing", hotkey=("super", "j")), {}, ["hello", "try", "ai", "ready"]),
}


@pytest.mark.parametrize("language", ["th", "en"])
@pytest.mark.parametrize("system", list(JOURNEYS))
async def test_a_person_goes_through_it(play, system, language):
    facts, does, expected = JOURNEYS[system]
    first = First(language, ways=WAYS)
    played = await play(first, facts, does)
    page, seen = played.page, []
    for _ in range(20):
        step = first.now(played.facts)
        if not step:
            break
        which = first._which(step, played.facts)
        seen.append(which)
        await fits(played, f"{system}-{language}-{len(seen):02}-{which}")
        if step == "try":
            await page.keyboard.type("เลื่อนลง" if language == "th" else "scroll down")
            await page.keyboard.press("Enter")
            await played.until("document.querySelector('.examples').scrollTop > 40")
            await page.click("#foot .accent")
        elif which == "ai":
            await page.click({"mac": ".ways .best", "windows": ".ways button:has-text('Claude')", "linux": "#foot .quiet"}[system])
        elif which == "ai_wait":                        # they allow it in the browser
            assert await page.is_visible("#foot button") and not await page.locator("#foot .accent").count()
            played.tell(fetching=None, ai_says="", address="", ai=True, ai_name="OpenAI")
        elif which == "ai_key":
            await page.click("#foot .accent")
            assert played.orders[-1] == ("page", "https://platform.claude.com/keys/api-keys")
            await page.click(".wish input")
            await page.keyboard.type("sk-123")
            await page.click(f"#foot .accent:has-text('{'ยอมรับและเชื่อมต่อ' if language == 'th' else 'Agree and connect'}')")
        elif step in ("show", "do"):
            await page.click("button.wish")
            await page.wait_for_selector(".wish .busy")
            first.ended("done")
            played.tell()
        elif which == "see_again":                      # the person answers macOS, and the host notices it by itself
            played.tell(screen="yes")
        elif which == "control_some":
            played.tell(control="all")
        elif which == "voice_wait":                     # they wait for it instead of going on
            played.tell(share=0.93)
            await played.until("document.querySelector('.loading').textContent.includes('93%')")
            played.tell(ears="here", share=1.0)
        elif which == "voice_try":
            first.heard()
            played.tell()
        else:
            await page.click("#foot .accent")
        await played.rest()
    assert seen == expected and first.done, seen
    assert system == "linux" or ("fetch", "ears") in played.orders and played.orders.index(("fetch", "ears")) == 0


@pytest.mark.parametrize("theme", [None, PAPER], ids=["dark", "light"])
@pytest.mark.parametrize("language", ["th", "en"])
async def test_the_rare_pages_and_a_small_window(play, language, theme):
    pages = [("see", Facts(system=MAC, version=(26, 7), screen="no", ai=True)), ("control", Facts(system=MAC, version=(27, 2), control="none", ai=True)),
             ("control", Facts(system=MAC, version=(27, 3), control="none", ai=True)), ("voice", Facts(system=MAC, mic="no")), ("voice", Facts(system=WINDOWS, mic="no")),
             ("voice", Facts(system=WINDOWS, ears="failed", ears_why="no_room")), ("voice", Facts(system=WINDOWS, ears="off", ai_name="Anthropic")),
             ("ai", Facts(system=WINDOWS, fetching=0.4)), ("ai", Facts(system=WINDOWS, **SIGN_IN)), ("move", Facts(system=MAC, version=(27, 3), away=True)),
             ("ai", Facts(consent="Anthropic เก็บภาพหน้าจอไว้อย่างน้อย 30 วัน" if language == "th" else "Anthropic keeps the pictures for at least 30 days", ai_name="Anthropic")),
             ("report", Facts(report="Khubin 1.0.0\nUbuntu 24.04, x86_64\n" + "\n".join(f"12:00:{n:02} driver ready" for n in range(40)))),
             ("report", Facts()), ("ready", Facts(system=MAC, ai=True, control="none", mic="no", hotkey=("ctrl", "super", "j")))]
    first = First(language, AGREED, ways=WAYS)
    look = "light" if theme else "dark"
    played = await play(first, pages[0][1], {}, size=(560, 460), theme=theme)
    for i, (step, facts) in enumerate(pages):
        played.only, played.facts = step, facts
        played.tell()
        await fits(played, f"rare-{look}-{language}-{i:02}-{step}")
    played.only = "ai"
    for way in ("", *(w.id for w in WAYS if w.own_page)):
        first.way = way
        wrong = ("คีย์นี้ใช้ไม่ได้ ลองคัดลอกใหม่", "This key does not work. Copy it again")[language == "en"] if way == "claude" else ""
        played.facts = Facts(system=WINDOWS, trouble=wrong, offers=(("http://127.0.0.1:11434", "Ollama", "qwen3-vl:8b"),), choices=("a-model", "another-model") if way == "other" else ())
        played.tell()
        await fits(played, f"ways-{look}-{language}-{way or 'all'}")
        if not way:
            before = await played.page.locator(".ways button b").count()
            await played.page.click(".ways .rest")
            await fits(played, f"ways-{look}-{language}-more")
            assert await played.page.locator(".ways button b").count() == len(WAYS) > before


async def test_a_key_is_hidden_and_the_button_changes_with_it(play):
    played = await play(First("en", AGREED, ["try"], ways=WAYS, way="gemini"), JOURNEYS["windows"][0], {})
    page = played.page
    assert await page.get_attribute(".wish input", "type") == "password"
    assert await page.inner_text("#foot .accent") == "Open the page for keys"
    await page.keyboard.type("AQ.x")
    assert await page.inner_text("#foot .accent") == "Agree and connect"
    await page.keyboard.press("Enter")
    await played.heard("welcome")
    assert played.orders == [("agree", "gemini"), ("connect", '{"way": "gemini", "key": "AQ.x"}')]
    played.tell(trouble="Google does not know this key")
    await page.wait_for_selector(".trouble")
    await played.until("document.querySelector('#foot .accent').textContent === 'Agree and connect'")          # a moment after the card, when the field has the keyboard
    assert await page.input_value(".wish input") == "AQ.x", "one letter was missing, perhaps"
    await page.click("#foot .quiet")
    await page.wait_for_selector(".ways")
    assert played.orders[-1] == ("cancel", "")
    await page.click(".ways button:has-text('Gemini')")
    await page.wait_for_selector(".wish input")
    assert await page.input_value(".wish input") == "", "whoever goes back has given it up"


async def test_another_service_needs_an_address_and_offers_its_models(play):
    played = await play(First("en", AGREED, ["try"], ways=WAYS, way="other"), JOURNEYS["windows"][0], {})
    page = played.page
    boxes = page.locator(".wish input")
    assert [await boxes.nth(i).get_attribute("type") for i in range(3)] == ["text", "password", "text"]
    assert not await page.locator("#foot .accent").count()
    await played.until("document.activeElement.matches('.wish input')")
    await page.keyboard.type("https://x.example/v1")
    await boxes.nth(1).fill("sk-9")
    await page.click("#foot .accent")
    await played.rest()
    assert json.loads(played.orders[-1][1]) == {"way": "other", "address": "https://x.example/v1", "key": "sk-9", "model": ""}
    played.tell(fetching=-1, ai_says="Connecting")
    await page.wait_for_selector(".loading")
    played.tell(fetching=None, choices=("small", "large"))
    await page.click(".few button:has-text('large')")
    await played.rest()
    assert json.loads(played.orders[-1][1]) == {"way": "other", "address": "https://x.example/v1", "key": "sk-9", "model": "large"}, "nothing has to be typed twice"


@pytest.mark.parametrize("theme,scheme", [(None, "dark"), (PAPER, "light")])
async def test_a_refused_key_of_another_service_is_all_that_has_to_be_typed_again(play, theme, scheme):
    facts = dataclasses.replace(JOURNEYS["windows"][0], trouble="This key is not accepted", other={"address": "https://x.example/v1", "model": "large"})
    played = await play(First("en", AGREED, done=True, ways=WAYS, way="other"), facts, {}, theme=theme)
    await played.until("document.activeElement.matches('.wish input[type=password]')")
    assert await played.js("getComputedStyle(document.activeElement).colorScheme") == scheme, "Edge draws an eye in there, and black on black nobody finds it"
    await played.page.keyboard.type("sk-9")
    await played.page.keyboard.press("Enter")
    await played.heard("welcome")
    assert json.loads(played.orders[-1][1]) == {"way": "other", "address": "https://x.example/v1", "key": "sk-9", "model": "large"}


async def test_without_a_browser_there_is_an_address_and_a_field(play):
    played = await play(First("en", AGREED, ["try"], ways=WAYS), dataclasses.replace(JOURNEYS["windows"][0], **SIGN_IN), {})
    page = played.page
    assert not await page.is_visible(".browser")
    await page.click(".link:has-text('No browser?')")
    assert await page.inner_text(".browser code") == SIGN_IN["address"]
    await page.click(".browser .copyable button")
    assert (await played.heard("copy"))["text"] == SIGN_IN["address"]
    await page.fill(".browser input", "http://127.0.0.1:5/auth/callback?code=1&state=2")
    played.tell(ai_says="Still waiting")
    await played.until("document.querySelector('.loading').textContent.includes('Still waiting')")
    assert await page.input_value(".browser input"), "news about the progress takes nothing away"
    await page.press(".browser input", "Enter")
    await played.heard("welcome")
    assert played.orders == [("paste", "http://127.0.0.1:5/auth/callback?code=1&state=2")]


async def test_the_language_changes_at_once_and_a_field_is_not_taken_away(play):
    first = First("en", AGREED)
    played = await play(first, JOURNEYS["windows"][0], {})
    page = played.page
    await page.fill(".wish input", "scroll do")
    played.tell(share=0.5)
    await played.rest()
    assert await page.input_value(".wish input") == "scroll do"
    await page.click("text=ไทย")
    await played.until("document.documentElement.lang === 'th'")
    assert re.search("[ก-ฮ]", await page.inner_text("#card h1")) and first.language == "th"
    assert played.orders == [("language", "th")]
