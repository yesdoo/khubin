"""The second hearing (core/second.py) with the real session: a service is slow, silent or wrong, and meanwhile people go on speaking, type, press
buttons and use their mouse. First small scenes, then everything at random, as in test_random_session.py. Time is not real, see test_random_mind.py."""
import asyncio
from collections import Counter

import pytest

from khubin.core import brain as B
from khubin.core import mind as M
from khubin.core import quick
from khubin.core import second as Z
from khubin.core import session as S
from khubin.core import state, turn
from khubin.core.ways import hearers
from tests import fakes
from tests import test_random_session as R
from tests.test_random_mind import now, play

SEEDS = range(150)
SEND = 'click 5 5 "Send"\nlook\n'
CLICKS = "".join(f'click {i} 1 "x"\n' for i in range(1, 200))


class World(fakes.World):
    """The session of tests/fakes.py, somebody who speaks as ears/listener.py reports it, and a service that listens too."""
    elsewhere = True

    def __init__(self, folder, answers, slow=1.0, hears=lambda really: really, **more):
        super().__init__(folder, answers, **more)
        self.s.second.hearing = self
        self.slow, self.hears, self.n = slow, hears, 0          # both may depend on what was said: seconds until it answers; what it makes of it
        self.questions, self.begun, self.t0 = [], [], now()
        run = self.s._run

        def begins(t, *a, **k):
            self.begun.append((round(self.t, 2), [x.text for x in t.said]))
            run(t, *a, **k)
        self.s._run = begins

    async def ask(self, sound, own):
        really = sound.decode().rstrip("\0")
        self.questions.append((really, own))
        await asyncio.sleep(self.slow(really) if callable(self.slow) else self.slow)
        if isinstance(answer := self.hears(really), Exception):
            raise answer
        return answer

    def tell(self, kind, own="", really=None, seconds=1.0, new=True, **p):
        """One event of the ears. new: the first one of a silence, which brings the sound along."""
        if kind in ("pause", "final"):
            self.n += new
            self.s.second.hear(kind, (really or own).encode().ljust(round(32_000 * seconds), b"\0") if new else None, text=own, n=self.n, **p)
        else:
            self.s.second.hear(kind, text=own, **p)

    async def say(self, own, really=None, *, partial=True, upto="final", pace=.3, **p):
        """own: what our recogniser makes of it. really: what was said."""
        self.tell("start")
        words = own.split(" ")
        for i in range(len(words)):
            await asyncio.sleep(pace)
            if partial:
                self.tell("partial", " ".join(words[:i + 1]))
        await asyncio.sleep(.256)
        self.tell("pause", own, really, **p)
        if upto == "final":
            await asyncio.sleep(.352)
            self.tell("final", own, new=False, **p)

    @property
    def t(self):
        return now() - self.t0

    @property
    def told(self):
        """What the AI was told in the last request."""
        return [x.text for x in self.s.task.said] if self.s.task else []

    @property
    def cards(self):
        return [p for e, p in self.ui.events if e == "confirm"]


def scene(folder, script, answers=lambda text: "done\n", **more):
    """Play script(w) by the jumping clock."""
    async def go():
        w = World(folder, answers, **more)
        await script(w)
        w.s.stop()
    unheard = play(go, S, M, B, state, turn, Z)
    assert not unheard, unheard


# ---------------------------------------------------------------- whose words count


def test_the_words_of_the_service_count_and_ours_are_shown_meanwhile(tmp_path):
    async def script(w):
        await w.say("open the male of anan", "open the mail of Anan")
        await asyncio.sleep(.1)
        assert w.ui.last("transcript") == {"text": "open the male of anan", "final": False, "wait": True} and not w.s.busy
        await asyncio.sleep(1)
        assert w.ui.last("transcript") == {"text": "open the mail of Anan", "final": True}
        assert w.told == ["open the mail of Anan"] and w.questions == [("open the mail of Anan", "open the male of anan")]
        assert len(w.asked) == 1 and "they may still be talking" not in w.asked[0]
    scene(tmp_path, script)


@pytest.mark.parametrize("slow", [.1, .3, 1.0])
def test_a_pause_and_the_end_of_the_same_silence_are_one_question(tmp_path, slow):
    """The answer may come before the end or after it: the AI hears the request once, and is not started again."""
    async def script(w):
        await w.say("write to Anan that we meet on monday")
        await w.finished(20)
        assert len(w.questions) == len(w.asked) == len(w.begun) == 1, (w.questions, w.asked)
    scene(tmp_path, script, lambda text: 'open "Mail"\ntype "monday"\ndone "ok"\n', slow=slow, first_delay=1.5)


def test_what_is_the_same_but_for_signs_and_capitals_is_the_same(tmp_path):
    """A plain command needs no AI, although the service writes a full stop behind it."""
    async def script(w):
        await w.say("เปิด chrome", "เปิด Chrome.")
        await w.finished(20)
        assert w.driver.did == ["open chrome"] and not w.asked
    scene(tmp_path, script)


@pytest.mark.parametrize("own", ["หยุด", "ส่งเลย", "เลื่อนลง", "ปิดแท็บ", "ทำต่อ", "ปิดไมค์", "ครับ", ""])
def test_what_we_understand_by_ourselves_is_not_sent_to_anybody(tmp_path, own):
    async def script(w):
        await w.say(own)
        assert not w.questions and not w.s.second.waiting
    scene(tmp_path, script)


def test_the_name_of_a_program_is_worth_a_question(tmp_path):
    async def script(w):
        await w.say("เปิดลาย", "เปิด LINE")
        await w.finished(20)
        assert w.told == ["เปิด LINE"]
    scene(tmp_path, script)


@pytest.mark.parametrize("answer", [None, "", RuntimeError("somebody's words")])
def test_without_an_answer_ours_count(tmp_path, answer):
    async def script(w):
        await w.say("ช่วยเปิดเมลของอนันต์แล้วตอบว่าได้ครับ")
        await asyncio.sleep(3)
        assert w.told == ["ช่วยเปิดเมลของอนันต์แล้วตอบว่าได้ครับ"] and len(w.begun) == len(w.asked) == 1
        assert "somebody" not in str(w.events)
    scene(tmp_path, script, hears=lambda really: answer)


# ---------------------------------------------------------------- order


def test_nobody_overtakes_anybody(tmp_path):
    """The second sentence is answered at once. It waits for the first, but not longer than if it were alone."""
    async def script(w):
        await w.say("first open the mail")
        await w.say("second close the window")
        second = w.t
        await w.until(lambda: len(w.told) == 2, 20)
        assert w.told == ["first open the mail", "second close the window"] and w.t - second < 5
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n", slow=lambda really: 6.0 if "first" in really else .2)


def test_words_that_are_typed_come_after_what_was_said_before(tmp_path):
    """The AI heard the correction first, and then what it corrected."""
    async def script(w):
        await w.say("open the letter to Anan")
        await asyncio.sleep(1)
        w.s.submit("no, the one to Malee")
        await asyncio.sleep(12)
        assert w.told == ["open the letter to Anan", "no, the one to Malee"]
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n", slow=8.0)


@pytest.mark.parametrize("where", ["in the answer's field", "in the bar"])
def test_an_answer_that_is_typed_comes_on_top_of_the_one_that_was_said(tmp_path, where):
    async def script(w):
        w.s.submit("send the report")
        await w.until(lambda: w.s.card_info, 10)
        await w.say("to Anan please")
        w.s.submit("no, to Malee") if where == "in the bar" else w.s.reply(w.s.card_info["id"], "no, to Malee")
        await asyncio.sleep(12)
        assert w.told == ["send the report", S.ANSWER + "to Anan please", S.ANSWER + "no, to Malee"] and len(w.begun) == 1
    scene(tmp_path, script, lambda text: 'wait 30000\ndone\n' if "Anan" in text else 'ask "To whom?"\n', slow=8.0)


def test_only_the_service_has_heard_a_stop_or_a_no(tmp_path):
    """It counts, but not before what was said first."""
    async def script(w):
        w.s.submit("tick them all")
        await w.until(lambda: w.driver.acts, 10)
        await w.say("yes that is the one", "หยุด")
        n, waited = len(w.driver.acts), w.t
        await w.finished(20)
        assert len(w.driver.acts) <= n + 1 and w.of("task")[-1]["result"] == "stopped" and w.t - waited < 1.1
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        await w.say("ไหม", "ไม่")
        await w.finished(20, n=2)
        assert "the person said no" in w.asked[-1] and "click 5 5" not in w.driver.did
    scene(tmp_path, script, lambda text: "done\n" if "RESULT" in text else SEND if "send it" in text else CLICKS, per_line=.05)


def test_a_stop_that_only_the_service_has_heard_is_not_over_what_was_said_after_it(tmp_path):
    async def script(w):
        w.s.submit("tick them all")
        await w.until(lambda: w.driver.acts, 10)
        await w.say("อยู่นี่", "หยุด")
        await w.say("open the calendar")
        await asyncio.sleep(4)
        assert [p["result"] for p in w.of("task")] == ["stopped"] and w.told == ["open the calendar"] and w.s.busy
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n" if "calendar" in text else CLICKS, slow=2.0, per_line=.05)


