"""What `tune` changes: how much silence ends a sentence, how readily something is taken for a voice, and the sound that comes along with the words."""
import hashlib
import random

import numpy as np
import pytest

from khubin.ears import listener as L
from khubin.ears.listener import Listener, Words
from khubin.ears.voice import FRAME
from tests.test_ears_listener import World, check_story
from tests.test_ears_sounds import CLEAR_THE_CACHE, STOP_FIRST

# ------------------------------------------------------------------ "normal" is what the ears did before they could be tuned


class Told:
    """A voice detector that says what it was told to."""

    def __init__(self, odds):
        self.odds = iter(odds)

    def __call__(self, _frame):
        return next(self.odds)

    def forget(self):
        pass


def number(sound):
    return round(float(sound[0]) * 2 ** 20)


def life(seed):
    """Speech, silence and all between them, quiet and loud, for any time; every third one talks on and on. The first sample of a frame is its number."""
    r = random.Random(seed)                             # of all that it can do only random() stays the same with every Python
    pick = lambda *of: of[int(r.random() * len(of))]
    odds, loud = [], []
    while len(odds) < 700 if seed % 3 else len(odds) < 5000:
        n, usual, other = pick(1, 2, 3, 5, 8, 12, 19, 20, 40, 90), *(pick(0, 10, 14, 15, 16, 34, 35, 36, 49, 50, 51, 80, 100) for _ in "ab")
        if not seed % 3:
            n, usual, other = (pick(1, 2, 4, 5, 6, 12), 0, 15) if odds and odds[-1] > .3 else (pick(20, 60, 250), 80, 49)
        odds += [pick(usual, usual, usual, other) / 100 for _ in range(n)]
        loud += [pick(.0005, .005, .05, .5)] * n
    sound = np.repeat(np.array(loud, np.float32), FRAME)
    sound[::FRAME] = np.arange(1, len(loud) + 1) / 2 ** 20
    return sound, odds


def everything(ears, sound, odds, seed):
    """All that can be seen of a listener from outside, and when. The recogniser is late now and then, and some play with the switches."""
    r = random.Random(1000 + seed)
    pick = lambda *of: of[int(r.random() * len(of))]
    seen, job, due, at = [], None, 0, 0
    l = ears(Told(odds), lambda event, *_sound, **p: seen.append((at, event, p.get("text"), p.get("cut", False))))
    words = lambda x: "" if not len(x) or number(x) % 5 == 0 else f"{number(x)}+{len(x)}"

    def work(at_once=False):
        nonlocal job, due
        while job is None or at >= due or at_once:
            if job:
                l.done(job, Words(words(job.sound[job.cut:]), words(job.sound[:job.cut])), .1)
            if not (job := l.job()):
                return
            seen.append((at, job.still, number(job.sound), len(job.sound), job.cut))
            due = at + FRAME * pick(0, 0, 1, 3, 12)

    while at < len(sound):
        n = pick(512, 512, 512, 160, 900)
        l.feed(sound[at:at + n])
        at += n
        work()
        if seed % 3 and r.random() < .002:
            pick(l.finish, l.finish, l.cancel, l.cut_off)()
    l.finish()
    work(at_once=True)
    return seen


def mark(seen):
    return hashlib.sha256(repr(seen).encode()).hexdigest()[:6]


# Both were recorded with the listener as it was before `tune` came. Whoever changes what "normal" means on purpose records them anew.
ALWAYS = """7a95eb d40716 67919e 787cc2 1151fe e8d0b8 d2a8e4 ae9cfa b05658 dc1801 31fcb4 3fb2b7
            aa09ab 2d8133 21a7ad 5f3a50 cf7851 146c78 0c35f8 19ab67 16f89e 9fe088 b296e2 aa230a""".split()
# What the voice detector says to "หยุดก่อน", a second of silence and "ล้าง cache ใน Chrome" in a quiet room, frame by frame in hundredths ...
ODDS = """14 5 2 2 1 1 1 1 1 1 1 1 1 1 1 12 9 66 97 99 99 92 91 74 68 34 16 52 98 100 99 99 99 100 100 98 91 55 19 8 8 5 4 3 3 2 2 2 2 2 2 2 2 1 1 1 1 1 1 1 1 0
          1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 60 99 99 100 100 100 100 100 100 100 100 98 96 96 97 99 100 100 99 100 100 100 100 100 99 91 52 6 41 100
          100 100 100 100 100 99 97 100 100 100 100 100 100 100 100 100 100 98 50 3 1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0"""
