"""From the sound to what the AI is told, with somebody else listening: the real ears with their model, the real core, and a service on this computer that
is played (tests/ways/fake_hearing.py). The sound comes as it does from a phone, in real time. Without the speech model these tests are skipped."""
import asyncio
import sys
import time

import numpy as np

from khubin.core import app as A
from khubin.core.ways import hearers
from khubin.core.ways.transcribe import begun
from tests.pace import SLOW
from tests.test_app import running, seen, until  # noqa: F401  (running is a fixture)
from tests.test_ears_live import pytestmark, room  # noqa: F401  (skips without the model)
from tests.test_ears_sounds import CLEAR_THE_CACHE, STOP_FIRST
from tests.ways.fake_hearing import StandIn, Trouble

THEIRS = "ช่วยล้าง cache ของ Chrome ให้หน่อย"


class Speaker:
    """Somebody with a phone, and a server at home that they have chosen."""

    def __init__(self, app, service):
        self.app, self.service, self.phone, self.told = app, service, A.RemoteHub(app), []

    async def begins(self, monkeypatch, late):
        """late: seconds that the server takes for a sentence, from then on."""
        stub = A.App.helper_command
        monkeypatch.setattr(A.App, "helper_command", lambda app, name: [sys.executable, "-m", "khubin.ears"] if name == "ears" else stub(app, name))
        monkeypatch.setattr(hearers, "PORTS", {})
        hear = self.app.second.hear

        def noted(kind, sound=None, /, **p):
            self.told.append((time.monotonic(), kind, p.get("text", ""), len(sound or b"") / 32000))
            hear(kind, sound, **p)
        monkeypatch.setattr(self.app.second, "hear", noted)
        await self.app.restart("ears")
        await until(lambda: self.app.ears_ready, 40)
        self.app._on_ui("hearing", {"do": "connect", "way": "other", "address": self.service.address, "key": "", "model": "Systran/faster-whisper-small"}, None)
        await until(lambda: self.app.settings["hearing"]["way"] == "other", 10)
        self.service.asked.clear()
        self.phone.listen(True)
        await until(lambda: self.service.asked)         # it has not been asked for a while, and hears two words so that it loads its model
        await asyncio.sleep(0.2)
        self.service.asked.clear()
        self.service._late = late

    async def says(self, *sounds):
        """20 ms at a time. Returns when it began."""
        begin, x = time.monotonic(), np.concatenate(sounds)
        for i in range(0, len(x), 320):
            self.phone.pcm(x[i:i + 320].tobytes())
            await asyncio.sleep(max(0, begin + (i + 320) / 16000 - time.monotonic()))
        return begin


async def test_what_the_service_has_heard_is_what_the_ai_is_told(running, monkeypatch):  # noqa: F811
    async with StandIn("speaches", says=THEIRS) as service:
        me = Speaker(running, service)
        await me.begins(monkeypatch, late=0.7)
        running.answers[:] = ['done "ok"\n'] * 9
        await me.says(room(0.5), CLEAR_THE_CACHE, room(1.5))
        await until(lambda: running.session.log, 5 * SLOW)
        assert [x["asked"] for x in running.session.log] == [THEIRS]
        assert len(service.asked) == 1 and service.asked[0].fields["language"] == ["th"], "the short silence and the long one are one question"
        silence = len(service.asked[0].sound) / 32000 - len(CLEAR_THE_CACHE) / 16000
        assert 0 < silence < 1.0, "all of the sentence, a moment before it, and no more than a short silence behind it"
        bar = seen(running, "ui", "transcript")
        assert bar[-1] == {"text": THEIRS, "final": True} and THEIRS not in [p["text"] for p in bar[:-1] if not p["final"] and p.get("wait")]