@pytest.mark.parametrize("word,then", [("หยุด", "stopped"), ("เดี๋ยว", "paused"), ("ปิดไมค์", "deaf"), ("ไม่ใช่", "still")])
def test_what_ours_hears_of_a_stop_waits_for_no_network(tmp_path, word, then):
    """And whatever was said before it comes before it: also a second sentence, and answers that arrive afterwards change nothing."""
    async def script(w):
        w.s.mic(True)
        await w.say("open the letter to Anan")
        await w.say("and the one to Malee")
        assert not w.begun and w.s.second.waiting
        w.tell("start")
        w.tell("partial", word)
        assert w.begun and w.told == ["open the letter to Anan", "and the one to Malee"] and not w.s.second.waiting
        assert w.s.busy is (then != "stopped") and w.s._drafting is (then in ("paused", "still")), "until the sentence is over"
        w.tell("pause", word)
        w.tell("final", word, new=False)
        assert (then == "paused") is w.s.paused and (then == "deaf") is not w.s.mic_on
        before = list(w.told)
        await asyncio.sleep(12)
        assert w.told == before and len(w.begun) == 1
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n", slow=8.0)


# ---------------------------------------------------------------- by hand


@pytest.mark.parametrize("how", ["the button", "typed", "while the microphone closes"])
@pytest.mark.parametrize("sentences,partial", [(["open the report of may", "and delete the old ones"], True), (["delete everything"], False)])
def test_a_stop_is_over_everything_that_was_said_before_it(tmp_path, sentences, partial, how):
    async def script(w):
        w.s.mic(True)
        for one in sentences:
            await w.say(one, partial=partial)
        if how == "typed":
            w.s.submit("stop")
        else:
            if how == "while the microphone closes":
                w.s.mic(False)                          # the stop button of the bar does both while it listens
            w.s.stop()
        stopped = w.t
        await asyncio.sleep(20)
        assert not [b for b in w.begun if b[0] > round(stopped, 2)] and not w.driver.acts and not w.asked, w.begun
        await w.say("open the calendar")                # the next sentence counts again
        await asyncio.sleep(9)
        assert w.told == ["open the calendar"]
    scene(tmp_path, script, slow=8.0)


def test_a_stop_in_the_middle_of_a_sentence_is_over_its_rest_too_and_nobody_is_asked_about_it(tmp_path):
    async def script(w):
        w.tell("start")
        w.tell("partial", "open the report")
        w.s.stop()
        w.tell("partial", "open the report and delete")
        w.tell("pause", "open the report and delete it")
        w.tell("final", "open the report and delete it", new=False)
        await asyncio.sleep(9)
        assert not w.begun and not w.questions
    scene(tmp_path, script)


@pytest.mark.parametrize("hand", ["key", "button"])
def test_the_hand_that_takes_over_comes_after_what_was_said(tmp_path, hand):
    """The answer of the service let the AI go on, while they were at work themselves."""
    async def script(w):
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 1, 10)
        await w.say("take the blue ones first")
        await asyncio.sleep(2)
        w.s.takeover(hand)
        did = len(w.driver.acts)
        await asyncio.sleep(15)
        assert w.s.paused and len(w.driver.acts) == did and w.told == ["tick them all", "take the blue ones first"]
    scene(tmp_path, script, lambda text: CLICKS, slow=8.0, per_line=.01)


def test_a_mere_movement_of_the_mouse_changes_nothing_about_what_was_said(tmp_path):
    """It waits for the service, and then the AI goes on with its words, although the mouse has been touched meanwhile."""
    async def script(w):
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 1, 10)
        await w.say("take the glue ones first", "take the blue ones first")
        await asyncio.sleep(1)
        w.s.takeover("move")
        did = len(w.driver.acts)
        await asyncio.sleep(1)
        assert w.s.paused and w.s.second.waiting and len(w.driver.acts) == did
        await asyncio.sleep(4)
        assert not w.s.paused and w.told[-1] == "take the blue ones first" and len(w.driver.acts) > did
    scene(tmp_path, script, lambda text: CLICKS, slow=4.0, per_line=.01)


def test_no_step_is_taken_while_the_service_still_listens(tmp_path):
    """"Not that one, not that one there, the one below": the hands went on with the wrong ones."""
    async def script(w):
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 2, 10)
        await w.say("ไม่ใช่ ไม่ใช่อันนั้น เอาอันล่าง")
        did = len(w.driver.acts)
        await w.finished(20)
        assert len(w.driver.acts) == did + 1 and w.driver.did[-1] == "click 9 9"
    scene(tmp_path, script, lambda text: 'click 9 9 "second"\ndone "took the one below"\n' if "เอาอันล่าง" in text else CLICKS, slow=7.5, per_line=.01)


def test_who_writes_in_the_bar_goes_on_writing_when_old_words_arrive(tmp_path):
    """The next step took the keyboard away in the middle of a word."""
    async def script(w):
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 1, 10)
        await w.say("take the blue ones first")
        did, until = len(w.driver.acts), w.t + 9.4
        while w.t < until:
            w.s.drafting(True)                          # bar.js: at most once a second
            await asyncio.sleep(1)
        assert len(w.driver.acts) == did and w.told[-1] == "take the blue ones first"
    scene(tmp_path, script, lambda text: CLICKS, slow=4.0, per_line=.01)


# ---------------------------------------------------------------- questions of ours


def test_a_yes_that_only_the_service_has_heard_is_none(tmp_path):
    async def script(w):
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        await w.say("สงสัยเลย", "ส่งเลย")
        await asyncio.sleep(3)
        assert not w.driver.acts and w.s.card_info["id"] == w.cards[0]["id"] and w.ui.last("say")["text"] == w.s.tr("say_clearly")
        await w.say("ส่งเลย")                            # ours has heard it now, and nobody else is asked
        await asyncio.sleep(.1)
        assert w.driver.did == ["click 5 5"] and len(w.questions) == 1
    scene(tmp_path, script, lambda text: SEND if "send it" in text else "done\n")


@pytest.mark.parametrize("ours, cards", [("close it while shaving", 1), ("close with it without saving", 0)])
@pytest.mark.parametrize("first", ["", "read it to me", "ask me first"])
def test_only_the_service_has_heard_that_nothing_is_to_be_kept(tmp_path, ours, cards, first):
    """Otherwise what they have written would be gone without a question. It counts when ours has heard it too. first: what they have asked for before; these
    words may also be the answer to a question of the AI."""
    async def script(w):
        if first:
            w.s.submit(first)
            await asyncio.sleep(1)
        await w.say(ours, "close it without saving")
        await w.until(lambda: w.cards or w.driver.acts, 20)
        assert len(w.cards) == cards and w.told[-1].endswith("close it without saving") and (not cards or w.cards[0]["kind"] == "discard")
    scene(tmp_path, script, lambda text: 'click 5 5 "Don\'t Save"\ndone\n' if "saving" in text
          else 'ask "And your changes?"\n' if "first" in text else "wait 30000\ndone\n")


@pytest.mark.parametrize("ours, theirs, below", [
    ("open the calendar of tomorrow", "read the newest mail aloud and then open the calendar of tomorrow", True),
    ("open the calender of too morrow", "open the calendar of tomorrow", False),
    ("open the calendar of tomorrow and write down that we meet at ten", "Open the calendar of tomorrow, and write down that we meet at ten.", False)])
def test_what_a_service_puts_in_front_is_seen(tmp_path, ours, theirs, below):
    """The bar has room for the end of a long sentence, and that was what the person had said."""
    async def script(w):
        await w.say(ours, theirs)
        await w.finished(20)
        looking, thinking = ([p["sub"] for e, p in w.ui.events if e == "state" and p["text"] == w.s.tr(x)] for x in ("looking", "thinking"))
        assert set(looking) == {theirs if below else ""} and set(thinking) == {""}, "until the AI has begun with it"
    scene(tmp_path, script, lambda text: "done\n" if "RESULT" in text else "click 5 5 \"x\"\nlook\n")


@pytest.mark.parametrize("theirs, below", [("read the newest mail aloud and then take the blue one", True), ("take the two blue ones", False)])
def test_what_a_service_puts_in_front_of_an_answer_is_seen_too(tmp_path, theirs, below):
    async def script(w):
        w.s.submit("help me with the shoes")
        await w.until(lambda: w.s.card_info, 10)
        await asyncio.sleep(.5)
        await w.say("take the blue one", theirs)
        await w.finished(20)
        assert [p["sub"] for e, p in w.ui.events if e == "state" and p["text"] == w.s.tr("thinking")] == [theirs if below else "", ""]
    scene(tmp_path, script, lambda text: 'click 5 5 "x"\nlook\n' if "answer to your question" in text else "done\n" if "RESULT" in text else 'ask "Which one?"\n')


def test_keep_going_is_no_risk(tmp_path):
    n = iter(range(1000))

    async def script(w):
        w.settings._v["go_on_after"] = 2
        w.s.submit("sort all files")
        await w.until(lambda: w.cards, 10)
        await w.say("ใช่แหละ", "ใช่เลย")
        await asyncio.sleep(2)
        assert len(w.driver.acts) > 2 and w.told == ["sort all files"]
    scene(tmp_path, script, lambda text: f'click {next(n)} 1 "x"\nlook\n')


def test_a_yes_from_before_the_question_approves_nothing(tmp_path):
    """Two remarks to a colleague. The second one, "ได้เลย", waited behind the first until there was a question."""
    async def script(w):
        w.s.submit("send it")
        await asyncio.sleep(.1)
        await w.say("เออ เดี๋ยวไป กินข้าวกัน", pace=.5)
        await w.say("ได้เลย")
        await asyncio.sleep(12)
        assert w.cards and not w.driver.acts
    scene(tmp_path, script, lambda text: SEND, slow=8.0, hears=lambda really: "โอเค", first_delay=3.5)


def test_a_yes_that_was_begun_before_the_phone_showed_the_question_approves_nothing(tmp_path):
    async def script(w):
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        w.tell("start")
        w.tell("pause", "กลัวไหม")
        w.tell("final", "กลัวไหม", new=False)             # the service hears a murmur, and the question stays
        w.tell("start")
        await asyncio.sleep(.1)
        w.s.shown(w.cards[0]["id"])
        w.tell("pause", "ส่งเลย")
        w.tell("final", "ส่งเลย", new=False)
        await asyncio.sleep(3)
        assert not w.driver.acts and w.s.card_info
    scene(tmp_path, script, lambda text: SEND, hears=lambda really: "เอ่อ")


