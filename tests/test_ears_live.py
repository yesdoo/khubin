"""The real ears as their own process, with the real recogniser, in real time. Needs the model files; without them these
tests are skipped (fetch them with tools/fetch_ears_model.py, or name their folder in KHUBIN_MODELS)."""
import asyncio
import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from khubin.core import quick
from khubin.ears.hearing import Hearing
from khubin.ears.listener import SENSES, Listener
from khubin.ears.recogniser import FILES
from khubin.ears.service import THREADS, VOICE
from khubin.ears.voice import FRAME, Voice
from khubin.host import models_dir
from khubin.wire import Child
from tests.pace import SLOW
from tests.test_ears_sounds import CLEAR_THE_CACHE, STOP_FIRST

CACHE = ("ล้าง cache ใน Chrome", "ล้าง cache ในโครง")         # the processor of a Mac rounds in another way, and now and then takes the name for a word
pytestmark = pytest.mark.skipif(any(not (models_dir() / "ears" / f).is_file() for f in (*FILES, VOICE)), reason="the speech model is not here")


def room(seconds, loud=30):
    """The faint noise of a quiet room."""
    return (np.random.default_rng(1).standard_normal(int(seconds * 16000)) * loud).astype("<i2")


class Ears:
    def __init__(self):
        self.events, self.sounds, self.log = [], [], []
        self.child = Child("ears", [sys.executable, "-m", "khubin.ears"], on_event=self.hear,
                           on_log=self.log.append, env={**os.environ, "PYTHONPATH": str(Path(__file__).parents[1])})

    def hear(self, event, p, sound):
        self.events.append((time.monotonic(), event, p))
        if sound:
            self.sounds.append((p["n"], sound))

    async def until(self, name, seconds=5.0, after=0.0):
        end = time.monotonic() + seconds
        while not (found := [(t, p) for t, e, p in self.events if e == name and t > after]):
            assert time.monotonic() < end, f"no {name}: {[x[1:] for x in self.events if x[1] != 'level'][-6:]} {self.log[-3:]}"
            await asyncio.sleep(0.01)
        return found[0]

    def listen(self, on=True):
        self.child.cast("listen", on=on, source="remote", mic="")

    async def play(self, *sounds):
        """In real time, 20 ms at a time. Returns when it began."""
        begin = time.monotonic()
        x = np.concatenate(sounds)
        for i in range(0, len(x), 320):
            self.child.cast("pcm", x[i:i + 320].tobytes())
            await asyncio.sleep(max(0, begin + (i + 320) / 16000 - time.monotonic()))
        return begin

    def said(self, after=0.0):
        return [(e, p.get("text")) for t, e, p in self.events if e in ("speech_start", "partial", "pause", "final") and t > after]

    def processor(self):
        f = Path(f"/proc/{self.child.proc.pid}/stat").read_text().rsplit(")", 1)[1].split()
        return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


def test_the_decoder_in_parts_gives_the_same_numbers_as_the_whole():
    """split.py takes it apart in memory; not one bit may change."""
    import onnxruntime as ort

    from khubin.ears.recogniser import _BOTH, _SOUND, _TEXT, _WIDE
    from khubin.ears.split import part

    whole = (models_dir() / "ears" / FILES[1]).read_bytes()
    run = lambda model, inputs: ort.InferenceSession(model, providers=["CPUExecutionProvider"]).run(None, inputs)
    r = np.random.default_rng(0)
    sound = r.standard_normal((3, 1024, 1)).astype(np.float32)
    text = {"targets": np.array([[5], [77], [2048]], np.int32), "input_states_1": r.standard_normal((2, 3, 640)).astype(np.float32),
            "input_states_2": r.standard_normal((2, 3, 640)).astype(np.float32)}
    odds, _, *state = run(whole, {"encoder_outputs": sound, "target_length": np.ones(3, np.int32), **text})
    a, = run(part(whole, {"encoder_outputs": ()}, {_SOUND: ("b", "t", _WIDE)}), {"encoder_outputs": sound})
    b, *state_of_part = run(part(whole, {k: () for k in text}, {_TEXT: ("b", "u", _WIDE), "output_states_1": (), "output_states_2": ()}), text)
    c, = run(part(whole, {_BOTH: ("n", _WIDE)}, {"outputs": ("n", "pieces")}), {_BOTH: (a + b)[:, 0]})
    assert np.array_equal(c, odds[:, 0, 0]) and all(np.array_equal(x, y) for x, y in zip(state, state_of_part))


def test_a_stop_over_a_television_and_one_from_far_away():
    """What "low" and "high" are there for. "normal" takes the first for a part of what the television says, and does not notice the second."""
    hearing, voice = Hearing(models_dir() / "ears", THREADS), Voice(models_dir() / "ears" / VOICE)

    def stops(sound, sense, noise=30):
        said = []
        ears = Listener(voice, lambda _e, *_sound, text="", **_p: said.append(text))
        ears.tune(600, sense, False)
        voice.forget()
        sound = ((sound + room(len(sound) / 16000, noise)).astype("<i2") / 32768).astype(np.float32)
        for i in range(0, len(sound), FRAME):
            ears.feed(sound[i:i + FRAME])
            while job := ears.job():
                ears.done(job, hearing.words(job))
        return any(quick.word_for(text) == "stop" for text in said)

    sentence = np.append(CLEAR_THE_CACHE * 0.09, np.zeros(2400))            # 21 dB quieter than whoever says stop
    television, at = np.append(np.tile(sentence, 2), np.zeros(16000)), len(sentence) * 3 // 4
    television[at:at + len(STOP_FIRST)] += STOP_FIRST
    alone = np.concatenate([np.zeros(8000), STOP_FIRST, np.zeros(16000)])
    assert stops(television, "low") and not stops(television, "normal")
    assert stops(0.009 * alone, "high", 20) and not stops(0.009 * alone, "normal", 20)
    assert all(stops(alone, sense) for sense in SENSES), "and in a quiet room everybody is heard"


