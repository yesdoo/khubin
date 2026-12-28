"""Settings > Voice from end to end: the real pages in Chrome, the real core, and a stand-in for whoever turns speech into words. A person who has a server at
home, or a key, goes through it, and everything that can go wrong on the way does.

KHUBIN_PICTURES=/some/folder keeps pictures.
"""
import json
from dataclasses import replace

import pytest

from khubin import host
from khubin.core import hearing
from khubin.core.ways import hearers, net, openai_protocol, transcribe
from tests.test_start_whole import kept, newcomer, section, services  # noqa: F401  (fixtures)
from tests.ways.fake_hearing import StandIn, Trouble

SOUND, KEY = bytes(range(256)) * 375, "sk-or-v1-0123456789abcdef"


@pytest.fixture
async def page(newcomer, monkeypatch):  # noqa: F811
    """page(language): somebody who has Khubin for a while, with Settings > Voice open."""
    monkeypatch.setattr(hearers, "PORTS", {})                   # what runs on this computer is nobody's business in a test

    async def make(language="en"):
        n = newcomer(language=language)
        n.app.welcome.first.done, n.app.models.state = True, "here"
        n.app._on_models()
        await section(n, "voice")
        await n.settings.wait_for_selector("[data-key=change]")
        return n, n.settings
    return make


@pytest.fixture
def openrouter(monkeypatch):
    """OpenRouter, played on this computer under a name that counts as far away."""
    for module in (transcribe, openai_protocol, hearing):
        monkeypatch.setattr(module, "at_home", lambda h: h != "localhost" and net.at_home(h))

    def at(s):
        service = replace(openai_protocol.KNOWN["openrouter.ai"], base=s.address.replace("127.0.0.1", "localhost"))
        monkeypatch.setitem(hearers.WHO, "openrouter", replace(hearers.WHO["openrouter"], service=service))
        return service.base
    return at


async def test_a_microphone_that_is_open_again_is_not_said_to_be_off(newcomer):  # noqa: F811
    """Whoever is cut short presses the button at once. For seconds the bar said both: "Listening", and below it that the microphone is off."""
    n = newcomer(mics=[{"id": "m", "name": "Mic"}])
    n.app.welcome.first.done, n.app.models.state = True, "here"
    n.app.change("mic_off_s", 5)
    n.app.arrive()
    n.app._ears_state(True, "")
    bar = n.d.app.bar.page.view.page
    n.s.mic(True)
    n.s._voice_at -= 6
    n.s.tick()
    await bar.wait_for_selector("#bubble.on:has-text('Microphone off after 5 seconds of silence')")
    await bar.click("#mic")
    await n.d.until(lambda: n.s.mic_on)
    await bar.wait_for_selector("body.line")
    assert not await bar.locator("#bubble.on").count()
    n.app.ui.cast("say", text="The answer of the AI")
    n.s.mic(False)
    n.s.mic(True)
    await n.d.rest()
    assert await bar.inner_text("#bubble.on") == "The answer of the AI", "that one stays"


@pytest.mark.parametrize("language", ["en", "th"])
async def test_a_server_at_home_is_found_wanting_and_found_again(page, language):
    n, p = await page(language)
    async with StandIn("localai") as s:
        await p.click("[data-key=change]")
        await p.click(".ways button >> nth=3")
        await p.wait_for_selector(".wish input:focus")
        await n.d.type("127.0.0.1:1")                                       # nobody is there
        await n.d.key("Return")
        await p.wait_for_selector(".trouble")
        assert await p.input_value(".wish input:focus") == "127.0.0.1:1", "that is what they will want to change"
        await kept(n, f"whole-voice-{language}-1-nobody-there")
        await p.fill(".wish input >> nth=0", s.address.removeprefix("http://").removesuffix("/v1"))
        await p.click(".ends .accent")
        await p.wait_for_selector(".used:has-text('127.0.0.1:%d')" % s.port)
        assert n.app.settings["hearing"]["way"] == "other" and n.app.settings["hearing"]["of"]["other"]["address"] == s.address
        assert "ล้างแค่ช์ในครม" in await p.inner_text(".hint.good") and not await p.locator(".card").count(), "the page says how it went"
        await kept(n, f"whole-voice-{language}-2-connected")

    async def switched_off():
        for _ in range(3):                                                  # and they go on talking
            assert await n.app.hearing.ask(SOUND, "เปิดเมลของอะนัน") is None
        await p.wait_for_selector(".used .problem")
        assert not await p.locator(".card").count()
    await switched_off()
    assert await p.locator(".used .problem.calm").count() == 1 and not await p.is_visible(".hint.good"), "that it once worked is no news any more"
    await kept(n, f"whole-voice-{language}-3-silent")
    again = await StandIn("localai").start(port=s.port)
    await p.click("[data-key=renew]")
    await p.wait_for_selector(".hint.good")
    assert not await p.locator(".used .problem, .card").count(), "at its old address one click is enough"
    await again.stop()
    await switched_off()
    async with StandIn("localai") as s:                                     # and now it has another one
        await p.click("[data-key=renew]")
        await p.wait_for_selector(".trouble")
        await p.fill(".wish input >> nth=0", f"127.0.0.1:{s.port}")
        await p.click(".ends .accent")
        await p.wait_for_selector(".used:has-text('127.0.0.1:%d')" % s.port)
        assert not await p.locator(".used .problem").count()
        # and back to ours
        await p.click("[data-key=change]")
        await p.click(".ways button >> nth=0")
        await n.d.until(lambda: n.app.settings["hearing"]["way"] == "own")
        await p.wait_for_selector(".used:has-text('%s')" % ("Khubin's own" if language == "en" else "ของคู่บินเอง").replace("'", "\\'"))
        assert not await p.locator(".card").count()