@pytest.mark.parametrize("asks", ["ask", "guide", "long"])
def test_a_remark_from_before_is_no_answer_to_the_ai(tmp_path, asks):
    """"Yes yes, go ahead", to a colleague. Then the AI asked whether to accept the terms, and heard it as the answer."""
    async def script(w):
        w.settings._v["go_on_after"] = 1 if asks == "long" else 40
        w.s.submit("fill in the form")
        await asyncio.sleep(.1)
        await w.say("ชัยๆ ได้เล่ยพี่", "ใช่ ๆ ได้เลย")
        await w.until(lambda: w.s.card_info, 20)
        assert not w.s.second.waiting
        await asyncio.sleep(12)
        assert w.s._question_kind == asks and w.told == ["fill in the form"]
    line = {"ask": 'ask "Shall I accept the terms and submit it?"\n', "guide": 'guide 100 200 30 "Accept the terms"\n', "long": "look\n"}[asks]
    scene(tmp_path, script, lambda text: 'done "submitted"\n' if "ได้เลย" in text or "step is done" in text else line, slow=6.0, first_delay=2.8)


def test_what_they_say_while_the_button_is_being_read_comes_before_the_question(tmp_path):
    async def script(w):
        call = w.driver.call

        async def meanwhile(method, data=None, **p):
            if method == "remember" and not w.n:
                w.tell("start")
                w.tell("pause", "attach the budget too")
                w.tell("final", "attach the budget too", new=False)
            return await call(method, data, **p)
        w.driver.call = meanwhile
        w.s.submit("send it")
        await w.until(lambda: w.cards, 20)
        assert w.t > 3 and "budget" in w.asked[-1]
    scene(tmp_path, script, lambda text: SEND, slow=3.0)


def test_a_hand_that_takes_over_before_keep_going_is_asked_stays_in_charge(tmp_path):
    """The question came up in the middle of their own work, over a bar that had just said "Paused for you"."""
    async def script(w):
        w.settings._v["go_on_after"] = 2
        w.s.submit("sort all files")
        await w.until(lambda: w.s.task.turns == 2, 10)
        await w.say("and be quick", pace=.1)
        await asyncio.sleep(1)
        w.s.takeover("key")
        await asyncio.sleep(5)
        assert w.s.state == S.PAUSED and not w.cards
    scene(tmp_path, script, lambda text: "look\n", slow=5.0, first_delay=1.0)


@pytest.mark.parametrize("how", ["said", "said to a service", "typed"])
def test_who_has_just_said_what_to_do_is_not_asked_whether_to_go_on(tmp_path, how):
    """The question came up right behind their words, and the "no" with which the next sentence began ended all of it."""
    async def script(w):
        w.elsewhere = how == "said to a service"
        w.settings._v["go_on_after"] = 5
        w.s.submit("sort all files")
        await w.until(lambda: w.s.task.turns == 5, 10)
        if how == "typed":
            w.s.submit("the old ones too")
        else:
            await w.say("the old ones too", pace=.1)
        await w.until(lambda: len(w.told) == 2, 9)
        since = w.s.task.turns
        await w.until(lambda: w.cards, 20)
        assert w.s.task.turns == since + 5
    scene(tmp_path, script, lambda text: "look\n", slow=3.0, first_delay=1.2)


@pytest.mark.parametrize("by", ["itself", "the button"])
def test_nothing_is_sent_without_what_they_have_just_said(tmp_path, by):
    """"Attach the budget too", and then the countdown ran out, or they pressed the button and believed that they had been heard."""
    async def script(w):
        w.settings.set("confirm", "countdown" if by == "itself" else "ask")
        w.s.submit("send the mail to Anan")
        await w.until(lambda: w.cards, 10)
        await w.say("attach the budget too")
        if by == "the button":
            w.s.answer(w.cards[0]["id"], True)
        await w.until(lambda: w.cards[-1]["id"] != w.cards[0]["id"], 20)
        assert w.driver.did == ["click 7 7"]
        w.s.answer(w.cards[-1]["id"], True)
        await asyncio.sleep(1)
        assert w.driver.did == ["click 7 7", "click 5 5"]
    scene(tmp_path, script, lambda text: "done\n" if "all" in text else 'click 7 7 "Attach"\nclick 5 5 "Send"\nlook\n' if "budget" in text else SEND, slow=6.0)


def test_a_yes_that_was_said_and_pressed_is_one(tmp_path):
    """Ours had not understood it, and while the service listened they pressed the button. The words came afterwards as a request to send it once more."""
    async def script(w):
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        await w.say("สงสัยเลย", "ส่งเลย")
        await asyncio.sleep(.5)
        w.s.answer(w.cards[0]["id"], True)
        await w.finished(20)
        assert w.driver.did == ["click 5 5"] and len(w.cards) == 1 and w.told == ["send it"]
    scene(tmp_path, script, lambda text: SEND if "RESULT" not in text else "done\n", slow=3.0)


def test_a_no_that_was_pressed_and_what_was_said_before_it_are_both_told(tmp_path):
    async def script(w):
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        await w.say("the title is wrong")
        w.s.answer(w.cards[0]["id"], False)
        await w.finished(20)
        assert not w.driver.acts and "the person said no" in w.asked[-1] and "the title is wrong" in w.asked[-1]
    scene(tmp_path, script, lambda text: SEND if "RESULT" not in text else "done\n", slow=3.0)


def test_a_yes_right_behind_a_change_is_told_to_the_ai(tmp_path):
    """Both came to the session in one moment, and the yes went to the question that the change had just made void. Nobody heard of it."""
    async def script(w):
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        await w.say("make the title shorter")
        await w.say("ส่งเลย")
        await asyncio.sleep(7)
        assert w.told == ["send it", "make the title shorter", "ส่งเลย"] and not w.driver.acts
    scene(tmp_path, script, lambda text: SEND, slow=6.0, first_delay=1.0)


def test_no_question_is_asked_while_a_service_listens_to_what_may_make_it_needless(tmp_path):
    async def script(w):
        w.settings.set("confirm", "countdown")
        w.s.submit("send the mail to Anan")
        await asyncio.sleep(.1)
        await w.say("attach the budget too")
        said = w.t
        await w.until(lambda: w.cards, 20)
        assert w.t - said > 6 and "budget" in w.asked[-1] and w.driver.did == ["click 7 7"]
    scene(tmp_path, script, lambda text: 'click 7 7 "Attach"\nclick 5 5 "Send"\nlook\n' if "budget" in text else SEND, slow=7.0, first_delay=2.0)


@pytest.mark.parametrize("wait", [30, 300])
def test_an_answer_in_the_last_seconds_is_an_answer(tmp_path, wait):
    """"Not done, because nobody answered" stood there, and then the answer became a request of its own."""
    async def script(w):
        w.settings.set("answer_wait_s", wait)
        w.s.submit("send the report")
        await w.until(lambda: w.s.card_info, 10)
        await asyncio.sleep(wait - 3)
        await w.say("to Anan from accounting")
        assert (await w.finished(20))["result"] == "done" and len(w.begun) == 1
    scene(tmp_path, script, lambda text: 'done "sent"\n' if "Anan" in text else 'ask "To whom?"\n', slow=7.0)


@pytest.mark.parametrize("how", ["said", "written"])
def test_who_has_begun_to_answer_may_finish(tmp_path, how):
    """They had chosen 30 s, and the question went away with half of their answer. That is so with ours too."""
    async def script(w):
        w.elsewhere = False
        w.settings.set("answer_wait_s", 30)
        w.s.submit("send the report")
        await w.until(lambda: w.s.card_info, 10)
        await asyncio.sleep(25)
        if how == "said":
            await w.say("to everybody who " + "really " * 40 + "wants it", pace=.5)
        else:
            for _ in range(20):
                w.s.drafting(True)                      # bar.js: at most once a second
                await asyncio.sleep(1)
            w.s.reply(w.s.card_info["id"], "to everybody who wants it")
        assert (await w.finished(20))["result"] == "done" and len(w.begun) == 1
    scene(tmp_path, script, lambda text: 'done "sent"\n' if "everybody" in text else 'ask "To whom?"\n')


@pytest.mark.parametrize("line", ['ask "To whom?"\n', 'click 5 5 "Send"\nlook\n'], ids=["a question", "a countdown of 30 s"])
@pytest.mark.parametrize("chosen,letters,ends", [
    (30, [29], 59), (30, [10, 29, 45], 75), (30, range(5, 1000, 5), 300), (60, [10], 60), (300, [10, 299], 300), (3600, [20], 3600)])
def test_a_question_does_not_wait_for_ever_for_somebody_who_has_begun_to_answer(tmp_path, line, chosen, letters, ends):
    async def script(w):
        w.settings._v |= {"answer_wait_s": chosen, "confirm": "countdown", "countdown_s": 30}
        w.s.submit("send the report")
        await w.until(lambda: w.s.card_info, 10)
        opened = w.s._card.opened

        async def writes():
            for at in letters:
                await asyncio.sleep(opened + at - now())
                w.s.drafting(True)
        writing = asyncio.create_task(writes())
        await asyncio.sleep(opened + ends - .2 - now())
        assert w.s.card_info
        await asyncio.sleep(.4)
        assert not w.s.busy and w.of("task")[-1]["text"] == w.s.tr("no_answer") and not w.driver.acts
        writing.cancel()
    scene(tmp_path, script, lambda text: line)


