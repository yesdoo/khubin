"""From the first start to the first finished request, and the AI in the settings: the real core (app, session, turn, guard, mind, the ways to an AI)
and the real ui with its pages in Chrome. The driver, the ears and the services are played. A person who knows nothing goes through it.

KHUBIN_PICTURES=/some/folder keeps pictures of the settings.
"""
import asyncio
import json
import os
import re
from dataclasses import replace

import pytest

from khubin import host
from khubin.core import app as A
from khubin.core import ways, welcome
from khubin.core.first_words import WORDS
from khubin.core.ways import openai_key, openai_protocol
from tests.pace import SLOW
from tests.ui.desktop import Desktop
from tests.ui.pages import chrome
from tests.ways import fake_claude
from tests.ways.test_whole import Driver, Services

PICTURES = os.environ.get("KHUBIN_PICTURES")
SHOWS = 'circle 700 300 20 "Volume"\ndone "Here it is."\n'


class Computer(Driver):
    """The driver of a computer that has to be asked first, or of one that allows everything."""

    def __init__(self, screen=True, control=True):
        super().__init__()
        self.allowed, self.why, self.asked = {"screen": screen, "control": control}, {}, []

    async def call(self, method, data=None, **k):
        if method == "allowed":
            return {**self.allowed, "why": dict(self.why)}
        if method == "allow":
            self.asked.append(k["what"])
            return {}
        return await super().call(method, data, **k)


class Newcomer:
    def __init__(self, desktop, monkeypatch, computer, mics=()):
        self.fetched, self.pages, self.d = [], [], desktop
        monkeypatch.setattr(A.Models, "fetch", lambda _m, ears=True: self.fetched.append(ears))
        monkeypatch.setattr(host, "open_page", self.pages.append)
        self.app = app = A.App()
        app.models.state, app.models.share = "off", 0.0         # whatever lies on this computer
        app.ready.set()
        app.mics = list(mics)
        self.s, self.driver = app.session, computer
        app.driver = self.s.driver = computer
        app.welcome._rights._driver = lambda method, **p: computer.call(method, **p)
        app.restart = self.restart
        self.restarted = []
        ui = type("Ui", (), {"cast": lambda _s, event, data=None, /, **p: desktop.cast(event, **p) or True, "name": "ui"})()
        app.ui = self.s.ui = ui
        heard, core = app._on_ui, desktop.core
        event = core.event
        core.event = lambda name, data=None, /, **p: (event(name, data, **p), heard(name, p, None))[0]
        app._tell_ui_everything()

    async def restart(self, name):
        self.restarted.append(name)

    @property
    def start(self):
        """The page of the first start, None while there is none."""
        p = self.d.app.start.page
        return p.view.page if p and self.d.app.start.host.shown else None

    @property
    def settings(self):
        return self.d.app.panel.page.view.page

    async def title(self, words, seconds=10):
        async def there():
            try:
                return self.start and re.search(words, await self.start.inner_text("#card h1", timeout=500))
            except Exception:                           # the page is only just coming, or going
                return False
        last = asyncio.get_running_loop().time() + seconds
        while not await there():
            assert asyncio.get_running_loop().time() < last, (words, self.start and await self.start.inner_text("body"), self.d.problems)
            await asyncio.sleep(0.03)

    async def press(self, words):
        await self.start.click(f"button:has-text('{words}')")

    async def leaves(self):
        self.s.stop()
        self.app.welcome.stop()
        for t in list(self.app._chores):
            t.cancel()
        await self.app.mind.close()
        await ways.close()


@pytest.fixture
async def services(monkeypatch):
    s = Services(monkeypatch)
    yield s
    for close in s.closing:
        await close()


@pytest.fixture
async def newcomer(home, monkeypatch):
    """newcomer(computer): somebody who starts Khubin there for the first time."""
    (home / "config/settings.json").unlink()
    monkeypatch.setattr(welcome, "LOOK", 0.05)
    monkeypatch.setattr(welcome, "TO_LOOK_AT", {"show": 0.1 * SLOW, "do": 0.1 * SLOW})        # long enough for whoever looks every 10 ms whether it is away
    monkeypatch.setattr("khubin.core.ways.local_programs.find", nothing)
    async with chrome() as b, Desktop(b, calm=True) as d:
        all_ = []

        def make(computer=None, language="en", **k):
            all_.append(n := Newcomer(d, monkeypatch, computer or Computer(), **k))
            n.app.change("language", language)
            return n
        yield make
        for n in all_:
            await n.leaves()
        assert not d.problems, d.problems