async def test_whoever_has_just_chosen_somebody_reads_so_on_the_last_page(page):
    """The window hears of the settings when it opens. After a service had been connected in it, it went on promising that no sound leaves this computer."""
    n, p = await page()

    async def promised():
        await p.click("[data-section=about]")
        said = await p.inner_text("#sheet")
        await p.click("[data-section=voice]")
        assert ("no sound leaves it" in said) is not (sent := "Your voice, though, goes to 127.0.0.1" in said)
        return not sent
    assert await promised()
    async with StandIn("localai") as s:
        await p.click("[data-key=change]")
        await p.click(".ways button >> nth=3")
        await p.fill(".wish input >> nth=0", f"127.0.0.1:{s.port}")
        await p.press(".wish input >> nth=0", "Enter")
        await p.wait_for_selector(".used:has-text('127.0.0.1:%d')" % s.port)
        assert not await promised()
        await p.click("[data-key=change]")
        await p.click(".ways button >> nth=0")
        await p.wait_for_selector(".used:has-text(\"Khubin's own\")")
        assert await promised()


async def test_whoever_closes_the_window_in_the_middle_finds_the_page_as_it_was(page, openrouter):
    """They have changed their mind about a key, and come back a day later because of the microphone: there was nothing but the page for that key."""
    n, p = await page()

    async def closed_and_opened():
        n.d.app.panel.host.closed()
        await n.d.until(lambda: n.d.app.panel.page is None)
        await section(n, "voice")
        await n.settings.wait_for_selector("[data-key=change]")
        return n.settings
    async with StandIn("openrouter", key=KEY, late=0.4) as s:
        openrouter(s)
        for typed in ("", "sk-or-v1-wrong"):
            await p.click("[data-key=change]")
            await p.click(".ways button >> nth=1")
            await p.wait_for_selector(".wish input:focus")
            if typed:
                await n.d.type(typed)
                await n.d.key("Return")
                await p.wait_for_selector(".trouble")
            p = await closed_and_opened()
            assert await p.is_visible("text=Turn the microphone off automatically") and not await p.locator(".card, .problem:visible").count(), typed
        await p.click("[data-key=change]")
        await p.click(".ways button >> nth=1")
        await p.fill(".wish input", KEY)
        await p.press(".wish input", "Enter")
        await p.wait_for_selector(".loading")
        p = await closed_and_opened()                                       # what is being tried goes on
        await p.wait_for_selector(".used:has-text('OpenRouter')")


async def test_another_server_with_a_key(page):
    """From one computer at home to another: only the address is typed, and then the key that this one wants."""
    n, p = await page()
    async with StandIn("ollama") as s, StandIn("speaches", key="home-key") as other:
        for server in (s, other):
            await p.click("[data-key=change]")
            await p.click(".ways button >> nth=3")
            await p.wait_for_selector(".wish input:focus")
            await p.fill(".wish input >> nth=0", f"127.0.0.1:{server.port}")
            await p.press(".wish input >> nth=0", "Enter")
            if server is s:
                await p.wait_for_selector(".used:has-text('gemma4:e2b')")
        assert "There is no key for 127.0.0.1" in await p.inner_text(".trouble")
        await n.d.type("home-key")                                          # the keyboard is there already
        await n.d.key("Return")
        await p.wait_for_selector(".used:has-text('Systran/faster-whisper-small')")
        assert not [a for a in other.asked if a.fields.get("model") == ["gemma4:e2b"]] and host.secret_get(f"speech {other.address}") == "home-key"