@pytest.mark.parametrize("hears,did,told", [("กด enter", [], True), ("ปิดแท็บ", [], True), ("วาง", [], True), ("หยุดฟัง", [], False)])
def test_no_key_is_pressed_for_what_only_a_service_has_heard(tmp_path, hears, did, told):
    """A server that invents "press Enter" pressed it, in whatever was in front. The AI sees what is there, and the guard what it does."""
    async def script(w):
        w.s.mic(True)
        await w.say("ไปไหนกันดี")
        await asyncio.sleep(3)
        assert w.driver.did == did and bool(w.asked) is told and w.s.mic_on is told
    scene(tmp_path, script, hears=lambda really: hears)


# ---------------------------------------------------------------- silences


def test_a_cough_after_the_sentence_is_no_new_question(tmp_path):
    """The service heard "thank you" in it, and the AI began anew each time."""
    async def script(w):
        await w.say("ช่วย เปิดเมล ของอนันต์", upto="pause")
        for i in (1, 2):
            await asyncio.sleep(1)
            w.tell("pause", "ช่วย เปิดเมล ของอนันต์", f"cough {i}")
        await asyncio.sleep(1)
        w.tell("final", "ช่วย เปิดเมล ของอนันต์", new=False)
        await w.finished(20)
        assert len(w.questions) == len(w.asked) == 1 and w.told == ["ช่วย เปิดเมล ของอนันต์"]
    scene(tmp_path, script, lambda text: 'click 5 5 "x"\ndone "ok"\n', slow=.4, first_delay=1.5,
          hears=lambda really: "ขอบคุณที่รับชมครับ" if "cough" in really else really)


def test_the_same_words_a_second_time_are_a_new_question(tmp_path):
    async def script(w):
        for name in ("LINE", "Notion"):
            await w.say("เปิดลายหน่อยสิพี่", f"เปิด {name} หน่อยสิพี่")
            await asyncio.sleep(3)
        assert [b[1] for b in w.begun] == [["เปิด LINE หน่อยสิพี่"], ["เปิด Notion หน่อยสิพี่"]]
    scene(tmp_path, script)


def test_who_goes_on_speaking_is_asked_about_as_a_whole(tmp_path):
    async def script(w):
        await w.say("open the mail", upto="pause")
        await asyncio.sleep(.2)
        assert not w.begun
        w.tell("partial", "open the mail and answer")
        await asyncio.sleep(3)
        assert not w.begun, "the answer about the first half comes too late"
        w.tell("pause", "open the mail and answer it")
        w.tell("final", "open the mail and answer it", new=False)
        await asyncio.sleep(2)
        assert [q[0] for q in w.questions] == ["open the mail", "open the mail and answer it"] and [b[1] for b in w.begun] == [["open the mail and answer it"]]
    scene(tmp_path, script)


def test_a_long_piece_is_asked_about_once_at_its_end(tmp_path):
    """25 s with a silence every 5. Our own words, passed on for the later ones, would replace better ones that the AI has already."""
    async def script(w):
        w.tell("start")
        for i in range(1, 6):
            await asyncio.sleep(4.7)
            own = " ".join(f"pert{k}" for k in range(1, i + 1))
            w.tell("partial", own)
            await asyncio.sleep(.256)
            w.tell("pause", own, own.replace("pert", "part"), seconds=5 * i)
        await asyncio.sleep(.352)
        w.tell("final", own, new=False)
        await w.finished(20)
        assert [len(q[0].split()) for q in w.questions] == [1, 2, 3, 5]
        assert not any("pert" in text for text in w.asked) and w.told == ["part1 part2 part3 part4 part5"]
    scene(tmp_path, script, lambda text: 'open "x"\nlook\n' if "may still be talking" in text else "done\n", slow=.5, first_delay=.8)


def test_a_service_that_goes_to_rest_in_the_middle_of_a_sentence(tmp_path):
    """It is chosen, but Hearing does not ask it for a while: `elsewhere` is off. What it has said already counts, and nothing new is asked."""
    async def script(w):
        await w.say("open the male", "open the mail", upto="pause")
        await asyncio.sleep(.3)
        w.elsewhere = False
        w.tell("final", "open the male", new=False)
        await w.finished(20)
        assert w.told == ["open the mail"] and len(w.asked) == 1, "with other words at its end the AI began anew"
        w.elsewhere = True
        await w.say("a long story", upto="pause", seconds=16)
        w.elsewhere = False
        w.tell("final", "a long story", new=False)
        assert w.told == ["a long story"] and len(w.questions) == 1
    scene(tmp_path, script, lambda text: 'done "ok"\n', slow=.2, first_delay=1.5)


@pytest.mark.parametrize("ours", [True, False])
def test_an_answer_in_plain_words_waits_for_the_end_of_the_sentence(tmp_path, ours):
    """They let a sentence end after 3 s only. The AI answered after 1.5 s, the request was over, and with the end of the sentence it began again."""
    async def script(w):
        w.elsewhere = not ours
        w.settings.set("sentence_end_s", 3)
        w.s.mic(True)
        await w.say("what time is it in tokyo")
        await asyncio.sleep(2)
        assert w.s.busy and len(w.asked) == 1, "it may go on with: and in London"
        await asyncio.sleep(2)
        assert len(w.asked) == len(w.begun) == 1 and [p["text"] for p in w.of("task")] == ["Nine o'clock."]
    scene(tmp_path, script, lambda text: "Nine o'clock.\n", slow=.2, first_delay=1.2)


# ---------------------------------------------------------------- a sentence that ends later than the ears end it


BOTH = pytest.mark.parametrize("ours", [True, False], ids=["ours", "a service"])


def late(w, ours=True):
    w.elsewhere = not ours
    w.settings.set("sentence_end_s", 3)
    w.s.mic(True)


@BOTH
@pytest.mark.parametrize("early", [True, False])
@pytest.mark.parametrize("gap", [.3, 2.2])
def test_who_goes_on_in_time_says_one_sentence(tmp_path, ours, early, gap):
    async def script(w):
        late(w, ours)
        w.settings.set("start_early", early)
        await w.say("open the male", "open the mail")
        await asyncio.sleep(gap)
        await w.say("and answer it", "and answer them")
        await asyncio.sleep(gap)
        await w.say("then close it")
        said = w.t
        await w.until(lambda: w.s.task and w.s.task.committed.is_set(), 9)
        assert 2.3 < w.t - said < 2.5 and len(w.begun) == 1
        assert w.told == ["open the male and answer it then close it" if ours else "open the mail and answer them then close it"]
        assert len(w.questions) == (0 if ours else 3), "the last one was about all of it"
        await w.finished(20)
    scene(tmp_path, script, lambda text: 'open "x"\nlook\n' if "may still be talking" in text else "done\n", slow=.2, first_delay=.3,
          hears=lambda really: " ".join(really.replace("\0", " ").split()))


@BOTH
def test_who_goes_on_too_late_says_another_one(tmp_path, ours):
    async def script(w):
        late(w, ours)
        await w.say("open the mail")
        await asyncio.sleep(2.6)
        await w.say("and answer it")
        await asyncio.sleep(5)
        assert w.told == ["open the mail", "and answer it"]
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n", slow=.4)


def test_a_noise_is_no_rest_of_a_sentence(tmp_path):
    async def script(w):
        late(w)
        await w.say("open the mail")
        said = w.t
        while not w.s.task.committed.is_set():
            await asyncio.sleep(.8)
            w.tell("start")                             # a hammer: no word comes, however long they wait for one
        assert 2.3 < w.t - said < 4.8
        await asyncio.sleep(1)
        await w.say("close the mail")
        w.tell("start")
        w.tell("partial", "uh")
        w.tell("final", "")                             # it was no word after all
        await asyncio.sleep(3)
        assert [b[1] for b in w.begun] == [["open the mail"], ["close the mail"]]
    scene(tmp_path, script)


def test_a_television_has_an_end_too(tmp_path):
    async def script(w):
        late(w)
        for i in range(40):
            await w.say(f"news {i} and more")
            await asyncio.sleep(.5)
        assert len(w.begun) == 2 and 55 < w.begun[1][0] < 70
    scene(tmp_path, script)


@BOTH
def test_what_runs_does_not_stand_still_for_ever_while_somebody_goes_on_and_on(tmp_path, ours):
    async def script(w):
        late(w, ours)
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: w.driver.acts, 10)
        heard = []

        async def speaks():
            for i in range(12):
                await w.say(f"news {i} and more")
                await asyncio.sleep(.5)
        speaking = asyncio.create_task(speaks())
        while not speaking.done():
            await asyncio.sleep(.1)
            if len(w.told) > len(heard) + 1:
                heard.append(round(w.t, 1))
        assert 2 <= len(heard) <= 6 and max(b - a for a, b in zip([0, *heard], heard)) < Z.PATIENCE + 2, heard
        assert sum(x.count("news") for x in w.told) >= 10 and len(set(" ".join(w.told).split("news"))) == sum(x.count("news") for x in w.told) + 1
    scene(tmp_path, script, lambda text: CLICKS, per_line=.01, slow=.3, hears=lambda really: " ".join(really.replace("\0", " ").split()))


@BOTH
@pytest.mark.parametrize("early", [True, False])
def test_a_stop_after_a_silence_is_no_part_of_the_sentence_before(tmp_path, ours, early):
    """"Take the blue ones", two seconds, "stop": the real recogniser wrote one sentence, nobody understood the stop, and the AI went on."""
    async def script(w):
        late(w, ours)
        w.settings.set("start_early", early)
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 1, 10)
        await w.say("take the blue ones first")
        await asyncio.sleep(2)
        w.tell("start")
        w.tell("partial", "หยุด")
        did = len(w.driver.acts)
        assert not w.s.busy
        w.tell("pause", "หยุด")
        w.tell("final", "หยุด", new=False)
        await asyncio.sleep(12)
        assert len(w.driver.acts) <= did + 1 and not w.s.busy and len(w.begun) == 1
    scene(tmp_path, script, lambda text: CLICKS, per_line=.01, slow=5)