async def nothing(*_a, **_k):
    return []


async def claude(services, *answers):
    c = await services.enter(fake_claude.FakeClaude())
    services.m.setattr("khubin.core.ways.claude.ACCOUNT", __import__("khubin.core.ways.claude", fromlist=["x"]).Account(c.url))
    c.script = [fake_claude.Answer(t) for t in answers]
    return c


async def test_from_the_first_start_to_the_first_finished_request(newcomer, services):
    c = await claude(services, "ok", SHOWS, 'click 910 640 "="\nlook\n', 'done "193.5"\n')
    n = newcomer()
    n.app.arrive()
    await n.title("Say it")
    assert n.fetched == [] and n.d.app.bar.host.shown is False
    await n.start.click("#foot .accent")
    await n.title("Try it first")
    assert n.fetched == [True]
    assert n.d.keyboard is n.d.app.start.host
    await n.start.wait_for_selector(".wish input:focus")                # nobody has to click into it
    await n.d.type("scroll down")
    await n.d.key("Return")
    await n.press("Go on")
    await n.title("Choose")
    await n.press("Claude")
    await n.press("Open the page for keys")
    await n.d.until(lambda: n.pages == ["https://platform.claude.com/keys/api-keys"])
    # a wrong key first
    await n.start.fill(".wish input", fake_claude.GOOD_KEY[:-3] + "xyz")
    await n.press("Agree and connect")
    await n.start.wait_for_selector(".trouble")
    assert await n.start.inner_text(".trouble") == "This Claude key does not work. Copy all of the key once more and paste it here"
    # and then the right one, with what comes along when it is copied out of a chat
    await n.start.fill(".wish input", f"  {fake_claude.GOOD_KEY[:20]} {fake_claude.GOOD_KEY[20:]} ")
    await n.press("Agree and connect")
    await n.title("Ask where")
    assert n.app.settings["ai"]["way"] == "claude" and n.app.settings["ai"]["agreed"] == ["claude-30-days"]
    await n.start.click("button.wish")
    await n.d.until(lambda: n.start is None and n.d.app.bar.host.shown)              # it steps aside, and the bar shows what goes on
    await n.title("Now let it")
    assert not n.driver.acts, "it only shows"
    await n.start.click("button.wish")
    await n.title("Ready")
    assert [a["verb"] for a in n.driver.acts] == ["click"]
    await n.press("Start using")
    await n.d.until(lambda: n.start is None and n.d.keyboard is n.d.app.bar.host)
    assert n.app.settings["first"]["done"] and fake_claude.GOOD_KEY not in json.dumps(n.d.core.events[-5:]) + json.dumps(n.app.settings.all())
    assert not c.script, "and nothing was asked twice"


async def test_a_mac_in_thai_where_everything_has_to_be_allowed(newcomer, services, monkeypatch):
    await services.chatgpt()
    monkeypatch.setattr(host, "NAME", "mac")
    monkeypatch.setattr(host, "version", lambda: (27, 3))
    signs_in, mac = host.open_page, Computer(screen=False, control=False)
    n = newcomer(mac, "th", mics=[{"id": "m", "name": "Mic"}])
    monkeypatch.setattr(host, "open_page", signs_in)
    n.app._ears_state(True, "")
    n.app.models.state = "here"
    n.app.arrive()
    await n.title("บอก")
    await n.press("เริ่มเลย")
    await n.press("ข้าม")
    await n.press("ChatGPT")
    await n.title("ให้คู่บินเห็นหน้าจอ")
    await n.press("ให้เห็นหน้าจอ")
    await n.d.until(lambda: mac.asked == ["screen"])
    mac.why["screen"] = "asking"
    await n.title("macOS จะถามอีกครั้ง")
    mac.allowed["screen"] = True
    await n.title("ลองถามว่า")
    assert not n.restarted, "a new driver could make macOS ask once more"
    await n.press("ข้าม")
    await n.title("ให้คู่บินคลิก")
    assert "การข้ามการป้องกันระบบและแอป" in await n.start.inner_text(".steps")
    await n.press("เปิดการตั้งค่า")
    await n.d.until(lambda: mac.asked[-1] == "control")
    mac.why["control"] = "some"
    await n.title("ยังขาดอีกนิดเดียว")
    mac.allowed["control"] = True
    await n.title("คราวนี้ให้ทำให้")
    assert n.restarted == ["driver"]
    await n.press("ข้าม")
    await n.title("พูดแทนพิมพ์")
    assert "OpenAI" in await n.start.inner_text("#card") and not n.s.mic_on
    await n.press("เปิดไมโครโฟน")
    await n.title("พูดว่า")
    assert n.s.mic_on
    n.app._on_ears("final", {"text": "เลื่อนลง"}, None)
    await n.title("พร้อมแล้ว")
    assert not n.driver.acts, "that sentence was for the window"


