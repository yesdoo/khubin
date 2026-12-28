"""From the microphone to the words: Chrome with a spoken sentence as its microphone, the page, its server, and the real
ears. Needs the speech model like test_ears_live.py; without it these tests are skipped."""
import asyncio
import contextlib
import os
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from khubin.core import quick
from khubin.ears.recogniser import FILES
from khubin.ears.service import VOICE
from khubin.host import models_dir
from khubin.wire import Child
from tests.pace import a_few_tries
from tests.remote_pages.browser import MAC, browser, tab
from tests.remote_pages.kit import FakeHub, page_server, until
from tests.test_ears_sounds import CLEAR_THE_CACHE, STOP_FIRST

pytestmark = pytest.mark.skipif(any(not (models_dir() / "ears" / f).is_file() for f in (*FILES, VOICE)), reason="the speech model is not here")
BEFORE = 1.0                        # seconds of a quiet room before the words
# The last of them is there because otherwise Chrome leaves out for a prepared sound what it does with a real microphone.
WITHOUT = "--disable-features=AudioServiceSandbox,AudioServiceOutOfProcess,ChromeWideEchoCancellation"


class Listening(FakeHub):
    """A core that has only ears."""

    def __init__(self):
        super().__init__()
        self.remote, self.told = None, []
        self.child = Child("ears", [sys.executable, "-m", "khubin.ears"], on_event=self._heard, on_log=lambda _t: None,
                           env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])})

    def _heard(self, event, p, _data):
        self.told.append((time.monotonic(), event, p.get("text", "")))
        if event in ("partial", "pause", "final"):
            self.remote.event("transcript", text=p["text"], final=event == "final")

    def listen(self, on, dropped=False, device=""):
        super().listen(on, dropped, device)
        self.child.cast("listen", on=on, source="remote", mic="", dropped=dropped)

    def pcm(self, data):
        super().pcm(data)
        self.child.cast("pcm", data)

    def when(self, *events):
        return [(t, text) for t, event, text in self.told if event in events]


@contextlib.asynccontextmanager
async def speaking(tmp_path, sentence):
    """The sentence begins BEFORE seconds after the microphone was opened."""
    noise = np.random.default_rng(1).standard_normal(16000 * 12) * 30
    noise[int(BEFORE * 16000):][:len(sentence)] += sentence
    with wave.open(str(tmp_path / "speech.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(noise.astype("<i2").tobytes())
    hub = Listening()
    await hub.child.start()
    try:
        ready = (await hub.child.call("hello"))["ready"]
        await until(lambda: ready or hub.when("ready"), 40)
        async with page_server(hub) as r, \
                browser("chrome", f"--use-file-for-fake-audio-capture={tmp_path / 'speech.wav'}%noloop", WITHOUT) as b, \
                tab(b, r, MAC, permissions=["microphone"]) as t:
            hub.remote = r
            await t.pair()
            yield hub, t
    finally:
        await hub.child.stop()


def is_right(text):
    """"ล้าง cache ใน Chrome", from the first word to the last. How the foreign words are written depends on where in the sound the recogniser begins ("แคช", "โครง"),
    and on what a busy Chrome leaves out of a prepared sound (once "Ash" on a Mac); see test_remote_voice.py. What the ears make of good sound is in test_ears_live.py."""
    return re.fullmatch(r"ล้าง\s*\S+\s*ใน\s*(Chrome|โคร\S*)\W*", text) is not None


@a_few_tries
async def test_a_sentence_becomes_words_while_it_is_spoken(tmp_path):
    async with speaking(tmp_path, CLEAR_THE_CACHE) as (hub, t):
        await t.page.click("#talk")
        await until(lambda: hub.when("partial"), 8)
        await t.shows("#story .you.live", "ล้าง")
        await until(lambda: hub.when("final"), 8)
        (_, text), = hub.when("final")
        assert is_right(text), text
        await t.shows("#story .you:not(.live)", text)


@a_few_tries
async def test_letting_go_right_after_the_last_word_ends_the_sentence_at_once(tmp_path):
    async with speaking(tmp_path, CLEAR_THE_CACHE) as (hub, t):
        await t.page.hover("#talk")
        await t.page.mouse.down()
        said = 2 * (int(BEFORE * 16000) + len(CLEAR_THE_CACHE))             # bytes; by the clock the last word may still be on its way
        await until(lambda: len(hub.sound) >= said, 8)
        await t.page.mouse.up()
        let_go = time.monotonic()
        await until(lambda: hub.when("final"), 8)
        (at, text), = hub.when("final")
        print(f"the whole sentence is known {1000 * (at - let_go):.0f} ms after letting go")
        assert is_right(text) and at - let_go < 1.5, text


@a_few_tries
async def test_stop_is_understood_before_the_sentence_is_over(tmp_path):
    async with speaking(tmp_path, STOP_FIRST) as (hub, t):
        await t.page.click("#talk")
        await until(lambda: hub.when("final"), 8)
        words = hub.when("partial", "pause", "final")
        first = next(at for at, text in words if quick.word_for(text) == "stop")
        assert first < words[-1][0] - 0.2