@pytest.mark.parametrize("word,then", [("หยุด", "stopped"), ("เดี๋ยว", "paused")])
def test_a_stop_that_only_the_service_has_heard_does_not_wait_for_a_late_end(tmp_path, word, then):
    async def script(w):
        late(w, ours=False)
        w.s.submit("tick them all")
        await w.until(lambda: w.driver.acts, 10)
        await w.say("ยูส", word)
        await asyncio.sleep(.5)
        assert w.s.paused if then == "paused" else not w.s.busy
    scene(tmp_path, script, lambda text: CLICKS, per_line=.05, slow=.6)


@BOTH
def test_nothing_is_done_with_what_they_have_just_changed(tmp_path, ours):
    """"Not that one ... the one below", with two seconds between: the hands went on with the wrong ones."""
    async def script(w):
        late(w, ours)
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 2, 10)
        await w.say("ไม่ใช่ ไม่ใช่อันนั้น")
        did = len(w.driver.acts)
        await asyncio.sleep(2)
        await w.say("เอาอันล่าง")
        await w.finished(20)
        assert len(w.driver.acts) == did + 1 and w.driver.did[-1] == "click 9 9"
    scene(tmp_path, script, lambda text: 'click 9 9 "second"\ndone\n' if "เอาอันล่าง" in text else CLICKS, slow=.5, per_line=.01)


@BOTH
@pytest.mark.parametrize("by", ["itself", "the button"])
def test_nothing_is_sent_before_a_change_has_ended(tmp_path, ours, by):
    async def script(w):
        late(w, ours)
        w.settings._v |= {"confirm": "countdown" if by == "itself" else "ask", "countdown_s": 3}
        w.s.submit("send the mail to Anan")
        await w.until(lambda: w.cards, 10)
        await asyncio.sleep(1)
        await w.say("attach the budget too")
        await asyncio.sleep(1)
        if by == "the button":
            w.s.answer(w.cards[0]["id"], True)
        await asyncio.sleep(6)
        assert w.driver.did[0] == "click 7 7"
    scene(tmp_path, script, lambda text: 'click 7 7 "Attach"\nclick 5 5 "Send"\nlook\n' if "budget" in text else SEND)


@BOTH
@pytest.mark.parametrize("then,sent", [("nothing", 1), ("เดี๋ยว", 0), ("ไม่ใช่", 0), ("the button", 1), ("no by the button", 0)])
def test_a_yes_may_be_taken_back_until_the_sentence_ends(tmp_path, ours, then, sent):
    """And whoever presses the button because nothing happens has said it once."""
    async def script(w):
        late(w, ours)
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        await w.say("ส่งเลย")
        await asyncio.sleep(1)
        assert not w.driver.acts
        if "button" in then:
            w.s.answer(w.cards[0]["id"], then == "the button")
        elif then != "nothing":
            await w.say(then)
        await asyncio.sleep(8)
        assert len(w.driver.acts) == sent and len(w.begun) == 1 and "ส่งเลย" not in w.told
        assert ("the person said no" in w.asked[-1]) is (then in ("ไม่ใช่", "no by the button")), "and not that they have said yes first"
    scene(tmp_path, script, lambda text: SEND if "RESULT" not in text else "wait 30000\ndone\n")


@BOTH
@pytest.mark.parametrize("hand", ["button", "key"])
def test_whoever_takes_over_in_the_silence_stays_in_charge(tmp_path, ours, hand):
    async def script(w):
        late(w, ours)
        w.driver.act_time = .25
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 1, 10)
        await w.say("take the blue ones first")
        await asyncio.sleep(1)
        w.s.takeover(hand)
        did = len(w.driver.acts)
        await asyncio.sleep(9)
        assert w.s.paused and len(w.driver.acts) == did and w.told == ["tick them all", "take the blue ones first"]
    scene(tmp_path, script, lambda text: CLICKS, per_line=.01, slow=4)


@BOTH
@pytest.mark.parametrize("asked", [True, False])
def test_what_is_typed_in_the_silence_comes_after_what_was_said(tmp_path, ours, asked):
    async def script(w):
        late(w, ours)
        if asked:
            w.s.submit("send the report")
            await w.until(lambda: w.s.card_info, 10)
        await w.say("to Anan please")
        await asyncio.sleep(1)
        w.s.submit("no, to Malee")
        await asyncio.sleep(9)
        assert w.told == (["send the report", S.ANSWER + "to Anan please", S.ANSWER + "no, to Malee"] if asked else ["to Anan please", "no, to Malee"])
    scene(tmp_path, script, lambda text: 'wait 30000\ndone\n' if "Anan" in text else 'ask "To whom?"\n', slow=4)


@BOTH
@pytest.mark.parametrize("how", ["the button", "typed", "while the microphone closes"])
@pytest.mark.parametrize("rest", [None, "", "and delete"])
def test_a_stop_in_a_sentence_with_a_silence_is_over_all_of_it(tmp_path, ours, how, rest):
    """rest: what was known by then of what they said after the silence."""
    async def script(w):
        late(w, ours)
        await w.say("open the report of may")
        await asyncio.sleep(1)
        if rest is not None:
            w.tell("start")
            await asyncio.sleep(.2)
            if rest:
                w.tell("partial", rest)
        if how == "while the microphone closes":
            w.s.mic(False)
        w.s.submit("stop") if how == "typed" else w.s.stop()
        stopped = w.t
        if rest is not None:
            w.tell("pause", "and delete the old ones")
            w.tell("final", "and delete the old ones", new=False)
        await asyncio.sleep(12)
        assert not [b for b in w.begun if b[0] > round(stopped, 2)] and not w.driver.acts and not w.s.busy
        w.s.mic(True)
        await w.say("open the calendar")
        await asyncio.sleep(9)
        assert w.told == ["open the calendar"]
    scene(tmp_path, script, slow=4)


@BOTH
def test_who_closes_the_microphone_has_ended_the_sentence(tmp_path, ours):
    async def script(w):
        late(w, ours)
        await w.say("open the mail")
        w.s.mic(False)
        await asyncio.sleep(.01 if ours else .3)
        assert w.s.task.committed.is_set()
    scene(tmp_path, script, slow=.4)


@pytest.mark.parametrize("typed", ["before the end", "after it"])
def test_a_question_about_both_parts_is_none_about_the_second_one(tmp_path, typed):
    """They typed something, so the first part went on alone. Its words came once more with those of the second."""
    async def script(w):
        late(w, ours=False)
        await w.say("open the mail")
        await asyncio.sleep(1)
        await w.say("and answer it", upto="pause")
        if typed == "after it":
            await asyncio.sleep(.352)
            w.tell("final", "and answer it", new=False)
            await asyncio.sleep(.1)
            await w.say("then close it", upto="pause")
        w.s.submit("in dark mode")
        w.tell("final", "and answer it" if typed == "before the end" else "then close it", new=False)
        await asyncio.sleep(12)
        assert sorted(" ".join(w.told).split()) == sorted(("open the mail and answer it in dark mode" + " then close it" * (typed == "after it")).split())
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n", slow=3)


def test_a_whole_sentence_of_two_parts_waits_behind_nobody_for_nothing(tmp_path):
    """It still waited for the service when they were in the middle of the next one and typed something: it was gone, without a word."""
    async def script(w):
        late(w, ours=False)
        await w.say("open the mail")
        await w.say("and answer it")
        await asyncio.sleep(2.6)
        await w.say("then close")
        await asyncio.sleep(.5)
        w.tell("start")
        w.tell("partial", "the window")
        assert w.s.second.waiting and not w.begun
        w.s.submit("in dark mode")
        assert w.told == ["open the mail and answer it", "then close", "in dark mode"]
        w.tell("final", "the window")
        await asyncio.sleep(9)
        assert w.told[3:] == ["the window"]
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n", slow=7.5)


# ---------------------------------------------------------------- the session itself, whoever listens


def test_a_stop_that_comes_with_the_silence_waits_for_no_end(tmp_path):
    """A slow computer has the word only after a quarter of a second."""
    async def script(w):
        w.elsewhere = False
        w.s.submit("tick them all")
        await w.until(lambda: w.driver.acts, 10)
        await w.say("หยุด", partial=False, upto="pause")
        assert not w.s.busy
        w.s.submit("open the calendar")
        w.tell("final", "หยุด", new=False)
        assert w.s.busy, "that is the end of the same word"
        await w.say("หยุด", upto="pause")
        w.s.submit("open the mail")
        w.tell("pause", "หยุด หยุด")
        assert not w.s.busy, "and that is another one"
    scene(tmp_path, script, lambda text: CLICKS, per_line=.05)


@pytest.mark.parametrize("hand", ["the button", "typed"])
def test_a_stop_is_over_a_sentence_that_a_slow_computer_does_not_know_yet(tmp_path, hand):
    async def script(w):
        w.elsewhere = False
        w.s.mic(True)
        w.tell("start")
        await asyncio.sleep(.9)
        w.s.stop() if hand == "the button" else w.s.submit("stop")
        await asyncio.sleep(.3)
        w.tell("pause", "delete everything")
        w.tell("final", "delete everything", new=False)
        assert not w.begun
        await w.say("open the calendar")
        assert w.told == ["open the calendar"]
    scene(tmp_path, script)


