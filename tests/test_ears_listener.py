"""How the ears cut sound into utterances: with a pretended voice detector and a recogniser that is told what to hear."""
import numpy as np
import pytest

from khubin.ears import listener as L
from khubin.ears.listener import Listener, Words
from khubin.ears.voice import FRAME


class FakeVoice:
    """Every frame is filled with its own number, so that a test can see what was listened to; silence has a minus."""

    def __init__(self):
        self.forgotten = 0

    def __call__(self, frame):
        return float(frame[0] >= 0)

    def forget(self):
        self.forgotten += 1


class NoShout:
    """The numbers in the frames would be very loud sounds; shouting has tests of its own, further below."""
    going_on, db = 0, 0.0
    __call__ = lambda self, frame: 0
    forget = lambda self: None


def frames(kind, n, start=1):
    """n frames of speech ("s") or silence (".")"""
    sign = 1 if kind == "s" else -1
    return np.concatenate([np.full(FRAME, sign * (start + i), np.float32) for i in range(n)])


class World:
    """A listener, and a recogniser that answers at once or when told to. It "hears" one letter per ten frames of speech."""

    def __init__(self, slow=False):
        self.events, self.slow, self.jobs, self.at = [], slow, [], 0
        self.told = []                                      # of each pause and final: the event, its words, its number, its sound
        self.cut = []                                       # words of a sentence that broke off
        self.voice = FakeVoice()
        self.l = Listener(self.voice, self.tell)
        self.l._shout = NoShout()
        self.nothing = False

    def tell(self, event, sound=None, *, text=None, n=0, cut=False):
        self.events.append((self.at, event, text))
        if event in ("pause", "final"):
            self.told.append((event, text, n, sound))
        if cut:
            self.cut.append(text)

    def hears(self, sound):
        speech = sound[::FRAME]
        return "" if self.nothing else " ".join(f"{int(x)}" for x in speech[speech > 0][::10])

    def answer(self, job, seconds=0.0):
        self.jobs.append(job)
        self.l.done(job, Words(self.hears(job.sound[job.cut:]), self.hears(job.sound[:job.cut]) if job.cut else ""), seconds)

    def work(self):
        while job := self.l.job():
            self.answer(job)

    def say(self, script):
        """ "s20 .10 s5": speech for 20 frames, silence for 10, speech for 5"""
        for part in script.split():
            for _ in range(int(part[1:])):
                self.at += 1
                self.l.feed(frames(part[0], 1, self.at))
                if not self.slow:
                    self.work()

    def names(self):
        return [e for _, e, _ in self.events]

    def last(self, name):
        return next(t for _, e, t in reversed(self.events) if e == name)


def test_one_sentence():
    w = World()
    w.say(".20 s40 .30")
    names = w.names()
    assert names[0] == "speech_start" and names[-2:] == ["pause", "final"]
    assert names.count("final") == names.count("pause") == names.count("speech_start") == 1 and "partial" in names
    assert w.last("final") == w.last("pause") == "21 31 41 51"
    assert not w.voice.forgotten


def test_times():
    w = World()
    w.say(".20 s40 .30")
    at = {e: a for a, e, _ in w.events}
    assert at["speech_start"] - 20 == L.SURELY
    assert at["pause"] - 60 == L.PAUSE == 8                     # 256 ms
    assert at["final"] - 60 == L.FINAL == 19                    # 608 ms
    first = next(a for a, e, _ in w.events if e == "partial")
    assert (first - 20) * L.MS <= 300


def test_the_beginning_of_the_word_is_kept():
    w = World()
    w.say(".40 s40 .30")
    before = w.jobs[0].sound.reshape(-1, FRAME)[:, 0]
    assert (before[:L.BEFORE] < 0).all() and before[L.BEFORE] == 41