async def test_what_leaves_is_what_they_have_said_and_nothing_else(running, monkeypatch):  # noqa: F811
    async with StandIn("speaches", says=THEIRS) as service:
        me = Speaker(running, service)
        await me.begins(monkeypatch, late=0)
        running.answers[:] = ['done "ok"\n'] * 9
        noise = np.random.default_rng(1).normal(0, 900, 32000).astype("<i2")
        said = np.concatenate([noise, room(0.6), CLEAR_THE_CACHE, room(1.5)])
        await me.says(said)
        await until(lambda: running.session.log, 5 * SLOW)
        begin, words = said.astype("<i2").tobytes().find(service.asked[0].sound) / 32000, 2.6
        assert len(service.asked) == 1 and 2.0 < begin < words, "bit by bit a piece of it, from a moment before the first word, and nothing of the noise"
        assert begin + len(service.asked[0].sound) / 32000 < words + len(CLEAR_THE_CACHE) / 16000 + 0.4, "and to a moment behind the last one"
        me.phone.listen(False)
        await me.says(CLEAR_THE_CACHE, room(1.0))
        me.phone.listen(True)
        running._on_ui("hearing", {"do": "disconnect", "way": "other"}, None)
        await until(lambda: running.settings["hearing"]["way"] == "own")
        await me.says(room(0.3), CLEAR_THE_CACHE, room(1.2))
        await until(lambda: len(running.session.log) > 1, 5 * SLOW)
        assert len(service.asked) == 1, "nothing when the microphone is off, and nothing after they have left"


async def test_stop_does_not_wait_for_the_service(running, monkeypatch):  # noqa: F811
    async with StandIn("speaches", says=THEIRS) as service:
        me = Speaker(running, service)
        await me.begins(monkeypatch, late=3.0)
        running.answers[:] = ["wait 30000\n"] * 9
        running.session.submit("do something long, please")
        await until(lambda: running.session.busy)
        begin = await me.says(room(0.3), STOP_FIRST, room(0.3))
        await until(lambda: not running.session.busy, 2 * SLOW)
        assert time.monotonic() - begin < 0.6 + len(STOP_FIRST) / 16000 + SLOW and not service.asked, "and nobody else has heard it"


async def test_a_sentence_that_waits_is_stopped_with_all_that_was_said(running, monkeypatch):  # noqa: F811
    async with StandIn("speaches", says=THEIRS) as service:
        me = Speaker(running, service)
        await me.begins(monkeypatch, late=2.0)
        await me.says(room(0.3), CLEAR_THE_CACHE, room(0.9))
        await until(lambda: running.second.waiting, 3 * SLOW)
        me.phone.stop()
        await until(lambda: running.session.log)
        assert not running.session.busy and running.session.log[-1]["result"] == "stopped"
        await asyncio.sleep(2.5)
        assert len(running.session.log) == 1, "the answer came afterwards, and changes nothing"


async def test_whoever_thinks_for_a_second_says_one_sentence_and_can_still_stop_it(running, monkeypatch):  # noqa: F811
    """A sentence ends after two seconds of silence, because they have set that. What the ears tell as two is one for the service. And when the ears ended it so
    late themselves, "stop" was its last word."""
    async with StandIn("speaches", says=THEIRS) as service:
        me = Speaker(running, service)
        await me.begins(monkeypatch, late=0.1)
        running.change("sentence_end_s", 2)
        running.answers[:] = ["wait 30000\n"] * 9
        await me.says(room(0.3), CLEAR_THE_CACHE, room(1.2), CLEAR_THE_CACHE, room(1.2))
        assert running.session.busy and running.session.begun_early
        whole = len(service.asked[-1].sound) / 32000
        assert whole > 2 * len(CLEAR_THE_CACHE) / 16000 and [k for _, k, *_ in me.told].count("final") == 2
        begin = await me.says(STOP_FIRST, room(0.3))
        await until(lambda: not running.session.busy, 2 * SLOW)
        assert time.monotonic() - begin < 0.6 + len(STOP_FIRST) / 16000 + SLOW and [x["result"] for x in running.session.log] == ["stopped"]


async def test_a_stranger_who_has_that_address_by_now_hears_nothing_of_them(running, monkeypatch):  # noqa: F811
    """Their microphone never closes by itself, and the laptop was carried into another network meanwhile."""
    async with StandIn("speaches", says=THEIRS) as service:
        me = Speaker(running, service)
        await me.begins(monkeypatch, late=0)
        running.change("mic_off_s", 0)
        now = time.time
        monkeypatch.setattr(time, "time", lambda: now() + 3 * 3600)
        service.trouble = [Trouble(404, "<h1>Not Found</h1>")] * 9
        running.answers[:] = ['done "ok"\n'] * 9
        await me.says(room(0.5), CLEAR_THE_CACHE, room(1.5))
        await until(lambda: running.session.log, 5 * SLOW)
        assert running.session.log[-1]["asked"] and service.asked and all(x.sound == begun() for x in service.asked), "it was asked for two words of ours first"