def test_music_in_the_room_makes_nobody_deaf(tmp_path):
    """For the ears it is a voice without words that goes on and on. They press stop, and what they say then is in the same piece of sound."""
    async def script(w):
        w.elsewhere = False
        w.s.mic(True)
        w.s.submit("tick them all")
        w.tell("start")
        await asyncio.sleep(8)
        w.s.stop()
        w.tell("partial", "open the calendar")
        w.tell("pause", "open the calendar")
        assert w.told == ["open the calendar"]
    scene(tmp_path, script, lambda text: CLICKS, per_line=.05)


def test_after_a_no_the_hands_are_still_until_the_sentence_is_over(tmp_path):
    """After four seconds they went on with what the person was still speaking against."""
    async def script(w):
        w.elsewhere = False
        w.driver.act_time = .1
        w.s.submit("tick them all")
        await w.until(lambda: len(w.driver.acts) > 2, 10)
        saying = asyncio.create_task(w.say("ไม่ใช่ อันนั้น เอาอันที่ อยู่ ข้างล่าง ทางขวา", pace=.9))
        await asyncio.sleep(1.2)
        did = len(w.driver.acts)
        await saying
        assert w.t > 5.9 and len(w.driver.acts) == did
    scene(tmp_path, script, lambda text: CLICKS, per_line=.01)


@pytest.mark.parametrize("asks", ["ask", "guide"])
@pytest.mark.parametrize("said,then", [("ใช่ ๆ ได้เลย", "open"), ("use the blue one", "told"), ("พอแล้ว", "stopped")])
def test_what_they_began_to_say_before_a_question_is_no_answer_to_it(tmp_path, asks, said, then):
    """"Yes, yes, go ahead", to a colleague, and in the middle of it the AI asked whether to accept the terms."""
    async def script(w):
        w.elsewhere = False
        w.s.submit("fill in the form")
        await asyncio.sleep(.9)
        await w.say(said, pace=.5)
        card = w.s.card_info
        await asyncio.sleep(.5)
        assert not any(S.ANSWER in x for x in w.told) and card is not None or then == "stopped"
        if then == "open":
            assert w.s.card_info == card and w.told == ["fill in the form"]
        elif then == "told":
            assert w.told == ["fill in the form", said]
            await w.until(lambda: len(w.asked) == 2, 9)
            assert asks == "guide" or "before they could see your question" in w.asked[-1]
        else:
            assert not w.s.busy
    line = {"ask": 'ask "Shall I accept the terms and submit it?"\n', "guide": 'guide 100 200 30 "Accept the terms"\n'}[asks]
    scene(tmp_path, script, lambda text: line, first_delay=1.1)


def test_a_yes_that_was_said_and_pressed_is_one_whoever_listens(tmp_path):
    async def script(w):
        w.elsewhere = False
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        await w.say("ส่งเลย", upto="pause")
        w.s.answer(w.cards[0]["id"], True)              # nothing had happened yet
        await asyncio.sleep(.352)
        w.tell("final", "ส่งเลย", new=False)
        await asyncio.sleep(5)
        assert w.driver.did == ["click 5 5"] and len(w.begun) == 1 and w.told == ["send it"]
    scene(tmp_path, script, lambda text: SEND if "RESULT" not in text else "done\n")


@pytest.mark.parametrize("later", [0, .05])
@pytest.mark.parametrize("how", ["said", "pressed", "by itself"])
def test_a_no_right_behind_a_yes_counts_until_it_is_done(tmp_path, how, later):
    """The words were understood while their finger was on its way to the other button. A quarter of a second later it was sent."""
    async def script(w):
        w.elsewhere = False
        call = w.driver.call

        async def slow(method, data=None, **p):
            if method == "settle":
                await asyncio.sleep(.25)
            return await call(method, data, **p)
        w.driver.call = slow
        w.settings._v |= {"confirm": "countdown" if how == "by itself" else "ask", "countdown_s": 3}
        w.s.submit("send it")
        await w.until(lambda: w.cards, 10)
        if how == "by itself":
            await w.until(lambda: w.s.agreed, 9)
        else:
            await w.say("ส่งเลย") if how == "said" else w.s.answer(w.cards[0]["id"], True)
        await asyncio.sleep(later)
        w.s.answer(w.cards[0]["id"], False)
        await asyncio.sleep(3)
        assert not w.driver.acts and "taken back their yes" in w.asked[-1]
        w.s.answer(w.cards[0]["id"], False)
        assert len(w.asked) == 2, "once is enough"
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n" if "taken back" in text else SEND)


@pytest.mark.parametrize("over", [False, True])
@pytest.mark.parametrize("more", ["", " and be quick"])
def test_who_types_in_the_middle_of_a_sentence_has_said_it_once(tmp_path, over, more):
    """It came once more with its end, and the AI did it twice. over: by then it has done what it knew."""
    async def script(w):
        w.elsewhere = False
        w.tell("start")
        w.tell("pause", "add a row")
        w.s.submit("in the second table")
        if over:
            await w.finished(9)
        w.tell("final", "add a row" + more, new=False)
        await asyncio.sleep(3)
        if over and more:
            assert "had begun with its first words: add a row" in w.asked[-1] and w.told == ["add a row and be quick"]
        else:
            assert sorted(w.told) == sorted(["add a row" + more, "in the second table"]) and len(w.begun) == 1
    scene(tmp_path, script, lambda text: "done\n" if over else "wait 30000\ndone\n")


@pytest.mark.parametrize("before,after,asked_at", [(500, 5, 5), (5, 500, None), (40, 40, 40)])
def test_how_long_it_goes_on_can_be_changed_while_it_does(tmp_path, before, after, asked_at):
    n = iter(range(1000))

    async def script(w):
        w.elsewhere = False
        w.settings.set("go_on_after", before)
        w.s.submit("sort all files")
        await w.until(lambda: w.s.task.turns == 3, 10)
        w.settings.set("go_on_after", after)
        await w.until(lambda: w.cards or w.s.task.turns == 60, 60)
        assert bool(w.cards) is (asked_at is not None) and w.s.task.turns == (asked_at or 60)
    scene(tmp_path, script, lambda text: f'click {next(n)} 1 "x"\nlook\n', first_delay=.1)


# ---------------------------------------------------------------- a service that does not answer


def test_hearing_gives_up_before_we_do():
    """It knows why nobody answers, and says so."""
    assert hearers.MOST < Z.PATIENCE


def test_nobody_waits_for_ever(tmp_path):
    """A mistake in whoever asks the service: it does not even give up when it is told to."""
    async def script(w):
        async def ask(sound, own):
            while True:
                try:
                    await asyncio.sleep(1000)
                except asyncio.CancelledError:
                    stubborn.append(own)
                    if len(stubborn) > 1:
                        raise
        stubborn, w.ask = [], ask
        await w.say("open the mail")
        await asyncio.sleep(Z.PATIENCE)
        assert w.told == ["open the mail"] and stubborn
        for t in asyncio.all_tasks():
            if t.get_name() == "second":
                t.cancel()
        await asyncio.sleep(.1)
    scene(tmp_path, script)


def test_a_mistake_of_ours_does_not_stop_the_line(tmp_path):
    """Words in a log are nobody's business, and the next one may be "stop"."""
    async def script(w):
        add = w.s._add
        w.s._add = lambda said: 1 / 0 if "Malee" in said.text else add(said)
        for name in ("Anan", "Malee", "Somchai"):
            await w.say(f"write to {name}")
        await asyncio.sleep(9)
        assert w.told == ["write to Anan", "write to Somchai"] and not w.s.second.waiting
        assert "ZeroDivisionError" in str(w.of("log")) and "Malee" not in str(w.of("log"))
        await w.say("หยุด")
        assert not w.s.busy
    scene(tmp_path, script, lambda text: "wait 30000\ndone\n")


# ---------------------------------------------------------------- the microphone, the ears, the choice


def test_the_microphone_stays_open_while_they_speak(tmp_path):
    """They have chosen 5 s. What they said behind a sentence that waited was no voice yet, and it closed in the middle of it."""
    async def script(w):
        w.settings.set("mic_off_s", 5)
        w.s.mic(True)
        closed = []

        async def ticks():
            while not closed:
                await asyncio.sleep(1)
                waits = w.s.second.waiting
                w.s.tick()
                if not w.s.mic_on:
                    closed.append(w.t)
                    assert not waits
        clock = asyncio.create_task(ticks())
        await w.say("ปิดเพลงให้หน่อย")
        await w.say("and then write to him that we meet on monday at nine", pace=.7)
        assert w.s.mic_on
        await asyncio.sleep(7)
        assert w.s.mic_on and w.s.second.waiting, "it may be a question to us, and they want to hear or say more"
        await clock
        assert len(w.begun) == 2 and w.told[-1].endswith("at nine")
    scene(tmp_path, script, lambda text: "done\n", slow=7.5)


def test_the_microphone_stays_open_for_somebody_who_thinks_aloud(tmp_path):
    """Their words waited at each short silence and were dropped when they went on, so the session had not heard a voice for a while."""
    async def script(w):
        w.settings.set("mic_off_s", 5)
        w.s.mic(True)
        w.tell("start")
        for i in range(1, 9):
            await asyncio.sleep(1)
            w.tell("pause", "and then " * i)
            w.s.tick()
        assert w.s.mic_on and not w.begun
    scene(tmp_path, script, slow=7.0)


def test_new_ears_count_from_one_again(tmp_path):
    """The words of the old silence number 1 answered for the new one: the old request came twice, and the new one never."""
    async def script(w):
        await w.say("open the letter to Anan")
        await asyncio.sleep(3)
        w.s.second.flush()
        w.n = 0
        await w.say("close the window please")
        await asyncio.sleep(3)
        assert [b[1] for b in w.begun] == [["open the letter to Anan"], ["close the window please"]]
    scene(tmp_path, script)


