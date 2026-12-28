"""The ears as the core sees them, message by message. The recogniser, the voice detector and the microphone are
pretended; test_ears_live.py runs the real ones."""
import json
import os
import threading
import time

import numpy as np
import pytest

from khubin import host
from khubin.ears import service as S
from khubin.ears.listener import Words
from khubin.ears.mic import Mic, NoMic
from khubin.ears.recogniser import Interrupted
from khubin.wire import Conn, encode

LOUD, QUIET = np.full(16000, 8000, "<i2"), np.zeros(16000, "<i2")       # a second each


class FakeVoice:
    def __init__(self, file):
        self.file = file

    def __call__(self, frame):
        return float(abs(frame).max() > 0.1)

    def forget(self):
        pass


class FakeHearing:
    """Hears one "word" for each quarter of a second of speech."""
    broken, slow = False, 0

    def __init__(self):
        self.broken_off = threading.Event()

    def words(self, job):
        if self.broken:
            self.broken = False
            raise MemoryError("no room")
        if self.slow and not job.still:
            self.broken_off.clear()
            if self.broken_off.wait(self.slow):
                raise Interrupted
        count = lambda x: " ".join(["word"] * int((abs(x) > 0.1).sum() // 4000))
        return Words(count(job.sound[job.cut:]), count(job.sound[:job.cut]))

    def break_off(self):
        self.broken_off.set()


class FakeRecorder:
    made = []

    def __init__(self, mic, heard, lost):
        self.mic, self.heard, self.lost, self.closed = mic, heard, lost, False
        FakeRecorder.made.append(self)

    def close(self):
        self.closed = True


class Core:
    """The other end of the pipe."""

    def __init__(self, folder, monkeypatch, *, load=None, mics=()):
        self.mics, self.hearing, self.loads, self.events, self.answers, self.sounds = list(mics), FakeHearing(), 0, [], {}, []

        def choose(wanted):
            if not self.mics:
                raise NoMic("no microphone is connected")
            return next((m for m in self.mics if m.id == wanted), self.mics[0])

        def plain_load(_self):
            self.loads += 1
            return self.hearing

        monkeypatch.setattr(S, "Voice", FakeVoice)
        monkeypatch.setattr(S, "microphones", lambda: (self.mics, ""))
        monkeypatch.setattr(S, "choose", choose)
        monkeypatch.setattr(S, "Recorder", FakeRecorder)
        monkeypatch.setattr(S.Service, "_load", load or plain_load)
        FakeRecorder.made = []
        from_core, self.to_ears = os.pipe()
        from_ears, to_core = os.pipe()
        self.service = S.Service(Conn(os.fdopen(from_core, "rb"), os.fdopen(to_core, "wb", buffering=0)), folder)
        self.thread = threading.Thread(target=self.service.run, daemon=True)
        self.thread.start()
        self._answers = os.fdopen(from_ears, "rb")
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        while line := self._answers.readline():
            m = json.loads(line)
            if "bin" in m:
                self.sounds.append((m["e"], m["p"]["n"], self._answers.read(m["bin"])))
            if "e" in m:
                self.events.append((m["e"], m["p"]))
            else:
                self.answers[m["id"]] = m

    def cast(self, event, data=None, **p):
        os.write(self.to_ears, encode({"e": event, "p": p}, data))

    def call(self, method, id_=1):
        os.write(self.to_ears, encode({"id": id_, "m": method, "p": {}}))
        self.until(lambda: id_ in self.answers)
        return self.answers.pop(id_)

    def until(self, done, seconds=5):
        end = time.monotonic() + seconds
        while not done():
            assert time.monotonic() < end, self.events[-8:]
            time.sleep(0.005)

    def names(self, *leave_out):
        return [e for e, _ in self.events if e not in ("level", *leave_out)]

    def wait_for(self, name, count=1):
        self.until(lambda: self.names().count(name) >= count)
        return [p for e, p in self.events if e == name][count - 1]

    def said(self, count=1):
        """The words of a finished sentence that nothing has cut off."""
        p = self.wait_for("final", count)
        assert set(p) == {"text", "n"}
        return p["text"]

    def recorder(self, number=0):
        self.until(lambda: len(FakeRecorder.made) > number)
        return FakeRecorder.made[number]

    def pcm(self, *sounds, pause=0.0):
        """in packets of 20 ms, as the phone sends them; pause: seconds between them (0: all at once, as after a stutter)"""
        for sound in sounds:
            for i in range(0, len(sound), 320):
                self.cast("pcm", sound[i:i + 320].tobytes())
                time.sleep(pause)

    def settled(self):
        """everything sent so far has been dealt with"""
        self.call("hello", 99)
        time.sleep(0.05)


@pytest.fixture
def folder(tmp_path):
    for f in (*S.FILES, S.VOICE):
        (tmp_path / f).write_bytes(b"x")
    return tmp_path


def test_hello_does_not_wait_for_the_recogniser(folder, monkeypatch):
    go = threading.Event()

    def slow(_self):
        go.wait(5)
        return FakeHearing()

    core = Core(folder, monkeypatch, load=slow, mics=[Mic("m1", "Headset")])
    t = time.monotonic()
    r = core.call("hello")["r"]
    assert time.monotonic() - t < 1
    assert r["ready"] is False and r["error"] is None and r["engine"] == "Pruksa v3.0" and r["mics"] == [{"id": "m1", "name": "Headset"}]
    go.set()
    core.wait_for("ready")
    assert core.call("hello")["r"]["ready"] is True


def test_hello_is_the_first_thing_said(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.until(lambda: core.service._worker.loaded)
    time.sleep(0.05)
    assert core.events == []
    assert core.call("hello")["r"]["ready"] is True
    assert core.events == []


def test_missing_model_files(folder, monkeypatch):
    (folder / "encoder_int8.onnx").unlink()
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Headset")])
    r = core.call("hello")["r"]
    assert r["ready"] is False and r["error"] == "engine" and "encoder_int8.onnx" in r["msg"] and host.TEXTS["models_fix"][1] in r["msg"], "and what to do about it"
    core.cast("listen", on=True, source="mic", mic="")
    assert core.wait_for("trouble")["code"] == "engine" and not FakeRecorder.made and core.loads == 0


def test_a_model_that_cannot_be_loaded(folder, monkeypatch):
    def bad(_self):
        raise ValueError("this is no model")

    core = Core(folder, monkeypatch, load=bad)
    core.until(lambda: core.service._error)
    r = core.call("hello")["r"]
    assert r["error"] == "engine" and "this is no model" in r["msg"]


def test_a_sentence_from_the_phone(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.call("hello")
    core.cast("listen", on=True, source="remote", mic="")
    core.pcm(QUIET, LOUD, QUIET, pause=0.002)
    core.wait_for("final")
    core.settled()
    names = core.names("ready")
    assert names[0] == "speech_start" and names[-2:] == ["pause", "final"] and "partial" in names
    assert core.said() == "word word word word" and names.count("final") == 1
    levels = [p["v"] for e, p in core.events if e == "level"]
    assert 3 * 14 <= len(levels) <= 3 * 16 and min(levels) == 0 and max(levels) > 0.8


def test_the_end_of_a_sentence_does_not_wait_for_words_of_its_middle(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.until(lambda: core.service._worker.loaded)
    core.call("hello")
    core.hearing.slow = 3
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD, QUIET, pause=0.002)
    t = time.monotonic()                        # not before: a pause of 2 ms takes 10 on a Mac
    assert core.said() == "word word word word"
    assert time.monotonic() - t < 2 and "pause" in core.names()


def test_switching_off_ends_the_sentence(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.call("hello")
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD)
    core.cast("listen", on=False)
    assert core.said() == "word word word word"
    core.pcm(LOUD, QUIET)
    core.settled()
    assert core.names().count("final") == 1, "nobody listens any more"
    assert core.events[-1][0] != "level" or core.events[-1][1]["v"] == 0


def test_a_line_that_went_dead_in_the_middle_of_a_sentence(folder, monkeypatch):
    monkeypatch.setattr(S, "STUTTER", 0.1)
    core = Core(folder, monkeypatch)
    core.call("hello")
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD)
    core.wait_for("partial")
    core.settled()
    time.sleep(0.15)
    core.cast("listen", on=False)
    assert core.said() == ""


def test_cancel(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.call("hello")
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD)
    core.wait_for("partial")
    core.cast("cancel")
    assert core.said() == ""
    core.pcm(LOUD, QUIET, LOUD, QUIET)
    assert core.said(2) == "word word word word"


def test_a_sample_cut_in_two(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.call("hello")
    core.cast("listen", on=True, source="remote")
    raw = np.concatenate([QUIET, LOUD, QUIET]).tobytes()
    for i in range(0, len(raw), 641):
        core.cast("pcm", raw[i:i + 641])
    assert core.said() == "word word word word"


def test_a_microphone(folder, monkeypatch):
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Built in"), Mic("m2", "Headset")])
    core.call("hello")
    core.cast("listen", on=True, source="mic", mic="m2")
    assert core.wait_for("mic") == {"id": "m2", "name": "Headset", "missing": ""}
    recorder = core.recorder()
    core.pcm(LOUD)                              # sound from a phone does not count now
    for sound in (QUIET, LOUD, QUIET):
        recorder.heard(sound.tobytes())
    assert core.said() == "word word word word"
    core.cast("listen", on=False)
    core.until(lambda: recorder.closed)


def test_a_chosen_microphone_that_is_gone(folder, monkeypatch):
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Built in")])
    core.call("hello")
    core.cast("listen", on=True, source="mic", mic="m7")
    assert core.wait_for("mic") == {"id": "m1", "name": "Built in", "missing": "m7"}
    assert "trouble" not in core.names()


def test_a_microphone_that_the_system_does_not_let_us_use(folder, monkeypatch):
    """The switch of macOS or Windows. Some systems say so when they are asked for a list, others only when somebody listens."""
    def denied(*_):
        raise NoMic("the person has not allowed it", denied=True)
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Built in")])
    assert core.call("hello")["r"]["denied"] is False
    monkeypatch.setattr(S, "Recorder", denied)
    core.cast("listen", on=True, source="mic", mic="")
    assert core.wait_for("trouble") == {"code": "mic_denied", "msg": "the person has not allowed it"}
    monkeypatch.setattr(S, "microphones", denied)
    r = core.call("hello")["r"]
    assert r["denied"] is True and r["mics"] == [] and r["error"] is None


def test_no_microphone(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    assert core.call("hello")["r"]["mics"] == []
    core.cast("listen", on=True, source="mic", mic="")
    assert core.wait_for("trouble")["code"] == "no_mic"
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD, QUIET)
    core.wait_for("final")


@pytest.mark.parametrize("any_sound, code", [(True, "mic_lost"), (False, "no_mic")])
def test_a_microphone_that_disappears(folder, monkeypatch, any_sound, code):
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Headset")])
    core.call("hello")
    core.cast("listen", on=True, source="mic", mic="")
    core.wait_for("mic")
    recorder = core.recorder()
    if any_sound:
        recorder.heard(QUIET.tobytes() + LOUD.tobytes())
        core.wait_for("partial")
    recorder.lost(any_sound, "Entity killed")
    assert core.wait_for("trouble") == {"code": code, "msg": "Entity killed"}
    names = core.names("ready", "mic")
    assert names[-1] == "trouble" and (not any_sound or names[-2] == "final")
    core.cast("listen", on=False)               # what the core does then
    core.cast("listen", on=True, source="mic", mic="")
    assert core.recorder(1)


def test_changing_the_microphone_while_listening(folder, monkeypatch):
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Built in"), Mic("m2", "Headset")])
    core.call("hello")
    core.cast("listen", on=True, source="mic", mic="m1")
    core.wait_for("mic")
    core.cast("listen", on=True, source="mic", mic="m2")
    assert core.wait_for("mic", 2)["id"] == "m2"
    assert core.recorder(0).closed and not core.recorder(1).closed


def test_trouble_while_listening_is_told_and_repaired(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.until(lambda: core.service._worker.loaded)
    core.call("hello")
    core.hearing.broken = True
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD, QUIET)
    assert core.wait_for("trouble")["code"] == "engine"
    core.wait_for("ready")
    assert core.loads == 2
    core.pcm(LOUD, QUIET)
    assert core.wait_for("final", 1)["text"]


def test_the_recogniser_is_put_away_and_fetched_again(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.until(lambda: core.service._worker.loaded)
    core.call("hello")
    core.service._worker._forget_after = 0.1
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD, QUIET)
    core.wait_for("final")
    time.sleep(0.3)
    assert core.service._worker.loaded, "not while the microphone is on"
    core.cast("listen", on=False)
    core.until(lambda: not core.service._worker.loaded)
    assert core.call("hello")["r"]["ready"] is True, "it comes back by itself"
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD, QUIET)
    assert core.said(2) == "word word word word", "what was said meanwhile is not lost"
    assert core.loads == 2 and "ready" not in core.names()


def test_the_sound_goes_along_when_it_is_wanted(folder, monkeypatch):
    """Bit by bit as it came in: from before the first word to a quarter of a second after the last."""
    core = Core(folder, monkeypatch)
    core.call("hello")
    core.cast("tune", end_ms=600, sense="normal", sound=True)
    core.cast("listen", on=True, source="remote")
    voice = np.random.default_rng(0).integers(-32768, 32767, 16000).astype("<i2")
    everything = np.concatenate([QUIET, voice, QUIET]).tobytes()
    for i in range(0, len(everything), 641):
        core.cast("pcm", everything[i:i + 641])
    p = core.wait_for("final")
    core.settled()
    (event, n, sound), = core.sounds
    assert n == p["n"] and voice.tobytes() in sound and sound in everything
    assert 32000 + 2 * 13 * 512 <= len(sound) <= 32000 + 2 * (13 + 8 + 2) * 512
    core.cast("tune", end_ms=600, sense="normal", sound=False)
    core.pcm(LOUD, QUIET)
    core.wait_for("final", 2)
    core.settled()
    assert len(core.sounds) == 1


def test_tuning_opens_and_closes_nothing_and_counts_at_once(folder, monkeypatch):
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Headset")])
    core.call("hello")
    core.cast("tune", end_ms=600, sense="low", sound=False)
    core.settled()
    assert not FakeRecorder.made and core.names("ready") == []
    core.cast("listen", on=True, source="mic", mic="")
    recorder = core.recorder()
    core.cast("tune", end_ms=1500, sense="normal", sound=False)
    core.settled()
    for sound in (QUIET, LOUD, QUIET, LOUD, QUIET):         # a second to think is no end any more
        recorder.heard(sound.tobytes())
    core.settled()
    assert "final" not in core.names() and core.names().count("pause") and len(FakeRecorder.made) == 1 and not recorder.closed
    recorder.heard(QUIET.tobytes())
    assert core.said() == "word word word word word word word word"


def test_leaves_when_the_core_is_gone(folder, monkeypatch):
    core = Core(folder, monkeypatch, mics=[Mic("m1", "Headset")])
    core.call("hello")
    core.cast("listen", on=True, source="mic", mic="")
    recorder = core.recorder()
    os.close(core.to_ears)
    core.thread.join(3)
    assert not core.thread.is_alive() and recorder.closed


def test_unknown_requests_are_refused_and_unknown_events_ignored(folder, monkeypatch):
    core = Core(folder, monkeypatch)
    core.cast("dance")
    assert core.call("sing")["err"] == "unknown"
    assert core.call("hello")["ok"]


def test_nothing_that_was_said_reaches_the_log(folder, monkeypatch, capfd):
    core = Core(folder, monkeypatch)
    core.call("hello")
    core.cast("listen", on=True, source="remote")
    core.pcm(QUIET, LOUD, QUIET)
    core.wait_for("final")
    assert "word" not in capfd.readouterr().err