async def test_the_whole_life_of_the_ears():
    t = time.monotonic()
    e = Ears()
    await e.child.start()
    hello = await e.child.call("hello")
    assert time.monotonic() - t < 2 * SLOW and hello["ready"] is False and hello["error"] is None
    try:
        await e.until("ready", 30)

        # a mixed sentence
        e.listen()
        for _ in range(SLOW):                               # the words so far are left out as long as the computer is behind, but not each time
            begin = await e.play(room(0.5), CLEAR_THE_CACHE, room(1.2))
            at, p = await e.until("final", after=begin)
            assert p["text"] in CACHE
            said = e.said(after=begin)
            assert said[0][0] == "speech_start" and said[-1][0] == "final" and [x[0] for x in said].count("final") == 1
            assert at - begin < 0.5 + len(CLEAR_THE_CACHE) / 16000 + 1.5 * SLOW, "the words are there when the silence is long enough"
            if any(x[0] == "partial" for x in said):
                break
        assert any(x[0] == "partial" for x in said)

        # "stop first": known before the silence is long enough for a final
        early = []
        for _ in range(SLOW):                               # a computer that has too much to do hears it late now and then, but not each time
            begin = await e.play(room(0.3), STOP_FIRST, room(1.0))
            await e.until("final", after=begin)
            words = [(t - begin, n, p["text"]) for t, n, p in e.events if t > begin and n in ("partial", "pause", "final")]
            early.append(words[-1][0] - next(t for t, n, text in words if quick.word_for(text) == "stop"))
            assert quick.word_for(words[-1][2]) == "stop"
            if early[-1] > 0.2:
                break
        assert early[-1] > 0.2, early

        # they want to think for longer, and the sound goes along to somebody who hears better
        e.child.cast("tune", end_ms=1200, sense="normal", sound=True)
        everything = np.concatenate([room(0.5), CLEAR_THE_CACHE, room(1.8)])
        begin = await e.play(everything)
        at, p = await e.until("final", after=begin)
        (n, sound), = e.sounds
        assert at - begin > 0.5 + len(CLEAR_THE_CACHE) / 16000 + 0.7 and n == p["n"], "with the usual end it is there after 0.4 s"
        assert sound in everything.tobytes() and len(CLEAR_THE_CACHE) < len(sound) / 2 < len(CLEAR_THE_CACHE) + 0.8 * 16000
        e.child.cast("tune", end_ms=600, sense="normal", sound=False)

        # switched off in the middle of a word
        begin = await e.play(room(0.3), CLEAR_THE_CACHE[:16000])
        e.listen(False)
        _, p = await e.until("final", after=begin)
        assert p["text"].startswith("ล้าง ")

        # nothing but noise
        e.listen()
        begin = await e.play(room(1.5, 300), np.where(np.arange(24000) % 4000 < 60, 12000, 0).astype("<i2"), room(0.5))
        assert e.said(after=begin) == []

        # at rest
        e.listen(False)
        await asyncio.sleep(0.3)
        if sys.platform.startswith("linux"):                # it can be asked how much a process works and holds
            before = e.processor()
            await asyncio.sleep(1.5)
            assert e.processor() - before <= 0.02
            assert int(Path(f"/proc/{e.child.proc.pid}/statm").read_text().split()[1]) * 4096 < 2e9
        assert not any(word in line for word in ("cache", "หยุด", "ล้าง") for line in e.log), "what was said is not in the log"

        # leaves at once, even in the middle of listening
        e.listen()
        await e.play(room(0.2), CLEAR_THE_CACHE[:12000])
        t = time.monotonic()
        await e.child.stop()
        assert time.monotonic() - t < 1 and e.child.proc.returncode == 0
    finally:
        await e.child.stop()


async def test_sound_that_comes_before_the_recogniser_is_ready():
    """At the very start, or after ten minutes without use: what is said while it loads is not lost."""
    e = Ears()
    await e.child.start()
    try:
        await e.child.call("hello")
        e.listen()
        for sound in (room(0.5), CLEAR_THE_CACHE, room(1.0), STOP_FIRST, room(1.0)):
            e.child.cast("pcm", sound.tobytes())
        await e.until("ready", 30)
        end = time.monotonic() + 10
        while [x[0] for x in e.said()].count("final") < 2:
            assert time.monotonic() < end, e.said()
            await asyncio.sleep(0.02)
        finals = [text for n, text in e.said() if n == "final"]
        assert finals[0] in CACHE and quick.word_for(finals[1]) == "stop"
        assert [n for n, _ in e.said() if n != "partial" and n != "pause"] == ["speech_start", "final", "speech_start", "final"]
    finally:
        await e.child.stop()