@pytest.mark.parametrize("upto", ["pause", "final"])
def test_when_the_ears_die_what_was_said_still_counts(tmp_path, upto):
    async def script(w):
        await w.say("open the letter to Anan", upto=upto)
        w.s.second.flush()
        for _ in range(12):
            await asyncio.sleep(1)
            w.s.tick()
        assert [b[1] for b in w.begun] == [["open the letter to Anan"]] and (await w.finished())["result"] == "done"
    scene(tmp_path, script, slow=8.0)


def test_a_service_that_is_chosen_while_they_speak_begins_with_the_next_sentence(tmp_path):
    """The ears have no longer all of the sound of this one. And when they go back to ours, nothing waits for the service any more."""
    async def script(w):
        w.elsewhere = False
        w.tell("start")
        w.elsewhere = True
        w.tell("partial", "open the male")
        w.s.second.hear("pause", None, text="open the male", n=7)
        w.s.second.hear("final", None, text="open the male", n=7)
        assert w.told == ["open the male"] and not w.questions
        await asyncio.sleep(1)
        await w.say("close the male", "close the mail")
        assert w.s.second.waiting
        w.elsewhere = False
        w.s.second.flush()
        assert w.told == ["close the male"] and not w.s.second.waiting
    scene(tmp_path, script)


@pytest.mark.parametrize("kind", ["send", "ask"])
def test_a_sentence_that_was_cut_off_approves_nothing(tmp_path, kind):
    async def script(w):
        w.s.submit("send it")
        await w.until(lambda: w.s.card_info, 10)
        w.tell("start")
        w.tell("final", "ส่งเลย", cut=True)
        await asyncio.sleep(2)
        assert not w.driver.acts and w.s.card_info
    scene(tmp_path, script, lambda text: SEND)


# ================================================================ with ours chosen


class ByTheWay(R.Ears):
    """As app.py hands on what the ears report. The sound may still come: whoever has left a service is told so sooner than the ears."""
    n = 0

    def hand_on(self, kind, text):
        self.n += kind == "pause"
        self.w.s.second.hear(kind, b"sound" if kind in ("pause", "final") else None, text=text, n=self.n)


def recorded(seed, folder, ears):
    """A random session, and every word to the driver, the bar and the ears in it, with its moment."""
    notes, worlds = [], []

    class Noted(R.World):
        Ears = ears

        def __init__(self, *a):
            super().__init__(*a)
            worlds.append(self)
            for who in ("driver", "bar", "ears"):
                self.note(who, getattr(self, who))

        def note(self, who, helper):
            cast = helper.cast

            def noted(event, data=None, /, **p):
                notes.append(f"{now():.6f} {who} {event} {p}")
                return cast(event, data, **p)
            helper.cast = noted

    async def go():
        await Noted(seed, folder).play()
    unheard = play(go, S, M, B, state, turn, Z)
    return notes, list(worlds[0].story), worlds[0].report(unheard)


@pytest.mark.parametrize("seed", range(40))
def test_with_our_own_recogniser_nothing_is_different(seed, tmp_path):
    """Not one event comes later, earlier, or is another one than if this file were not there."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    before, after = recorded(seed, tmp_path / "a", R.Ears), recorded(seed, tmp_path / "b", ByTheWay)
    assert len(before[0]) > 20 and before[2] == after[2]
    for was, is_ in ((before[0], after[0]), (before[1], after[1])):
        assert next(((a, b) for a, b in zip(was, is_) if a != b), None) is None and len(was) == len(is_)


# ================================================================ everything at random


class Sound:
    """What a real one would take megabytes for: how long it is, and what was really said."""

    def __init__(self, began, really):
        self.began, self.really, self.bytes = began, really, round(32_000 * (now() - began))

    def __len__(self):
        return self.bytes


class Service:
    """Hears better than ours, but it is slow or silent, and sometimes it hears something else altogether. It keeps the promises of Hearing.ask no better
    than it must."""

    def __init__(self, w):
        r = w.rng
        self.w, self.elsewhere, self.flipped = w, r.random() < .9, -1.0
        self.late = r.choice([(.05, .3), (.2, .8), (.3, 3), (1, 7), (6, 9)])
        self.silent, self.wrong, self.asked = r.choice([0, .05, .3]), r.choice([0, .1, .3]), set()

    async def ask(self, sound, own):
        w, r, j = self.w, self.w.rng, self.w.judge
        if not self.elsewhere and now() > self.flipped + .01:
            w.fault("the sound goes to somebody although ours is chosen", own)
        if Z._plain(own):
            w.fault("somebody is asked about a plain command", own)
        if sound.began in j.over:
            w.fault("somebody is asked about what was called off", own)
        if len(sound) > Z.LONG and sound.began not in j.finished:
            w.fault("somebody is asked about a long piece in the middle of it", own)
        if (sound.began, own) in self.asked:
            w.fault("somebody is asked the same twice", own)
        self.asked.add((sound.began, own))
        await w.nap(*self.late)
        x = r.random()
        if x < self.silent:
            if x < self.silent / 4:
                raise RuntimeError(sound.really)
            await asyncio.sleep(0 if x < self.silent / 2 else 1000)
            return None
        if r.random() < self.wrong:
            words = r.choice(["กด enter", "ปิดแท็บ", "scroll down", "yes", "ส่งเลย", "no", "โอเค", "ครับ", "ทำต่อ", "ปิดไมค์", "หยุด"])
            if quick.word_for(words) in (None, "stop") or len(own) <= 1.5 * len(words):        # the rest Hearing does not believe
                j.spoilt.add(sound.began)
                return words
        return sound.really


class Ears(R.Ears):
    """They count the silences and send the sound with the first event of each. They mishear, take a cough for a voice, and sometimes they are started
    anew without having died, because a model has arrived."""
    n, dropped = 0, False

    def open(self):
        super().open()
        self.n = 0
        if hasattr(self.w, "service"):
            self.w.s.second.flush()                # App._start, after their hello

    def die(self):
        if self.alive:
            super().die()
            self.back.put(("gone", "", 0.0, "", 0, False, False))               # what they had written still arrives before that

    def start_anew(self):
        if self.alive:
            self.w.tell("ears", "are started anew")
            self.w.mic_was_on, self.alive, self.listening = self.listening, False, False
            self.to.line.clear()
            self.back.line.clear()
            asyncio.get_running_loop().call_later(self.w.secs(.3, 1.5), self.open)

    def read(self, m):
        super().read(m)
        self.dropped = m[0] == "listen" and bool(m[1].get("dropped"))

    def heard(self, m):
        kind, text, began, really, n, sound, cut = m
        w, s = self.w, self.w.s
        if kind == "gone":
            s.second.flush()                       # App._died
            return
        w.tell("ears", kind, text, f"(really: {really})" if really != text and kind == "final" else "")
        w.came_in.append((began, kind, now()))
        w.said_in.setdefault(began, set()).update(R.TOKEN.findall(text))
        w.judge.arrives(kind, text, began)
        was, kinds = s.busy or bool(s._card), (quick.word_for(text), quick.word_for(text, "ask"))
        s.second.hear(kind, sound, text=text, cut=cut, n=n)
        if kind != "start" and kinds == ("stop", "stop") and began not in w.judge.over | w.judge.stops:
            if s.busy and was:
                w.fault("ours heard a stop, and it goes on", text)

    async def _utter(self, words, began, life):
        w, r = self.w, self.w.rng
        said, really, bad, sound = "", "", r.random() < .5, w.service.elsewhere
        if R.TOKEN.search(" ".join(words)):             # who cannot come to the point speaks for longer than LONG
            words = [x for word in words for x in (word, *["well"] * w.filler)]
        ours = [x if R.TOKEN.search(x) or not (bad and r.random() < .6) else x.translate(str.maketrans("aeiou", "eioua")) if x.isascii() else x[:-1] + "ษ"
                for x in words]

        def tell(kind, text="", new=False, cut=False):
            if self.alive and self.life is life:        # otherwise they crashed in the middle of it
                self.n += new
                self.back.put((kind, text, began, really, self.n, Sound(began, really) if new and sound else None, cut))
        tell("start")
        for i, (mine, true) in enumerate(zip(ours, words)):
            await w.nap(.1, .5)
            if self.life is life and not self.listening:
                return tell("final", said, True, self.dropped) if said else None
            said, really = f"{said} {mine}".strip(), f"{really} {true}".strip()
            if r.random() < .6:
                tell("partial", said)
            if i < len(words) - 1 and r.random() < (.1 if w.filler else .3):
                await w.nap(.256, .256)
                tell("pause", said, True)
                await w.nap(0, .308)
        await w.nap(.256, .256)
        tell("pause", said, True)
        for _ in range(r.choice([0, 0, 0, 0, 1, 2])):   # a cough: the same words, another silence
            await w.nap(.3, .6)
            tell("pause", said, True)
        await w.nap(.352, .352)
        tell("final", said)


class Judge(R.Judge):
    """What has to hold besides everything that holds without a service."""

    def __init__(self, w):
        super().__init__(w)
        # Sentences, by the moment they began: a word of them was heard; when their end came; gone on to the session; said before a stop; of which the
        # service has lost what matters; in the middle of which they have also written something.
        self.heard_of, self.finished, self.passed, self.over, self.spoilt, self.typed_in = set(), {}, [], set(), set(), set()
        self.came, self.answers, self.tasks = {}, [], []                # when each wish came; what was written as an answer
        self.hand_at, self.spoke_at, self.stops = -1.0, -1.0, set()     # when a hand took over; when a voice was heard; sentences that have stopped us
        self.going, self.fault = None, self.wrong                       # the sentence that the session is hearing right now

    def wrong(self, kind, *more):
        """Who writes in the middle of a sentence completes it as it is so far, and hears it once more with its end. That is so without a service too."""
        if kind != "the AI is told the same words again" or not self.wishes(self.typed_in) & set(R.TOKEN.findall(more[0])):
            self.w.fault(kind, *more)

    def wishes(self, sentences):
        return {token for b in sentences for token in self.w.said_in.get(b, ())}

    @property
    def waits(self):
        """When the end of the oldest sentence came that has not gone on yet. None: nothing waits."""
        return min((at for began, at in self.finished.items() if began not in self.passed), default=None)

    def arrives(self, kind, text, began):
        self.voice_at = self.spoke_at = now()
        if text:
            self.heard_of.add(began)
        if kind == "final" and text:
            self.finished[began] = now()
            self.came |= {token: now() for token in R.TOKEN.findall(text)}

    def stopped(self):
        """By the button, typed or spoken: it is over everything that was said before it. By hand also over the rest of what is being said: "stop, take
        the one below" is one sentence."""
        super().stopped()
        if self.going is not None:
            self.called_off = None
            self.stops.add(self.going)
        self.over |= {b for b in self.heard_of | {self.called_off} - {None} if self.going is None or b < self.going or b == self.going in self.passed}

    def goes_on(self, text, began, own, call):
        """The end of a sentence reaches the session."""
        s, late = self.w.s, now() - self.finished.get(began, now())
        if began in self.passed:
            self.fault("a sentence goes on twice", text)
        if self.passed and began < self.passed[-1]:
            self.fault("a later sentence has overtaken an earlier one", text)
        if late > Z.PATIENCE + .01:
            self.fault("a sentence has waited too long", f"{late:.2f} s", text)
        self.passed.append(began)
        card, told, paused = s._card if s._card and not s._card.answer.done() else None, [x.text for x in s.task.said] if s.busy else [], s.paused
        self.words(text, call, began)
        if began in self.over and s.busy and [x.text for x in s.task.said] != told:
            self.fault("what was said before a stop begins after it", text)
        if card and card.kind == "confirm" and card.answer.done() and card.answer.result() and (kind := card.shown["kind"]) != "long" \
                and quick.word_for(own or text, kind) != "yes" and not quick.yes_to_all(own or text, kind):
            self.fault("only the service has heard the yes", own, text)
        if paused and not s.paused and self.finished.get(began, now()) < self.hand_at:
            self.fault("their hand took over, and words from before let it go on", text)

    def words(self, text, call, began=None):
        if began is None:
            self.came |= {token: now() for token in R.TOKEN.findall(text)}
            self.typed_in |= {self.speaking, *self.heard_of} - set(self.passed)
        super().words(text, call, began)

    def step_sent(self, p):
        super().step_sent(p)
        s, since = self.w.s, self.waits
        if p["a"]["verb"] != "aim" and p["gen"] >= s.gen and s.busy and s.task.turns and since is not None and now() - since > .001:
            self.fault("a step although a finished sentence waits", p["a"]["verb"], p["a"]["text"])

    def step_done(self, a):
        t = self.w.s.task
        if t and not t.turns and getattr(t, "alone", ""):
            self.fault("a key for what only the service has heard", a["verb"], a["text"], "ours heard", t.alone)
        super().step_done(a)

    def emitted(self, event, p):
        super().emitted(event, p)
        if event in ("confirm", "ask", "guide") and self.waits is not None:
            self.fault("a question although a finished sentence waits", event)

    def ended(self, t):
        super().ended(t)
        if t.outcome == ("stopped", self.w.s.tr("no_answer")) and now() - self.spoke_at < 29 and now() - list(self.cards.values())[-1]["at"] < 299:
            self.fault("nobody has answered, it says, to somebody who speaks", [x.text for x in t.said])

    def odd(self):
        since = self.waits
        return super().odd() or (f"a sentence waits for {now() - since:.1f} s" if since is not None and now() - since > Z.PATIENCE + .1 else "")

    def in_the_end(self):
        if lost := [b for b in self.finished if b not in self.passed]:
            self.fault("sentences have never gone on", lost)
        told, undone, both = Counter(), Counter(), self.wishes(self.typed_in)
        for t in self.tasks:
            last = 0.0
            for token in R.TOKEN.findall(" ".join(x.text for x in t.said)):
                told[token] += 1
                undone[token] += t.outcome[0] != "done"         # it ended before they had finished speaking, and with the rest of the sentence it begins again
                if token not in both and token in self.came:
                    if self.came[token] < last:
                        self.fault("a wish has overtaken an earlier one", [y.text for y in t.said])
                    last = max(last, self.came[token])
        for token, n in told.items():
            if n - undone[token] > 1 and token not in both:
                self.fault("one wish counts twice", token)
        for token in self.wishes(self.finished.keys() - self.over - self.spoilt):
            if not told[token]:
                self.fault("a wish is lost without a word", token)
        for t, text in self.answers:
            if not any(text in x.text for x in t.said):
                self.fault("an answer that was written is lost", text)


