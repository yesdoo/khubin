"""Talking to the page: what arrives in the core is the sound that went into the microphone, and whatever ends the listening
is said. Chrome plays a prepared sound as its microphone; how a real iPhone behaves cannot be tested here."""
import asyncio
import contextlib
import time
import wave

import numpy as np
import pytest

from khubin.remote import page
from khubin.remote.sound import HALF, unpack_half
from tests.remote_pages.browser import LIFE, MAC, browser, tab
from tests.remote_pages.kit import FakeHub, free_port, page_server, until, weak_line

# Without the clean-up that browsers do for voices: it would take a steady tone for noise.
PLAIN = """
const ask = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = async () => {
  window.asked = (window.asked ?? 0) + 1;
  window.stream = await ask({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  return window.stream;
};
const Real = AudioContext;
window.AudioContext = class extends Real { constructor(o) { super({ ...o, ...(window.rate ? { sampleRate: window.rate } : {}) }); window.context = this; }
  createMediaStreamSource(stream) { return window.exact ? window.exact(this) : super.createMediaStreamSource(stream); } };
"""
LOW, HIGH = 1013, 11300             # Hz. A packet holds 20.26 waves of the low one, so that a lost packet can be seen

# The same two tones, made by the clock that the page listens with. Chrome's own way from the microphone to the page drops moments when a computer is so
# busy that its audio thread has to wait: seen here with ten programs on two processors, 1 to 34 breaks in 12 s, while the track itself had none. What
# comes after that is ours, and there not a single sample may be missing, however busy the computer is.
EXACT = f"""window.exact = (context) => {{ const both = new GainNode(context, {{ gain: 0.25 }});
  for (const frequency of [{LOW}, {HIGH}]) {{ const o = new OscillatorNode(context, {{ frequency }}); o.connect(both); o.start(); }}
  return both; }};"""