async def test_who_does_nothing_closes_and_comes_again_later(newcomer):
    n = newcomer()
    n.app.arrive()
    await n.title("Say it")
    await asyncio.sleep(0.5)
    assert n.fetched == [] and not n.d.app.bar.host.shown
    n.d.app.start.host.closed()                                         # the x of the window
    await n.d.until(lambda: n.start is None and n.d.app.bar.host.shown)
    n.app._on_ui("start_again", {}, None)
    await n.title("Say it")
    await n.press("fetch it later")
    assert n.fetched == [False] and n.app.settings["fetch_speech"] is False
    await n.press("Skip")
    await n.press("Not now")
    await n.title("Ready")
    assert await n.start.inner_text(".has .no") == WORDS["has_no_ai"].title[1]


async def test_without_internet_it_says_so_and_nothing_typed_is_lost(newcomer, monkeypatch):
    monkeypatch.setattr(openai_key.OpenAIKey, "service_used", replace(openai_protocol.OPENAI, base="https://nobody.invalid/v1"))
    n = newcomer()
    n.app.welcome.first.agreed, n.app.welcome.first.past = 1, ["try"]
    n.app.arrive()
    await n.title("Choose")
    await n.press("More ways")
    await n.press("OpenAI key")
    await n.start.fill(".wish input", "sk-test")
    await n.press("Connect")
    await n.start.wait_for_selector(".trouble", timeout=30000)
    assert "internet" in (await n.start.inner_text(".trouble")).lower()
    assert await n.start.input_value(".wish input") == "sk-test"
    await n.press("Back")
    await n.title("Choose")
    assert not await n.start.locator(".trouble").count()


async def test_a_request_without_an_ai_leads_to_one_and_is_then_done(newcomer, services):
    given, _ = await services.openai()
    n = newcomer()
    n.app.welcome.first.done = True
    n.app.arrive()
    await n.d.until(lambda: n.d.keyboard is n.d.app.bar.host)
    n.s.submit("save this form")
    await n.title("Choose")
    assert await n.start.locator(".dots i").count() == 0
    bar = n.d.app.bar.page.view.page
    await bar.wait_for_selector("body:not(.bad)", state="attached")
    assert await bar.evaluate("S.card") is None, "one of our windows is enough to say it"
    await n.press("More ways")
    await n.press("OpenAI key")
    await n.start.fill(".wish input", given["key"])
    await n.press("Connect")
    await n.d.until(lambda: n.start is None and n.s.state == "done")
    assert [a["verb"] for a in n.driver.acts] == ["click"], "they need not say it again"
    # later the key is no longer good
    host.secret_put("openai", "sk-wrong")
    n.app.change("ai", n.app.settings["ai"])
    await asyncio.sleep(0.2)
    n.s.submit("save this form")
    await n.title("Your OpenAI key")
    assert "does not accept this key" in await n.start.inner_text(".trouble")
    n.s.submit("scroll down")                                           # plain commands still work
    await n.d.until(lambda: n.driver.acts[-1]["verb"] == "scroll")
    await n.press("Back")                                               # to the others
    await n.title("Choose")
    await n.press("Not now")
    await n.d.until(lambda: n.start is None)