def test_going_on_after_a_pause_makes_one_growing_utterance():
    w = World()
    w.say(".20 s20 .12 s20 .12 s20 .30")
    assert w.names().count("speech_start") == w.names().count("final") == 1 and w.names().count("pause") == 3
    pauses = [t for _, e, t in w.events if e == "pause"]
    assert pauses[1].startswith(pauses[0]) and pauses[2].startswith(pauses[1]) and w.last("final") == pauses[2]


def test_two_sentences_do_not_mix():
    w = World()
    w.say(".20 s30 .25 s30 .30")
    finals = [t for _, e, t in w.events if e == "final"]
    assert finals == ["21 31 41", "76 86 96"]
    assert [e for e in w.names() if e != "partial"] == ["speech_start", "pause", "final"] * 2


def test_a_slow_recogniser_keeps_the_order():
    """Everything is said before the first word is known: at the start the recogniser has to be loaded."""
    w = World(slow=True)
    w.say(".20 s30 .25 s30 .30 s30 .5")
    assert w.names() == ["speech_start"]
    w.work()
    assert [e for e in w.names() if e != "partial"] == ["speech_start", "final", "speech_start", "final", "speech_start"]
    assert [t for _, e, t in w.events if e == "final"] == ["21 31 41", "76 86 96"]


def test_words_for_an_old_silence_are_not_told_as_a_pause():
    w = World(slow=True)
    w.say(".20 s30 .4")
    job = w.l.job()
    assert job.still
    w.say(".2 s10")                     # they go on before the answer is there
    w.answer(job)
    w.say(".6")
    assert "pause" not in w.names()
    w.work()
    w.say(".3")
    assert w.names()[-1] == "pause" and w.last("pause") == "21 31 41 57"


def test_noise_without_words_says_nothing_and_is_not_worth_much_work():
    w = World()
    w.nothing = True
    w.say(".20 s300 .30")
    assert w.names() == ["speech_start"]
    assert len(w.jobs) < 300 / L.EVERY / 2
    assert max(len(j.sound) for j in w.jobs) < 6 * 16000        # and old noise is dropped


def test_a_knock_is_not_speech():
    w = World()
    w.say(".20 s1 .5 s1 .30")
    assert not w.events and not w.jobs


def test_a_very_short_word_is_told_with_its_beginning():
    w = World()
    w.say(".20 s2 .30")
    assert w.names() == ["speech_start", "partial", "pause", "final"] and w.last("final") == "21"


def test_words_that_vanish_again():
    w = World()
    w.say(".20 s30")
    assert w.names()[-1] == "partial"
    w.nothing = True
    w.say(".30")
    assert w.names()[-1] == "final" and w.last("final") == "", "whoever has heard the beginning must hear the end"
    w = World()
    w.say(".20 s30 .10")
    assert w.names()[-1] == "pause"
    w.nothing = True
    w.say("s5 .30")
    assert w.last("final") == "21 31 41", "somebody already works on it"


def test_switching_off_ends_the_sentence_with_what_was_said():
    w = World()
    w.say(".20 s30")
    w.l.finish()
    w.work()
    assert w.names()[-1] == "final" and w.last("final") == "21 31 41" and w.names().count("final") == 1
    w.l.finish()
    w.work()
    assert w.names().count("final") == 1
    w.say("s30 .30")
    assert w.names().count("final") == 2


def test_switching_off_in_silence_says_nothing():
    w = World()
    w.say(".20 s30 .30")
    n = len(w.events)
    w.say(".10")
    w.l.finish()
    w.work()
    assert len(w.events) == n


def test_cancel_forgets_the_sentence_and_the_rest_of_it():
    w = World()
    w.say(".20 s30")
    w.l.cancel()
    assert w.names()[-1] == "final" and w.last("final") == ""
    w.say("s20 .30")
    assert w.names().count("final") == 1, "the rest of the cancelled sentence is not a new one"
    w.say("s30 .30")
    assert w.names().count("final") == 2 and w.last("final").startswith("101")