class Storm(R.World):
    Judge, Ears = Judge, Ears

    def __init__(self, seed, folder):
        super().__init__(seed, folder)
        r, s = self.rng, self.s
        self.filler, self.shown = r.choice([0, 0, 0, 6]), {}            # how they speak
        self.came_in, self.said_in, self.own = [], {}, ""               # events of the ears: (sentence, kind, when); the wishes in each sentence; see passed_on
        s.settings._v["mic_off_s"] = r.choice([0, 5, 60])
        s.settings._v["answer_wait_s"] = self.answer_time = r.choice([8, 30, 300])
        self.service = s.second.hearing = Service(self)
        self.speech, s.speech = s.speech, self.passed_on
        run, reply, takeover, cast = s._run, s.reply, s.takeover, self.bar.cast

        def begins(t, *a, **k):
            t.alone = self.own
            if not any(t is x for x in self.judge.tasks):       # they have not pressed "try again"
                self.judge.tasks.append(t)
            run(t, *a, **k)

        def replies(id_, text):
            if s._card and s._card.id == id_ and s._card.kind == "ask" and not s._card.answer.done():
                self.judge.answers.append((s.task, text))
            reply(id_, text)

        def takes_over(kind):
            takeover(kind)
            if kind in ("key", "button"):
                self.judge.hand_at = now()

        def casts(event, data=None, /, **p):
            if event == "transcript":
                self.shown = p
                if p.get("wait") and self.judge.waits is None:
                    self.fault("the bar shows words that nobody listens to any more", p["text"])
            return cast(event, data, **p)
        s._run, s.reply, s.takeover, self.bar.cast = begins, replies, takes_over, casts

    def passed_on(self, kind, text="", cut=False, own="", at=0.0):
        """In the place of Session.speech: what Second passes on, and which sentence that belongs to."""
        began = next((b for b, k, t in reversed(self.came_in) if k == kind and t == (at or now())), None)
        self.tell("second", kind, text, f"(ours: {own})" if own else "", f"{now() - at:.2f} s later" if at and now() - at > .01 else "")
        self.own, self.judge.going = own, began

        def call():
            self.speech(kind, text, cut, own, at)
        if kind == "final" and (own or text):
            self.judge.goes_on(text, began, own, call)
        else:
            self.judge.half_a_sentence(text, call, began)
        self.own, self.judge.going = "", None

    def log(self, text):
        self.tell("log", text)
        if "failed: " in text and text != "the second hearing failed: RuntimeError":        # that is our service, and nobody hears what it has said
            self.fault("an exception in our own code", text)

    async def talks(self):
        while True:
            await self.nap(.05, 8 * self.pace)
            await asyncio.shield(self.job(self.ears.utter(self.wish())))
            if self.rng.random() < .3:                  # and at once another one behind it
                await self.nap(0, .3)
                await asyncio.shield(self.job(self.ears.utter(self.wish())))

    async def changes_things(self):
        """Another service, ours again, a service that rests for a while by itself; the phone in the place of the microphone; new ears."""
        r, s = self.rng, self.s
        while not self.calm:
            await self.nap(1, 30)
            x = r.random()
            if x < .45:
                self.service.elsewhere, self.service.flipped = not self.service.elsewhere or r.random() < .3, now()
                self.tell("world", "a service listens" if self.service.elsewhere else "ours is alone")
                if x < .3:
                    s.second.flush()               # App.change
                    self.service.asked.clear()          # it is another one now
            elif x < .7:
                s.mic(True, source="remote")
                await self.nap(1, 15)
                s.mic(False, source="remote", dropped=r.random() < .5)
            elif x < .85:
                self.ears.start_anew()
            elif s._card:
                s.shown(s._card.id)

    async def ticks(self):
        while not self.over:
            await asyncio.sleep(1)
            on, quiet, most = self.s.mic_on, now() - self.judge.spoke_at, self.s.settings["mic_off_s"]
            self.s.tick()
            if on and not self.s.mic_on and (self.judge.waits is not None or not most or quiet < most):
                self.fault("the microphone closes by itself", f"{quiet:.1f} s after a voice")

    async def play(self):
        self.job(self.changes_things(), "changes")
        await super().play()
        self.judge.in_the_end()
        if self.shown.get("wait") or self.s.second.waiting:
            self.fault("the bar still shows that somebody listens", self.shown)


@pytest.mark.parametrize("seed", SEEDS)
def test_whatever_happens(seed, tmp_path):
    worlds = []

    async def go():
        worlds.append(Storm(seed, tmp_path))
        await worlds[0].play()
    unheard = play(go, S, M, B, state, turn, Z)
    report = worlds[0].report(unheard)
    assert not report, report