@pytest.fixture
def tone(tmp_path):
    """Two tones, each a quarter of full scale. The high one would come back as 4,700 Hz if it was not filtered out."""
    t = np.arange(48000 * 20) / 48000
    x = (np.sin(2 * np.pi * LOW * t) + np.sin(2 * np.pi * HIGH * t)) / 4
    with wave.open(str(tmp_path / "tone.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return tmp_path / "tone.wav"


@contextlib.asynccontextmanager
async def talking(tone, script="", size=MAC, origin="", port=0, **limits):
    hub = FakeHub()
    async with page_server(hub, origin=origin, port=port, **limits) as r, \
            browser("chrome", f"--use-file-for-fake-audio-capture={tone}", "--disable-features=AudioServiceSandbox,AudioServiceOutOfProcess") as b, \
            tab(b, r, size, permissions=["microphone"]) as t:
        await t.page.add_init_script(LIFE + PLAIN + script)
        await t.pair()
        yield hub, r, t


def level(sound: np.ndarray, hz: int) -> float:
    """in dB of full scale"""
    f = np.abs(np.fft.rfft(sound * np.hanning(len(sound)))) * 4 / len(sound)
    k = round(hz * len(sound) / 16000)
    return 20 * np.log10(max(f[k - 3:k + 4].max(), 1e-9))


def is_whole(sound: np.ndarray) -> bool:
    """The low tone swings evenly from beginning to end: no packet is missing, doubled or in the wrong place."""
    turned = (sound * np.exp(-2j * np.pi * LOW * np.arange(len(sound)) / 16000))[:len(sound) // 320 * 320].reshape(-1, 320).mean(1)
    return not (np.abs(np.angle(turned[1:] * np.conj(turned[:-1])))[1:] > 0.1).any()


@pytest.mark.parametrize("rate", [48000, 44100, 16000])
async def test_the_sound_arrives_complete_and_without_false_tones(tone, rate):
    async with talking(tone, f"{EXACT} window.rate = {rate};") as (hub, r, t):
        await t.page.click("#talk")
        await t.shows("#talk", "Tap when finished")
        await until(lambda: len(hub.sound) > 2 * 16000 * 3, 8)
        await t.page.click("#talk")
        await until(lambda: hub.all("listen") == [(True,), (False,)])
        heard = np.frombuffer(bytes(hub.sound), "<i2") / 32767
        part = heard[8000:40000]
        assert abs(level(part, LOW) + 12) < 0.5 and level(part, 16000 - HIGH) < -60
        assert is_whole(heard)


async def test_on_a_weak_signal_the_voice_arrives_later_but_whole_and_stop_overtakes_it(tone, monkeypatch):
    """64 kbit/s: half of what the voice needs, so that it goes on in half its size."""
    port, small = free_port(), []
    monkeypatch.setitem(page.SOUND, b"\3", (HALF, lambda packets: small.append(packets) or unpack_half(packets)))
    async with weak_line(port, 64) as front, talking(tone, EXACT, port=port, origin=f"http://localhost:{front}") as (hub, r, t):
        await t.page.click("#talk")
        await until(lambda: hub.mic, 8)
        await asyncio.sleep(3)
        await t.page.click("#talk")
        await t.shows("#talk", "Tap to talk")
        behind = 3 - len(hub.sound) / 32000
        await until(lambda: hub.all("listen") == [(True,), (False,)], 12)
        heard = np.frombuffer(bytes(hub.sound), "<i2") / 32767
        assert behind > 0.3 and 2.9 < len(heard) / 16000 < 4.2 and is_whole(heard), "the end is told only after all of it"
        assert small and abs(level(heard[-16000:], LOW) + 12) < 0.5 and level(heard[-16000:], 3 * LOW) < -40, "and it still sounds like that"

        await t.page.click("#talk")
        await until(lambda: len(hub.all("listen")) == 3, 8)
        await asyncio.sleep(3)
        started = time.monotonic()
        await t.page.click("#stop")
        await until(lambda: hub.all("stop"))
        took = time.monotonic() - started
        print(f"Stop took {1000 * took:.0f} ms")
        assert took < 0.8 and hub.all("listen")[-1] == (False, "dropped")
        got = len(hub.sound)
        await asyncio.sleep(1.5)
        assert len(hub.sound) == got, "and what was waiting is not sent any more"
        t.problems.clear()


async def test_nothing_is_lost_at_the_start_of_the_next_sentence(tone):
    async with talking(tone) as (hub, r, t):
        for _ in range(2):
            hub.sound.clear()
            await t.page.click("#talk")
            await until(lambda: hub.mic)
            started = time.monotonic()
            await until(lambda: len(hub.sound) >= 640 * 20, 3)
            took = time.monotonic() - started
            await t.page.click("#talk")
            await until(lambda: not hub.mic)
            await asyncio.sleep(0.5)
        assert took < 0.25, f"the 400 ms before the touch have to come at once, not after {took:.2f} s"
        assert await t.page.evaluate("window.asked") == 1, "the microphone stayed open in between"


async def test_hold_to_talk_and_what_is_said_while_letting_go(tone):
    async with talking(tone) as (hub, r, t):
        await t.page.click("#talk")                 # the first time opens the microphone
        await until(lambda: hub.mic)
        await t.page.click("#talk")
        await until(lambda: not hub.mic)
        await t.page.hover("#talk")
        await t.page.mouse.down()
        await t.shows("#talk", "Let go when finished")
        await asyncio.sleep(0.5)
        hub.sound.clear()
        await t.page.mouse.up()
        await t.shows("#talk", "Tap to talk")
        await until(lambda: not hub.mic)
        said = len(hub.sound) / 32000
        assert 0.15 < said < 0.5, "the last word is not cut off"


async def test_space_bar_works_like_the_button(tone):
    async with talking(tone) as (hub, r, t):
        await t.page.keyboard.down("Space")
        await until(lambda: hub.mic)
        await asyncio.sleep(0.5)
        await t.page.keyboard.up("Space")
        await until(lambda: not hub.mic)
        await t.page.focus("#text")
        await t.page.keyboard.type("a b")
        assert await t.page.input_value("#text") == "a b" and not hub.mic, "in the text field it is only a space"


async def test_started_and_stopped_quickly_leaves_nothing_on(tone):
    async with talking(tone) as (hub, r, t):
        for _ in range(4):
            await t.page.evaluate("""() => { const b = document.getElementById("talk"), tap = () => { for (const what of ["pointerdown", "pointerup"])
                b.dispatchEvent(new PointerEvent(what, { button: 0, isPrimary: true, bubbles: true, pointerId: 1 })) };
                b.setPointerCapture = () => {}; tap(); tap(); tap(); tap() }""")
            await asyncio.sleep(0.15)
        await asyncio.sleep(1)
        assert not hub.mic and await t.words("#talk b") == "Tap to talk"
        calls = [on for on, in hub.all("listen")]
        assert calls == [True, False] * (len(calls) // 2), "never twice the same"


async def test_stop_ends_the_listening_too(tone):
    async with talking(tone) as (hub, r, t):
        await t.page.click("#talk")
        await until(lambda: hub.mic)
        await t.page.click("#stop")
        await until(lambda: not hub.mic and hub.all("stop"))
        assert hub.all("listen") == [(True,), (False, "dropped")]
        await t.shows("#talk", "Tap to talk")


@pytest.mark.parametrize("script, note", [
    ("window.stream.getAudioTracks()[0].dispatchEvent(new Event('mute'))", "The system silenced the microphone"),
    ("window.stream.getAudioTracks()[0].dispatchEvent(new Event('ended'))", "The microphone was disconnected"),
    ("window.context.suspend()", "The system silenced the microphone"),
    ("window.hide(true)", "Stopped listening because you left this page"),
])
async def test_when_the_phone_takes_the_microphone_away_it_is_said(tone, script, note):
    async with talking(tone) as (hub, r, t):
        await t.page.click("#talk")
        await until(lambda: hub.mic)
        await t.page.evaluate(script)
        await until(lambda: not hub.mic)
        await t.shows("#note", note)
        await t.shows("#talk", "Tap to talk")
        assert await t.page.evaluate("window.stream.getAudioTracks()[0].readyState") == "ended", "and it is really off"
        await t.page.evaluate("window.hide(false)")
        await t.page.click("#talk")
        await until(lambda: hub.mic)


async def test_the_core_stops_listening_and_says_why_itself(tone):
    async with talking(tone) as (hub, r, t):
        await t.page.click("#talk")
        await until(lambda: hub.mic)
        hub.mic = False
        r.event("mic", on=False)
        r.event("say", text="Microphone off after a minute of silence")
        await t.shows("#talk", "Tap to talk")
        await t.shows("#story .ai", "Microphone off after a minute of silence")
        assert not await t.page.is_visible("#note"), "once is enough, and it may have had another reason"
        hub.can_listen = False                      # no speech recognition: the core explains it itself
        await t.page.click("#talk")
        await until(lambda: len(hub.all("listen")) == 2)
        await t.shows("#talk", "Tap to talk")


async def test_line_breaks_while_talking(tone):
    async with talking(tone) as (hub, r, t):
        await t.page.click("#talk")
        await until(lambda: hub.mic)
        r._page.end(1001)
        await until(lambda: not hub.mic)
        assert hub.all("listen") == [(True,), (False, "dropped")]
        await until(lambda: r.connected, 5)
        await t.shows("#talk", "Tap to talk")
        await t.shows("#note", "Please say it again")               # although the line is back already


async def test_a_finished_sentence_counts_even_when_the_page_is_left_at_once(tone):
    async with talking(tone) as (hub, r, t):
        await t.page.click("#talk")
        await until(lambda: len(hub.sound) > 32000)
        await t.page.evaluate("document.getElementById('talk').click(); hide(true)")
        await until(lambda: not hub.mic)
        assert hub.all("listen") == [(True,), (False,)]
        await t.page.evaluate("hide(false)")
        await t.page.click("#talk")
        await until(lambda: hub.mic)
        await t.page.evaluate("hide(true)")
        await until(lambda: not hub.mic)
        assert hub.all("listen")[2:] == [(True,), (False, "dropped")], "and here they were still speaking"


async def test_while_the_page_speaks_the_core_hears_silence(tone):
    speech = """
      window.said = [];
      Object.defineProperty(window, "speechSynthesis", { value: { getVoices: () => [{ lang: "th-TH", name: "Kanya", localService: true }, { lang: "en-US", name: "Samantha", localService: true }],
        speak(u) { window.said.push([u.lang, u.voice?.name, u.text]); setTimeout(() => u.onend?.(), 900) }, cancel() {} } });
      window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text } };
      localStorage.setItem("speak", "yes");"""
    async with talking(tone, speech) as (hub, r, t):
        await t.page.click("#talk")
        await until(lambda: hub.mic and len(hub.sound) > 640 * 30)
        r.event("say", text="ได้เลยครับ")
        await asyncio.sleep(0.3)
        hub.sound.clear()
        await asyncio.sleep(0.4)
        assert len(hub.sound) > 640 * 10 and not any(hub.sound), "silence, and not nothing: otherwise the listening would end"
        await asyncio.sleep(0.6)
        assert any(hub.sound), "then the person again"
        r.event("say", text="All done")
        r.event("task", result="done", text="All done", seconds=1, actions=0)
        await asyncio.sleep(0.2)
        assert (await t.page.evaluate("window.said"))[1:] == [["th-TH", "Kanya", "ได้เลยครับ"], ["en-US", "Samantha", "All done"]], "nothing twice"


async def test_refused_microphone_shows_the_way_to_the_switch():
    mac_safari = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Safari/605.1.15"
    iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Mobile/15E148 Safari/604.1"
    mac_chrome = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36"
    refuse = "navigator.mediaDevices.getUserMedia = async () => { throw new DOMException('no', window.why ?? 'NotAllowedError') };"
    async with page_server() as r, browser("chrome") as b:
        for ua, words in ((mac_safari, "Safari > Settings for this website"), (iphone, "Website Settings > Microphone > Allow"), (mac_chrome, "Privacy & Security > Microphone")):
            async with tab(b, r, MAC, user_agent=ua) as t:
                await t.page.add_init_script(refuse)
                await t.pair()
                await t.page.click("#talk")
                await t.shows("#sheet h2", "The browser does not allow the microphone")
                await t.shows("#sheet li", words)
                await t.shows("#talk", "Tap to talk")
                await t.page.click("#sheet button")
                for why, note in (("NotFoundError", "This device has no microphone"), ("NotReadableError", "Another app is using the microphone"), ("AbortError", "could not be opened")):
                    await t.page.evaluate("why => { window.why = why }", why)
                    await t.page.click("#talk")
                    await t.shows("#note", note)