def test_cancel_before_anything_was_told():
    w = World(slow=True)
    w.say(".20 s30")
    job = w.l.job()
    w.l.cancel()
    w.answer(job)
    assert w.names() == ["speech_start"]
    w.l.cancel()
    assert w.names() == ["speech_start"]


def test_a_lost_microphone_throws_half_a_sentence_away():
    w = World()
    w.say(".20 s30")
    w.l.cut_off()
    w.work()
    assert w.last("final") == ""


def test_a_lost_microphone_ends_a_sentence_that_is_already_worked_on():
    w = World()
    w.say(".20 s30 .10 s10")
    w.l.cut_off()
    w.work()
    assert w.last("final") == "21 31 41 61" and w.names().count("final") == 1


def test_a_lost_microphone_keeps_the_sentence_before():
    w = World(slow=True)
    w.say(".20 s30 .25 s30")
    w.l.cut_off()
    w.work()
    assert [t for _, e, t in w.events if e == "final"] == ["21 31 41"]


def test_a_long_speech_is_cut_at_a_silence():
    w = World()
    w.say(".20 s150 .7 s150 .7 s150 .7 s150 .30")
    assert w.names().count("final") == 1
    heard = [int(x) for x in w.last("final").split()]
    assert heard == sorted(heard) and len(set(heard)) == len(heard), "nothing twice, nothing out of order"
    assert 58 <= len(heard) <= 64
    assert max(len(j.sound) for j in w.jobs) / 16000 < 16.5
    cuts = [j for j in w.jobs if j.cut]
    assert cuts and all(j.sound[j.cut] < 0 for j in cuts), "cut in the silence, not in a word"


def test_an_endless_speech_without_any_silence():
    w = World()
    w.say(".20 s1500 .30")
    heard = [int(x) for x in w.last("final").split()]
    assert heard == sorted(heard) and len(heard) > 145
    assert max(len(j.sound) for j in w.jobs) / 16000 < 16.5


def test_after_a_minute_a_short_silence_ends_it():
    w = World()
    w.say(".20 " + "s60 .6 " * 40)
    assert w.names().count("final") == 1


def test_partials_come_often_at_first_and_never_take_more_than_half_of_the_time():
    w = World()
    w.say(".20 s100")
    at = [a for a, e, _ in w.events if e == "partial"]
    assert min(b - a for a, b in zip(at, at[1:])) >= L.OFTEN
    w = World(slow=True)
    asked = []
    for _ in range(200):
        w.say("s1")
        if job := w.l.job():
            asked.append(w.at)
            w.answer(job, 0.640)                                # 20 frames
    assert min(b - a for a, b in zip(asked, asked[1:])) >= 20


@pytest.mark.parametrize("sizes", [(1,), (160,), (511, 513), (4096,), (333, 1)])
def test_sound_may_come_in_any_portions(sizes):
    w = World()
    sound = np.concatenate([frames(".", 20, 1), frames("s", 40, 21), frames(".", 30, 61)])
    i = k = 0
    while i < len(sound):
        n = sizes[k % len(sizes)] if sizes != (1,) else 97
        w.l.feed(sound[i:i + n])
        w.work()
        i, k = i + n, k + 1
    assert w.last("final") == "21 31 41 51"


# ------------------------------------------------------------------ shouting


class DeafVoice:
    """A voice detector that takes everything for noise."""

    def __call__(self, frame):
        return 0.0

    def forget(self):
        pass


def bang(frames_of_it, words):
    """A loud sound in a quiet room, and what the recogniser makes of it -> events, jobs"""
    events, jobs = [], []
    ears = Listener(DeafVoice(), lambda e, *_sound, **p: events.append((e, p.get("text"))))
    rng = np.random.default_rng(0)
    quiet = lambda n: rng.standard_normal(n * FRAME).astype(np.float32) * 1e-3
    loud = rng.standard_normal(frames_of_it * FRAME).astype(np.float32) * 0.2
    for part in (quiet(40), loud, quiet(10)):
        for i in range(0, len(part), FRAME):
            ears.feed(part[i:i + FRAME])
            while job := ears.job():
                jobs.append(job)
                ears.done(job, Words(words))
    return events, jobs