# ... and what the listener makes of it. 24>21: at the 24th frame it wants to know what the last 21 were; 39>36.: the same in a silence
SPOKEN = """19 speech_start 24>21 26>23. 29>26 34>31 39>36. 45 pause 56 final
            85 speech_start 90>21 95>26 100>31 105>36 110>41. 111>42 116>47 121>52 129>60 132>63. 139 pause 150 final"""


@pytest.mark.parametrize("tuned", [False, True])
def test_normal_does_what_the_ears_always_did(tuned):
    def ears(*a):
        l = Listener(*a)
        if tuned:
            l.tune(600, "normal", True)
        return l
    assert [mark(everything(ears, *life(n), n)) for n in range(24)] == ALWAYS
    said, l = [], ears(Told(int(n) / 100 for n in ODDS.split()), lambda event, *_sound, **p: event != "partial" and said.append(f"{at} {event}"))
    sound = np.concatenate([np.zeros(8000), STOP_FIRST, np.zeros(16000), CLEAR_THE_CACHE, np.zeros(16000)]).astype(np.float32) / 32768 + .001
    for at in range(len(sound) // FRAME):
        l.feed(sound[at * FRAME:(at + 1) * FRAME])
        while job := l.job():
            said.append(f"{at}>{len(job.sound) // FRAME}{'.' * job.still}")
            l.done(job, Words("words"))
    assert " ".join(said) == " ".join(SPOKEN.split())


# ------------------------------------------------------------------ how much silence ends a sentence


def tuned(end_ms=600, sense="normal", sound=False, slow=False):
    w = World(slow=slow)
    w.l.tune(end_ms, sense, sound)
    return w


@pytest.mark.parametrize("end_ms, frames", [(400, 13), (600, 19), (1500, 47), (3000, 94)])
def test_so_much_silence_ends_a_sentence(end_ms, frames):
    w = tuned(end_ms)
    w.say(".20 s40 .100")
    at = {e: a - 60 for a, e, _ in w.events}
    assert at["pause"] == L.PAUSE == 8 and at["final"] == frames and frames * L.MS >= end_ms, "never before the time is over, and the pause stays where it is"


def test_who_thinks_for_almost_three_seconds_goes_on_with_the_same_sentence():
    w = tuned(3000)
    w.say(".20 s20 .93 s20 .93 s20 .100")
    assert w.names().count("speech_start") == w.names().count("final") == 1 and w.names().count("pause") == 3
    assert w.last("final") == "21 31 134 144 247 257"


def test_the_next_sentence_after_a_long_end_has_nothing_of_the_one_before():
    w = tuned(3000)
    w.say(".20 s30 .94 s30 .94")
    heard = np.abs(w.jobs[-1].sound[::FRAME])
    assert heard[0] == 145 - L.BEFORE and w.last("final") == "145 155 165"


def test_also_with_a_long_end_a_short_silence_ends_it_after_a_minute():
    w = tuned(3000)
    w.say(".20 " + "s60 .6 " * 30)
    assert [a for a, e, _ in w.events if e == "final"] == [20 + 29 * 66 - 6 + L.GAP]


@pytest.mark.parametrize("speech", [15, 270])
def test_however_long_the_end_is_the_recogniser_gets_a_short_silence(speech):
    """It is busy, or still being loaded. "หยุด" with three seconds of silence behind it is no command to it any more, but a sentence like others."""
    w = tuned(3000, slow=True)
    w.say(f".20 s{speech} .90")
    w.work()
    job = w.jobs[-1]
    assert job.still and np.abs(job.sound[-FRAME]) == 20 + speech + L.FINAL and job.cut < len(job.sound) - FRAME
    w.say(".4")
    assert w.names()[-1] == "final" and w.last("final").split()[-1] == f"{21 + (speech - 1) // 10 * 10}"


def test_a_word_after_much_noise_is_not_thrown_away_with_it():
    """The recogniser is still busy with the noise, and says that it was nothing, when a word has been said and a long silence has begun."""
    for end_ms, silence in ((600, 18), (3000, 90)):
        w = tuned(end_ms, slow=True)
        w.nothing = True
        w.say(".20 s200")
        job = w.l.job()
        w.say(f"s20 .{silence}")
        w.answer(job)
        w.nothing = False
        w.work()
        assert w.names()[-1] == "pause" and len([x for x in w.last("pause").split() if 221 <= int(x) <= 240]) == 2, end_ms


# ------------------------------------------------------------------ how readily something is taken for a voice


@pytest.mark.parametrize("sense, speech, sure", [("low", .35, .5), ("normal", .35, .5), ("high", .12, .3)])
def test_what_is_taken_for_a_voice(sense, speech, sure):
    def hears(p, n):
        """Does it want to know what this was, and does it say that somebody speaks?"""
        told = []
        ears = Listener(Told([0] * 20 + [p] * n + [0] * 9), lambda event, *_a, **_p: told.append(event))
        ears.tune(600, sense, False)
        ears.feed(np.zeros((29 + n) * FRAME, np.float32))
        return ears.job() is not None, told == ["speech_start"]
    assert hears(speech, 2) == hears(sure - .01, 60) == (True, False) and hears(sure, 3) == (True, True)
    assert hears(speech - .01, 60) == hears(1, 1) == (False, False)


class Company(World):
    """There is somebody else in the room. say("A40 b60"): somebody speaks for 40 frames, and then another, 20 dB quieter. c is a bang."""

    def __init__(self, sense="low"):
        super().__init__()
        self.l.tune(600, sense, False)

    def say(self, script):
        for part in script.split():
            self.l._shout.db = {"A": -20, "a": -29, "B": -5, "b": -40, "c": -10}.get(part[0], -70)
            super().say(part if part[0] == "." else f"s{part[1:]}")

    def finals(self):
        return [text for _, e, text in self.events if e == "final"]


def test_a_television_does_not_keep_a_sentence_open():
    w = Company()
    w.say(".20 A40 b80")
    assert w.finals()[0].startswith("21 31 41 51") and [a for a, e, _ in w.events if e == "final"] == [60 + L.LATELY - 1 + 19]
    w = Company("normal")
    w.say(".20 A40 b80")
    assert not w.finals(), "which is why there is another way to listen"


def test_who_speaks_softer_in_the_middle_of_a_sentence_is_still_the_same():
    w = Company()
    w.say(".20 A20 a60 A20 .30")
    assert w.finals() == ["21 31 41 51 61 71 81 91 101 111"]


def test_who_gets_louder_by_and_by_goes_on_with_the_same_sentence():
    w = Company()
    w.say(".20")
    for w.l._shout.db in range(-45, -10):
        World.say(w, "s2")
    w.say(".30")
    assert len(w.finals()) == 1 and w.finals()[0].startswith("21 31 41")


def test_who_speaks_up_over_a_television_is_heard_alone():
    """Otherwise a "หยุด" would only be a word in the sentence of the television, and nobody would stop."""
    w = Company()
    w.say(".20 b100 A12 b60")
    first = 121 - L.BEFORE // 2                             # their soft beginning is there too
    assert w.finals()[1] == f"{first} {first + 10} {first + 20}"
    assert [e for e in w.names() if e != "partial"][:5] == ["speech_start", "final", "speech_start", "pause", "final"]
    w = Company()
    w.say(".20 A40 .30 b100")
    before = len(w.events)
    w.say("A12 b60")
    assert w.names()[before:][0] == "speech_start" and len(w.finals()) == 2, "now it is known who speaks here, and nothing is told of the television"
    w.say("b100")
    w.slow = True
    w.say("A5")
    assert w.l.job() is None, "and nobody listens to the rest of it first: a stop must not wait"


def test_a_bang_in_the_middle_of_a_sentence_cuts_it_in_two_and_costs_no_word():
    w = Company()
    w.say(".20 A40 c2 A40 .30")
    first = 61 - L.BEFORE // 2
    assert w.finals() == ["21 31 41 51", " ".join(str(first + 10 * i) for i in range(5))]
    assert w.cut == ["21 31 41 51"], "but half a sentence approves nothing"


def test_after_somebody_has_spoken_only_a_stop_counts_from_the_others():
    w = Company()
    w.say(".20 A40 .30")
    before = len(w.events)
    w.say("b60 .30 b200 .30")
    assert len(w.events) == before, "neither words nor the news that somebody speaks: the microphone may well switch itself off"
    w.hears = lambda _sound: "หยุด"
    w.say("b12 .30")
    assert w.names()[before:][0] == "speech_start" and w.finals()[-1] == "หยุด"
    w = Company()
    w.say(".20 A40 .30 a40 .30")
    assert len(w.finals()) == 2, "nobody speaks equally loud all the time"


def test_who_has_shouted_is_understood_when_they_speak_normally_again():
    w = Company()
    w.say(".20 B25 .30 A40 .30")
    assert len(w.finals()) == 2


def test_switched_off_while_the_television_talks():
    """That is no order either. But the next microphone may be further away, so it begins anew."""
    w = Company()
    w.say(".20 A40 .30 b40")
    before = len(w.events)
    w.l.finish()
    w.work()
    assert len(w.events) == before
    w.say(".20 b40 .30")
    assert len(w.finals()) == 2


# ------------------------------------------------------------------ the number of a silence


def test_a_pause_and_the_end_of_the_same_silence_have_one_number():
    w = World()
    w.say(".20 s20 .12 s20 .12 s20 .30 s30 .30")
    kinds, _, n, _ = zip(*w.told)
    assert kinds == ("pause", "pause", "pause", "final", "pause", "final")
    assert n[0] < n[1] < n[2] == n[3] < n[4] == n[5], "a new one each time when they have gone on"


def test_who_switches_off_in_a_pause_ends_that_silence_and_in_a_word_another():
    for more, same in (("", True), ("s5", False)):
        w = World()
        w.say(f".20 s30 .10 {more}")
        w.l.finish()
        w.work()
        (pause, *_, n, _), (final, *_, m, _) = w.told
        assert (pause, final) == ("pause", "final") and (n == m) is same


# ------------------------------------------------------------------ the sound that goes along


def frames_of(sound):
    """The numbers of its frames, as World has given them; silence counts too."""
    return [abs(int(x)) for x in sound[::FRAME]]


def test_nobody_gets_the_sound_who_has_not_asked_for_it():
    w = World()
    w.say(".20 s40 .30 s600 .30")
    assert len(w.told) == 4 and all(sound is None for *_, sound in w.told)


@pytest.mark.parametrize("script", ["s40", "s20 .12 s20", "s150 .7 s150 .7 s150 .7 s150", "s1500", "s40 .5 " * 20 + "s9"])
def test_the_whole_sentence_goes_along_once_however_long_it_is(script):
    w = tuned(sound=True)
    w.say(f".20 {script} .30")
    n = sum(int(part[1:]) for part in script.split())
    (pause, _, a, sound), (final, _, b, none) = w.told[-2:]
    assert (pause, final) == ("pause", "final") and a == b and none is None
    assert frames_of(sound) == list(range(21 - L.BEFORE, 21 + n + L.PAUSE)), "from its soft beginning to a quarter of a second after the last word"


def test_who_goes_on_after_a_pause_gives_all_of_it_again():
    w = tuned(sound=True)
    w.say(".20 s30 .12 s30 .30")
    assert [frames_of(s)[-1] for *_, s in w.told if s is not None] == [58, 100] and {frames_of(s)[0] for *_, s in w.told if s is not None} == {8}


def test_a_final_whose_pause_came_too_late_brings_the_sound_itself():
    w = tuned(3000, sound=True, slow=True)
    w.say(".20 s30 .94")
    w.work()
    (event, _, _, sound), = w.told
    assert event == "final" and frames_of(sound) == list(range(8, 59)), "and no more silence than a pause would have"


def test_noise_before_the_first_word_stays_here():
    """Music for ten seconds, and then somebody speaks: nobody else is to hear what we could make nothing of ourselves."""
    w = tuned(sound=True)
    w.nothing = True
    w.say(".20 s320")
    w.nothing = False
    w.say("s300 .30")
    sound = frames_of(w.told[0][3])
    assert 150 < sound[0] < 341 and sound == list(range(sound[0], 649)), "a little of it is still there: what we were listening to when the words came"


@pytest.mark.parametrize("quiet, rest, last", [(0, 200, 200), (4, 200, 200), (8, 200, 0), (12, 511, 0)])
def test_switched_off_in_the_middle_of_everything(quiet, rest, last):
    """The rest of a frame belongs to a word, or else to a silence that is not to become longer than that of a pause."""
    w = tuned(sound=True, slow=True)
    w.say(f".20 s30 .{quiet}" if quiet else ".20 s30")
    w.l.feed(np.full(rest, -7, np.float32))
    w.l.finish()
    w.work()
    (event, text, _, sound), = w.told
    assert event == "final" and text == "21 31 41" and len(sound) == (L.BEFORE + 30 + min(quiet, L.PAUSE)) * FRAME + last


def test_what_does_not_count_brings_no_sound():
    for end in ("cancel", "cut_off"):
        w = tuned(sound=True)
        w.say(".20 s30")
        getattr(w.l, end)()
        w.work()
        assert [(e, text, sound) for e, text, _, sound in w.told] == [("final", "", None)]
    w = tuned(sound=True)
    w.say(".20 s30 .10 s30")
    w.l.cut_off()                       # somebody works on it already, so it counts as far as it goes
    w.work()
    assert [e for e, *_ in w.told] == ["pause", "final"] and w.told[0][2] < w.told[1][2] and frames_of(w.told[1][3]) == list(range(8, 91))


def test_two_sentences_in_the_line_have_a_sound_each():
    w = tuned(sound=True, slow=True)
    w.say(".20 s30 .25 s30 .30")
    w.work()
    assert [e for e, *_ in w.told] == ["final", "final"] and w.told[0][2] < w.told[1][2]
    assert [(frames_of(s)[0], frames_of(s)[-1]) for *_, s in w.told] == [(8, 58), (76 - L.BEFORE, 113)]


def test_a_shout_brings_its_sound():
    told, r = [], np.random.default_rng(0)
    ears = Listener(Told([0.0] * 62), lambda e, sound=None, **p: told.append((e, p.get("text"), p.get("n"), sound)))
    ears.tune(600, "normal", True)
    room, loud = r.standard_normal(62 * FRAME).astype(np.float32) * 1e-3, slice(40 * FRAME, 52 * FRAME)
    room[loud] *= 200
    ears.feed(room)
    ears.done(ears.job(), Words("หยุด"))
    (_, (event, text, n, sound)) = told
    assert (event, text) == ("final", "หยุด") and n and (np.abs(sound) > .05).sum() == (np.abs(room) > .05).sum() and len(sound) < 24 * FRAME


def test_switched_over_in_the_middle_of_a_sentence():
    w = World()
    w.say(".20 s30")
    w.l.tune(600, "normal", True)
    w.say(".30")
    assert frames_of(w.told[0][3])[0] == 8, "nothing of it had been put away"
    w = World()
    w.say(".20 s150 .7 s150")
    assert w.l._now.settled
    w.l.tune(600, "normal", True)
    w.say(".30 s30 .30")
    assert [s is None for *_, s in w.told] == [True, True, False, True], "half a sentence would become other words; the next one is whole"
    w = tuned(sound=True)
    w.say(".20 s150 .7 s150")
    w.l.tune(600, "normal", False)
    w.say(".30")
    assert all(s is None for *_, s in w.told), "from this moment on nothing is given away"


def test_a_radio_does_not_fill_the_memory():
    w = tuned(sound=True)
    w.say(".20 s4600 .30")
    assert [(e, s) for e, *_, s in w.told] == [("final", None)]


@pytest.mark.parametrize("sense", ["low", "normal", "high"])
@pytest.mark.parametrize("seed", range(60))
def test_any_order_of_things_with_the_sound(seed, sense):
    """As in test_ears_listener.py. Whatever happens, each silence has one number and one sound, with every word of it and nothing of other sentences."""
    r = np.random.default_rng(seed)
    w = tuned(int(r.integers(400, 3001)), sense, sound=True, slow=True)
    waiting = None
    for _ in range(60):
        what = r.random()
        if what < 0.88:
            w.l._shout.db = float(r.choice([-20, -20, -26, -32, -40]))
            w.say(f"{'s' if r.random() < 0.6 else '.'}{r.integers(1, 90 if r.random() < 0.4 else 9)}")
        else:
            (w.l.finish if what < 0.93 else w.l.cancel if what < 0.95 else w.l.cut_off if what < 0.97 else lambda: setattr(w, "nothing", not w.nothing))()
        for _ in range(r.integers(0, 5)):
            if waiting and r.random() < 0.8:
                w.answer(waiting, r.random() / 4)
                waiting = None
            waiting = waiting or w.l.job()
    w.l.finish()
    if waiting:
        w.answer(waiting)
    w.work()
    check_story(w.events)
    assert not w.l._line and w.l.job() is None
    numbers, end = [n for _, _, n, _ in w.told], 0
    assert numbers == sorted(numbers), "none comes back ..."
    assert all(e == "final" for i, (e, _, n, _) in enumerate(w.told) if n in numbers[:i]), "... except for the end of its own silence"
    for i, (event, text, n, sound) in enumerate(w.told):
        assert (sound is not None) == (bool(text) and n not in numbers[:i]), (event, text)
        if sound is not None:
            these = frames_of(sound)
            assert these == list(range(these[0], these[-1] + 1)) and these[0] > end
            assert sense == "low" or {int(x) for x in text.split()} <= set(these), "with others in the room, theirs may come last"
        if event == "final" and sound is not None:
            end = these[-1] - L.PAUSE - L.BEFORE * (sense == "low")         # who speaks up over somebody has the moment before that in their sentence