async def test_a_permission_that_is_missing_in_the_middle_of_the_work(newcomer, services, monkeypatch):
    from khubin.wire import WireError
    monkeypatch.setattr(host, "NAME", "mac")
    given, _ = await services.openai()
    mac = Computer(control=False)
    n = newcomer(mac)
    n.app.welcome.first.done = True
    n.app.ai.do({"do": "connect", "way": "openai", **given})
    await n.d.until(lambda: n.app.settings["ai"]["way"])
    mac.fail["click"] = WireError("not_allowed", details={"what": "control"})
    n.s.submit("save this form")
    await n.title("Let Khubin click")
    assert mac.asked == [], "first the page says what it is for"
    await n.press("Let it click")
    await n.d.until(lambda: mac.asked == ["control"])
    services.stand.answers = ['click 910 640 "Save"\nlook\n', 'done "Saved."\n']
    mac.allowed["control"] = True
    await n.d.until(lambda: n.start is None and n.s.state == "done")
    assert n.restarted == ["driver"] and mac.acts


# ---------------------------------------------------------------- the settings


async def kept(n, name):
    if PICTURES:
        await n.d.rest()
        await n.settings.screenshot(path=f"{PICTURES}/{name}.png")


async def section(n, name="ai"):
    n.app._on_ui("open_settings", {}, None)
    await n.d.until(lambda: n.d.app.panel.page and n.d.app.panel.page._waiting is None)
    await n.settings.click(f"[data-section={name}]")


@pytest.mark.parametrize("language", ["en", "th"])
async def test_an_ai_from_the_settings_its_budget_and_leaving_it(newcomer, services, language):
    given, _ = await services.openai()
    other, _ = await services.local()
    n = newcomer(language=language)
    n.app.welcome.first.done = True
    await section(n)
    p = n.settings
    await p.wait_for_selector(".ways button")
    await kept(n, f"settings-{language}-1-none")
    await p.click(".ways .rest")
    await p.click(".ways button:has-text('OpenAI') >> nth=1")
    await p.fill(".wish input", "sk-wrong")
    await p.press(".wish input", "Enter")
    await p.wait_for_selector(".trouble")
    await kept(n, f"settings-{language}-2-wrong")
    await p.fill(".wish input", given["key"])
    await p.click(".ends .accent")
    await p.wait_for_selector(".used")
    await n.d.until(lambda: n.app.settings["ai"]["way"] == "openai")
    n.app.ai.do({"do": "connect", "way": "local", **other})
    await n.d.until(lambda: n.app.settings["ai"]["way"] == "local", 20)
    await p.wait_for_selector(".money", state="detached")              # the page has heard of it too: this one costs nothing
    n.app.ai.do({"do": "choose", "way": "openai"})
    n.app.ai.do({"do": "look"})
    await p.wait_for_selector(".money input")
    n.app.ai.do({"do": "look"})
    await p.fill(".money input", "abc")
    await p.press(".money input", "Enter")
    await p.wait_for_selector(".how.two")                               # news about another one arrives while they write
    assert await p.inner_text(".problem:not(:empty)") and await p.input_value(".money input") == "abc"
    await p.fill(".money input", "7,5")
    await p.press(".money input", "Enter")
    await n.d.until(lambda: n.app.settings["ai"]["of"]["openai"].get("budget") == 7.5)
    await p.wait_for_selector(".how.two")
    await kept(n, f"settings-{language}-3-two")
    await p.click(".how.two button >> nth=0")
    await n.d.until(lambda: n.app.settings["ai"]["way"] == "local")
    await p.click(".used button")
    assert n.app.settings["ai"]["way"] == "local", "it asks once more"
    await p.click(".used .danger")
    await n.d.until(lambda: n.app.settings["ai"]["way"] == "")
    assert "sk-" not in json.dumps(n.app.settings.all()) and (host.secret_get("openai") == given["key"])