def test_a_shout_that_is_no_speech_to_the_voice_detector():
    events, jobs = bang(12, "หยุด")
    assert events == [("speech_start", None), ("final", "หยุด")]
    assert len(jobs) == 1 and jobs[0].utterance.shout and jobs[0].still
    assert 12 * FRAME < len(jobs[0].sound) < 24 * FRAME


def test_a_shout_whose_second_word_is_noticed_is_heard_from_its_beginning():
    class Late(DeafVoice):
        frame = 0

        def __call__(self, f):
            self.frame += 1
            return float(self.frame > 64 and abs(f).max() > 0.1)        # the loud part has 30 frames, 24 go unnoticed

    ears = Listener(Late(), lambda e, *_sound, **p: None)
    quiet, loud = np.full(40 * FRAME, 1e-3, np.float32), np.full(30 * FRAME, 0.2, np.float32)
    ears.feed(np.concatenate([quiet, loud, quiet[:6 * FRAME]]))
    assert (ears.job().sound > 0.1).sum() == 30 * FRAME


def test_a_bang_that_is_no_word_says_nothing():
    events, jobs = bang(12, "")
    assert events == [] and len(jobs) == 1


@pytest.mark.parametrize("frames_of_it", [1, 4, 60, 200])
def test_knocks_and_long_noises_are_not_worth_a_look(frames_of_it):
    assert bang(frames_of_it, "หยุด") == ([], [])


def test_after_a_cancelled_sentence_its_words_are_not_heard_again():
    w = World()
    w.say(".20 s30")
    w.l.cancel()
    w.say("s5 .9 s30 .30")
    first = w.jobs[-1].sound.reshape(-1, FRAME)[:, 0]
    assert w.last("final").split()[0] == "65" and (first[first > 0] >= 65).all()


# ------------------------------------------------------------------ any order of things


def check_story(events):
    """speech_start, then any number of partial and pause, then exactly one final if there was any; never mixed."""
    is_open = told = False
    for _, e, text in events:
        if e == "speech_start":
            assert not told, "the one before has had no final"
            is_open, told = True, False
        elif e == "final":
            assert is_open
            is_open = told = False
        else:
            assert is_open and text, "words outside of an utterance"
            told = True
    assert not told, "an utterance was never closed"


@pytest.mark.parametrize("seed", range(150))
def test_any_order_of_things(seed):
    """Random speech and silence, a recogniser of random speed that is sometimes interrupted, switches at random."""
    r = np.random.default_rng(seed)
    w = World(slow=True)
    waiting = None
    for _ in range(60):
        what = r.random()
        if what < 0.86:
            w.say(f"{'s' if r.random() < 0.5 else '.'}{r.integers(1, 40 if r.random() < 0.7 else 5)}")
        elif what < 0.92:
            w.l.finish()
        elif what < 0.95:
            w.l.cancel()
        elif what < 0.97:
            w.l.cut_off()
        else:
            w.nothing = not w.nothing
        for _ in range(r.integers(0, 4)):
            if waiting and r.random() < 0.8:
                if waiting.still or r.random() < 0.8:       # work on a moment ago may be broken off
                    w.answer(waiting, r.random() / 3)
                waiting = None
            waiting = waiting or w.l.job()
    w.l.finish()
    if waiting:
        w.answer(waiting)
    w.work()
    check_story(w.events)
    assert not w.l._line and w.l.job() is None
    heard = [[int(x) for x in t.split()] for _, e, t in w.events if e == "final"]
    everything = sum(heard, [])
    assert everything == sorted(everything) and len(set(everything)) == len(everything), "nothing twice, nothing out of order"