async def test_a_key_that_is_wrong_a_model_that_is_gone_and_what_it_has_cost(page, openrouter):
    n, p = await page()
    async with StandIn("openrouter", key=KEY, says="open the mail of Anan") as s:
        base = openrouter(s)
        await p.click("[data-key=change]")
        await p.click(".ways button >> nth=1")
        await p.click("button:has-text('Open the page for keys')")
        await n.d.until(lambda: n.pages == ["https://openrouter.ai/settings/keys"])
        await p.fill(".wish input", "sk-or-v1-wrong")
        await p.press(".wish input", "Enter")
        await p.wait_for_selector(".trouble")
        assert "does not accept this key" in await p.inner_text(".trouble") and await p.input_value(".wish input") == "sk-or-v1-wrong"
        s.trouble = [Trouble(404, {"error": {"message": "No endpoints found for microsoft/mai-transcribe-2.5.", "code": 404}})]
        await p.fill(".wish input", KEY)
        await p.press(".wish input", "Enter")
        await p.click(".few button:has-text('microsoft/mai-transcribe-2')")
        await p.wait_for_selector(".used:has-text('OpenRouter')")
        assert n.app.settings["hearing"]["of"]["openrouter"]["model"] == "microsoft/mai-transcribe-2" and host.secret_get(f"speech {base}") == KEY
        assert KEY not in await p.evaluate("JSON.stringify(S)") + json.dumps(n.app.settings.all()), "it goes to where keys are kept, and never comes back"
        await p.click("button[role=radio]:has-text('elevenlabs/scribe-v3')")
        await n.d.until(lambda: n.app.settings["hearing"]["of"]["openrouter"]["model"] == "elevenlabs/scribe-v3")
        await p.wait_for_selector(".used:has-text('ElevenLabs')")            # where the sound goes now
        assert await n.app.hearing.ask(SOUND * 3, "open the mail of anan") == "open the mail of Anan"
        n.app.hearing.tell()
        await n.d.until(lambda: n.app.hearing.told()["ways"][1]["spent"]["month"] > 0)
        await kept(n, "whole-voice-en-4-openrouter")
        await p.click("[data-key=change]")
        await p.click(".used button")
        await p.click(".used .danger")
        await n.d.until(lambda: n.app.settings["hearing"]["way"] == "own")
        await n.d.until(lambda: not host.secret_get(f"speech {base}"))          # a moment later: the store of keys may take its time


async def test_whoever_has_paid_connects_again_with_the_key_that_is_there(page, openrouter):
    """The page said "then connect again", and had no button for it: only one for a new key."""
    n, p = await page()
    no_credit = Trouble(402, {"error": {"message": "Insufficient credits. Add more using https://openrouter.ai/credits", "code": 402}})
    async with StandIn("openrouter", key=KEY, trouble=[no_credit] * 2) as s:
        host.secret_put(f"service {openrouter(s)}", KEY)
        n.app.hearing.do({"do": "look"})
        await p.click("[data-key=change]")
        await p.click(".ways button:has-text('one click')")
        for left in (1, 0):
            await p.wait_for_selector(".trouble:has-text('credit is used up')")
            await n.d.until(lambda left=left: len(s.trouble) == left and not n.app.hearing._busy)
            await p.click(".ends .accent:has-text('Connect')")
        await p.wait_for_selector(".used:has-text('OpenRouter')")
        assert not await p.locator(".card").count() and not n.pages


async def test_whoever_gives_up_can_delete_the_key_that_lacks_credit(page, openrouter):
    """It is kept, so that nobody has to type it again. But only who had once been connected had a button that forgets it."""
    n, p = await page()
    async with StandIn("openrouter", key=KEY, trouble=[Trouble(402, {"error": {"message": "Insufficient credits.", "code": 402}})]) as s:
        base = openrouter(s)
        await p.click("[data-key=change]")
        await p.click(".ways button >> nth=1")
        await p.fill(".wish input", KEY)
        await p.press(".wish input", "Enter")
        await p.wait_for_selector(".trouble:has-text('credit is used up')")
        assert host.secret_get(f"speech {base}") == KEY
        await p.click(".ends button:has-text('Back')")
        await p.click("[data-key='leave openrouter']")
        await p.click("[data-key='leave openrouter'].danger")
        await n.d.until(lambda: not host.secret_get(f"speech {base}"))
        assert n.app.settings["hearing"] == {"way": "own", "of": {}}


async def test_the_key_of_the_ai_is_enough_for_one_click(page, openrouter):
    n, p = await page()
    async with StandIn("openrouter", key=KEY) as s:
        host.secret_put(f"service {openrouter(s)}", KEY)
        n.app.hearing.do({"do": "look"})
        await p.click("[data-key=change]")
        await p.click(".ways button:has-text('one click')")
        await p.wait_for_selector(".used:has-text('OpenRouter')")
        assert n.app.settings["hearing"]["way"] == "openrouter" and not await p.locator(".card").count()
        await p.click("[data-key=change]")
        await p.click(".used button")
        await p.click(".used .danger")
        await n.d.until(lambda: n.app.settings["hearing"]["way"] == "own")
        assert host.secret_get(f"service {openrouter(s)}") == KEY, "the AI still needs it"