@pytest.mark.parametrize("language,says", [("en", "Acme has no model qwen"), ("th", "Acme ไม่มีรุ่น qwen")])
async def test_a_wrong_name_of_a_model_is_put_right_with_one_click(newcomer, services, language, says):
    given, _ = await services.other()
    n = newcomer(language=language)
    n.app.welcome.first.done = True
    await section(n)
    p = n.settings
    await p.click(".ways .rest")
    await p.click(".ways button >> nth=-1")
    for i, text in enumerate((given["address"], given["key"], "qwen")):
        await p.fill(f".wish input >> nth={i}", text)
    await p.click(".ends .accent")
    await p.wait_for_selector(f".trouble:has-text('{says}')")
    assert await p.locator(".few button").all_inner_texts() == ["acme/qwen3-vl", "acme/pointer-9b"], "first what sounds like it"
    await kept(n, f"settings-{language}-6-no-such-model")
    await p.click(".few button >> nth=0")
    await n.d.until(lambda: n.app.settings["ai"]["way"] == "other", 20)
    assert n.app.settings["ai"]["of"]["other"]["model"] == given["model"]
    await p.wait_for_selector(f".used:has-text('{given['model']}')")


async def test_what_has_to_be_agreed_to_can_be_done_in_the_settings_too(newcomer, services):
    await claude(services, "ok")
    n = newcomer()
    n.app.welcome.first.done = True
    n.app.ai.do({"do": "connect", "way": "claude", "key": fake_claude.GOOD_KEY})
    await n.d.until(lambda: n.app.settings["ai"]["way"] == "claude")
    await section(n)
    await n.settings.wait_for_selector("text=Before Anthropic sees your screen")
    await kept(n, "settings-en-4-consent")
    await n.settings.click("button:has-text('I agree')")
    await n.d.until(lambda: n.app.settings["ai"]["agreed"] == ["claude-30-days"])
    await n.settings.wait_for_selector("text=Change or add an AI")


async def test_the_speech_recognition_in_the_settings(newcomer):
    n = newcomer()
    n.app.welcome.first.done = True
    m = n.app.models
    for state, share, why, says, button in (("off", 0, "", "MB", "Fetch it now"), ("fetching", .43, "", "43%", "Later"), ("failed", .43, "network", "No connection", "Later")):
        m.state, m.share, m.why = state, share, why
        n.app._on_models()
        await section(n, "voice")
        await n.settings.wait_for_selector(f".row:has-text('Speech recognition'):has-text('{says}')")
        await kept(n, f"settings-en-5-speech-{state}")
        before = len(n.fetched)
        await n.settings.click(f"button:has-text('{button}')")
        await n.d.until(lambda: len(n.fetched) > before)
        assert n.fetched[-1] is (state == "off")


async def test_a_problem_can_be_read_before_it_is_told(newcomer, monkeypatch):
    monkeypatch.setattr(A.report, "collect", lambda status: (f"Khubin 1.0.0\n{status['state']}", "Ubuntu 24.04"))
    n = newcomer()
    n.app.welcome.first.done = True
    n.app._on_ui("report", {}, None)
    await n.title("Report a problem")
    await n.start.wait_for_selector("pre:has-text('idle')")
    assert n.pages == []
    await n.press("Copy")
    await n.d.until(lambda: n.d.kit.copied == ["Khubin 1.0.0\nidle"])
    await n.press("Open the page")
    await n.d.until(lambda: n.pages and n.start is None)
    assert n.pages[0].startswith("https://github.com/yesdoo/khubin/issues/new?template=problem.yml&system=Ubuntu") and "idle" in n.pages[0]


async def test_the_model_on_this_computer_says_when_it_is_there(newcomer):
    n = newcomer()
    n.app.welcome.first.done = True
    busy = {"way": "local", "says": "", "share": 0.4, "address": ""}
    said = {"way": "local", "ok": True, "says": "It works", "fix": "", "code": "", "choices": []}
    more = {"chosen": "local", "own": False, "ways": []}
    n.app._tell_ai(busy=busy, said=None, **more)
    n.app._tell_ai(busy=busy | {"share": None}, said=None, **more)          # and now it is tried
    n.app._tell_ai(busy=None, said=said, **more)
    n.app._tell_ai(busy=None, said=said, **more)
    bar = n.d.app.bar.page.view.page
    await bar.wait_for_selector("#bubble.on:has-text('The AI on this computer is ready')", state="attached")
