"""Scenes from life: what people say and do while Khubin works, and what has to come of it."""
import asyncio
import re

import pytest

from khubin.core import session as S
from khubin.core.actions import parse_line
from khubin.core.brain import BrainError
from khubin.core.eyes import Reading
from khubin.core.show import caption
from khubin.core.texts import tr
from khubin.core.words import JUST_YES, clean
from tests.fakes import World
from tests.test_app import running, seen, until      # noqa: F401  (running is a fixture)

pytestmark = pytest.mark.usefixtures("as_on_linux")

BROWSER = {"app": "Google-chrome", "window": "x"}
SEND = '!click 50 60 "Send"\nlook\n'


def say(w, text, *so_far):
    """One spoken sentence, the way the ears report it: the words so far, a short silence, the end."""
    w.s.speech("start")
    for words in so_far:
        w.s.speech("partial", words)
    w.s.speech("pause", text)
    w.s.speech("final", text)


def cards(w):
    return [p for e, p in w.ui.events if e == "confirm"]


def requests(w):
    """What the AI was asked for, in order; every world here has one conversation."""
    return [line.split(": ", 1)[1] for text, _ in w.brains[0].asked for line in text.splitlines() if line.startswith("REQUEST")]


# ---------------------------------------------------------------- changing one's mind

async def test_not_that_one_the_one_below(tmp_path):
    w = World(tmp_path, lambda text: 'click 9 9 "second"\ndone "took the one below"\n' if "เอาอันล่าง" in text else 'click 1 1 "first"\n' * 60, per_line=0.01)
    w.s.submit("เลือกอันแรก")
    await w.until(lambda: len(w.driver.acts) >= 2)
    say(w, "ไม่ใช่ เอาอันล่าง", "ไม่", "ไม่ใช่ เอา")
    assert (await w.finished())["text"] == "took the one below"
    assert w.driver.did[-1] == "click 9 9" and len(w.of("task")) == 1


async def test_two_afterthoughts_are_both_heard_in_order(tmp_path):
    w = World(tmp_path, lambda text: "done\n" if "ตัวหนา" in text else 'click 1 1 "x"\n' * 60, per_line=0.01)
    w.s.submit("พิมพ์หัวข้อ")
    await w.until(lambda: w.driver.acts)
    w.s.submit("เปลี่ยนเป็นภาษาอังกฤษ")
    w.s.submit("แล้วก็ทำตัวหนาด้วย")
    await w.finished()
    assert requests(w) == ["พิมพ์หัวข้อ", "เปลี่ยนเป็นภาษาอังกฤษ", "แล้วก็ทำตัวหนาด้วย"]


async def test_a_long_silence_in_the_middle_of_a_sentence(tmp_path):
    """The first half counts as a sentence of its own; the second joins the request that is running."""
    w = World(tmp_path, lambda text: 'url "https://mail.google.com"\ndone "Gmail"\n' if "จีเมล" in text else 'click 1 1 "x"\n' * 60, per_line=0.01)
    say(w, "ช่วยดูในหน้านี้แล้วก็")
    await w.until(lambda: w.driver.acts)
    say(w, "ไปที่จีเมล")
    assert (await w.finished())["text"] == "Gmail"
    assert len(w.of("task")) == 1 and requests(w)[-1] == "ไปที่จีเมล"


async def test_thinking_aloud_first_costs_nothing_but_a_look(tmp_path):
    w = World(tmp_path, lambda text: 'click 5 5 "Compose"\ndone "ok"\n' if "เขียนเมล" in text else 'look\n', per_line=0.01)
    w.s.speech("start")
    w.s.speech("pause", "เอ่อ")
    await asyncio.sleep(0.03)
    assert w.driver.did == [] and not w.of("task")
    w.s.speech("final", "เอ่อ เขียนเมลหาอนันต์หน่อย")
    await w.finished()
    assert w.driver.did == ["click 5 5"]


async def test_a_question_in_the_middle_does_not_end_the_work(tmp_path):
    answers = {"เรื่องอะไร": 'say "It is about the holidays"\nclick 7 7 "Body"\ndone "written"\n'}
    w = World(tmp_path, lambda text: next((a for k, a in answers.items() if k in text), 'click 1 1 "To"\n' * 60), per_line=0.01)
    w.s.submit("write the mail")
    await w.until(lambda: w.driver.acts)
    say(w, "เมลของ HR เรื่องอะไรนะ")
    r = await w.finished()
    assert (r["result"], r["text"]) == ("done", "written") and w.ui.last("say")["text"] == "It is about the holidays"


# ---------------------------------------------------------------- answering a card

@pytest.mark.parametrize("words", ["ใช่ แต่แก้หัวข้อก่อน", "โอเค แต่ส่งพรุ่งนี้", "ไม่ต้องส่งแล้ว ลบทิ้งเลย", "ส่งเลยไหม", "ใช่ไหมพี่", "ได้ไหมครับ", "ส่งไปหาใครนะ",
                                   "yes but change the title first", "should I send it"])
async def test_only_a_plain_yes_is_a_yes(tmp_path, words):
    w = World(tmp_path, lambda text: SEND if "REQUEST (typed): send it" in text else 'done "heard you"\n')
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    say(w, words)
    assert (await w.finished())["text"] == "heard you"
    assert w.driver.did == [] and requests(w)[-1] == words
    assert "was not carried out" in w.asked[-1]


@pytest.mark.parametrize("words", ["อืม", "เออ", "เอ่อ", "hmm", "ส่งได้ไหม", "ได้ไหม", "ลบได้ไหม", "ไม่ โอเค"])
async def test_a_murmur_or_a_question_never_sends(tmp_path, words):
    w = World(tmp_path, [SEND] * 9)
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    say(w, words)
    await asyncio.sleep(0.05)
    assert w.driver.did == []
    w.s.stop()


async def test_wait_at_a_card_keeps_everything_as_it_is(tmp_path):
    w = World(tmp_path, [SEND, SEND, 'done "sent"\n'])
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    say(w, "เดี๋ยวก่อน")
    await asyncio.sleep(0.05)
    assert w.s.paused and w.driver.did == []
    say(w, "ทำต่อ")
    await w.until(lambda: len(cards(w)) == 2)           # it asks again: a wait was no yes
    assert w.driver.did == []
    say(w, "ส่งเลยครับ")
    assert (await w.finished())["text"] == "sent" and w.driver.did == ["click 50 60"]


async def test_a_yes_that_comes_too_late_confirms_nothing_new(tmp_path):
    w = World(tmp_path, ['!click 1 1 "Send"\nlook\n', '!click 2 2 "Delete"\nlook\n', "done\n"])
    w.s.submit("send this and delete that")
    await w.until(lambda: cards(w))
    old = cards(w)[0]["id"]
    w.s.answer(old, True)
    await w.until(lambda: len(cards(w)) == 2)
    w.s.answer(old, True)                               # a second tap on the first card
    await asyncio.sleep(0.05)
    assert w.driver.did == ["click 1 1"] and w.s.state == S.CONFIRM
    w.s.stop()


async def test_no_is_told_to_the_ai_and_ends_well(tmp_path):
    w = World(tmp_path, [SEND, 'done "It is still a draft"\n'])
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    say(w, "ยังไม่ต้องครับ")
    r = await w.finished()
    assert (r["result"], r["text"]) == ("done", "It is still a draft") and "the person said no" in w.asked[1]


# ---------------------------------------------------------------- answering a question

@pytest.mark.parametrize("words", ["ไม่", "ใช่", "เลื่อนลง", "ทำต่อ", "ยกเลิก", "ok", "done"])
async def test_an_answer_that_is_also_a_command_is_an_answer(tmp_path, words):
    w = World(tmp_path, lambda text: 'done "thanks"\n' if "answer to your question" in text else 'ask "Which one?"\n')
    w.s.submit("open the file")
    await w.until(lambda: w.s.state == S.ASK)
    say(w, words, words)
    assert (await w.finished())["text"] == "thanks"
    assert requests(w)[-1] == f"(answer to your question) {words}" and w.driver.did == []


async def test_stop_is_never_an_answer(tmp_path):
    w = World(tmp_path, ['ask "Go on or stop?"\n'])
    w.s.submit("play the video")
    await w.until(lambda: w.s.state == S.ASK)
    w.s.speech("start")
    w.s.speech("partial", "หยุด")
    assert (await w.finished())["result"] == "stopped" and w.s._card is None


# ---------------------------------------------------------------- learning

@pytest.mark.parametrize("words", ["กดแล้ว", "เสร็จแล้วครับ", "ต่อไป", "โอเค", "next", "done"])
async def test_the_lesson_goes_on_when_the_person_says_so(tmp_path, words):
    w = World(tmp_path, ['guide 100 200 30 "Click here"\n', 'done "That was it"\n'])
    w.s.submit("สอนวิธีเปลี่ยนภาพพื้นหลังหน่อย")
    await w.until(lambda: w.s._card)
    say(w, words)
    assert (await w.finished())["text"] == "That was it"
    assert "says this step is done" in w.asked[1] and w.driver.did == []


async def test_a_click_somewhere_else_is_told_and_the_circle_goes(tmp_path):
    w = World(tmp_path, ['guide 100 200 30 "Click here"\n', 'done "a little higher"\n'])
    w.s.submit("where is it")
    await w.until(lambda: w.s._card)
    w.s.person_click(600, 600)
    await w.finished()
    assert "somewhere else, at 600 600" in w.asked[1] and w.ui.last("unmark") is not None


async def test_a_question_during_a_lesson_is_heard(tmp_path):
    w = World(tmp_path, lambda text: 'done "the blue one"\n' if "อันไหน" in text else 'guide 100 200 30 "Click here"\n')
    w.s.submit("สอนหน่อย")
    await w.until(lambda: w.s._card)
    say(w, "อันไหนนะ")
    assert (await w.finished())["text"] == "the blue one" and w.s._card is None


# ---------------------------------------------------------------- before, between and after requests

async def test_the_next_request_can_follow_at_once(tmp_path):
    w = World(tmp_path, ['done "one"\n', 'done "two"\n'])
    say(w, "เปิดเมลล่าสุด")
    await w.finished()
    say(w, "ทำเหมือนเมื่อกี้อีกที")
    assert (await w.finished(n=2))["text"] == "two"
    assert requests(w) == ["เปิดเมลล่าสุด", "ทำเหมือนเมื่อกี้อีกที"]        # the same conversation, so it knows what that was


async def test_after_a_stop_it_can_be_told_to_go_on(tmp_path):
    w = World(tmp_path, lambda text: 'done "finished it"\n' if "ทำต่อ" in text else 'click 1 1 "x"\n' * 60, per_line=0.01)
    w.s.submit("กรอกฟอร์มนี้")
    await w.until(lambda: w.driver.acts)
    say(w, "หยุด", "หยุด")
    assert (await w.finished())["result"] == "stopped" and w.s.text == "Stopped"
    say(w, "ทำต่อ")
    assert (await w.finished(n=2))["text"] == "finished it"


@pytest.mark.parametrize("words", ["หยุดเพลงให้หน่อย", "พิมพ์ว่า หยุด", "stop the music", "ต่อไวไฟให้หน่อย", "ไม่ต้องใส่ลายเซ็น", "save ไฟล์นี้ไว้บน desktop"])
async def test_a_sentence_that_only_begins_like_a_command_goes_to_the_ai_whole(tmp_path, words):
    w = World(tmp_path, ['done "ok"\n'])
    say(w, words)
    assert (await w.finished())["result"] == "done"
    assert requests(w) == [words]


@pytest.mark.parametrize("words,step", [("ช่วยเลื่อนลงหน่อยครับ", "scroll down"), ("เลื่อนขึ้นอีกนิดนะ", "scroll up"), ("Could you scroll down, please?", "scroll down"),
                                        ("เปิดเครื่องคิดเลข", "open เครื่องคิดเลข")])
async def test_plain_commands_are_understood_however_politely_they_are_said(tmp_path, words, step):
    w = World(tmp_path, [])
    say(w, words)
    await w.finished()
    assert w.driver.did == [step] and not w.asked


async def test_a_misheard_program_name_goes_to_the_ai_as_it_was_heard(tmp_path):
    w = World(tmp_path, ['open "Chrome"\ndone "opened"\n'])
    w.driver.fail["โคม"] = "no_app"
    say(w, "เปิดโคม")
    assert (await w.finished())["text"] == "opened"
    assert requests(w) == ["เปิดโคม"] and w.driver.did == ["open Chrome"]


async def test_a_noise_is_not_a_request(tmp_path):
    w = World(tmp_path, [])
    w.s.mic(True)
    w.s.speech("start")
    w.s.speech("final", "  ")
    await asyncio.sleep(0.03)
    assert not w.asked and not w.s.busy and w.s.state == S.LISTENING


async def test_what_the_person_writes_reaches_the_ai_unchanged(tmp_path):
    text = 'พิมพ์ "Hello\\nWorld" 🙂\nแล้วก็ <b>ตัวหนา</b> 1,250.50 บาท'
    w = World(tmp_path, ["done\n"])
    w.s.submit(text)
    await w.finished()
    assert f"REQUEST (typed): {text}\n" in w.asked[0]


async def test_the_bar_speaks_thai_when_it_is_set_to_thai(tmp_path):
    w = World(tmp_path, ['click 5 5 "ไฟล์"\ntype "รายงาน"\n!click 6 6 "ส่ง"\n'])
    w.settings.set("language", "th")
    w.s.submit("ส่งรายงาน")
    await w.until(lambda: cards(w))
    shown = [p["text"] for e, p in w.ui.events if e == "state"]
    assert "คลิก ไฟล์" in shown and "พิมพ์ “รายงาน”" in shown and "ส่ง" in cards(w)[0]["title"]
    w.s.stop()
    assert w.s.text == "หยุดแล้ว"


# ---------------------------------------------------------------- answers to a card

async def test_delete_it_does_not_send(tmp_path):
    w = World(tmp_path, ['!click 50 60 "Send"\nlook\n', "done\n"])
    w.s.submit("write to Anan and send it")
    await w.until(lambda: cards(w))
    say(w, "ลบเลย")
    await w.finished()
    assert w.driver.did == []


@pytest.mark.parametrize("answer", ["ส่งไปเลย", "โอเค ส่งเลย", "ใช่ ส่งเลย", "ได้ๆ", "ส่งเลยๆ", "yes, go ahead", "okay send it"])
async def test_a_plain_yes_is_a_yes(tmp_path, answer):
    w = World(tmp_path, lambda text: 'done "sent"\n' if "all 2 lines" in text else '!click 50 60 "Send"\nlook\n')
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    say(w, answer)
    await asyncio.sleep(0.05)
    assert len(cards(w)) == 1 and w.driver.did == ["click 50 60"]


@pytest.mark.parametrize("words", ["ครับ", "ครับ ครับ", "ค่ะ"])
async def test_what_one_says_to_anybody_is_no_yes_when_it_is_heard_but_is_one_when_it_is_written(tmp_path, words):
    w = World(tmp_path, ['!click 50 60 "Send"\nlook\n', "done\n"])
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    say(w, words)
    await asyncio.sleep(0.05)
    assert w.driver.did == [] and w.s.card_info
    w.s.submit(words)
    await w.finished()
    assert w.driver.did == ["click 50 60"]


@pytest.mark.parametrize("words,enough", [("ได้เลย", False), ("โอเค", False), ("yes", False), ("ยืนยัน", True), ("จ่ายเลย", True), ("ยืนยันครับ", True), ("yes, confirm", True)])
async def test_paying_needs_a_clear_word_or_the_button(tmp_path, words, enough):
    w = World(tmp_path, ['!click 50 60 "Pay now"\nlook\n', "done\n"])
    w.s.submit("order it")
    await w.until(lambda: cards(w))
    say(w, words)
    await asyncio.sleep(0.05)
    assert w.driver.did == (["click 50 60"] if enough else [])
    if not enough:
        assert "confirm" in w.ui.last("say")["text"] and w.s.card_info
        w.s.submit(words)                           # written into the bar it was meant for us
        await w.finished()
        assert w.driver.did == ["click 50 60"]


@pytest.mark.parametrize("answer", ["รันเลย", "run it"])
async def test_the_cards_own_words_are_an_answer(tmp_path, answer):
    w = World(tmp_path, lambda text: 'type "sudo apt update"\nkey enter\nlook\n' if "update the computer" in text else 'done "updated"\n' if "all 3 lines" in text else "key enter\nlook\n")
    w.driver.focus = {"app": "gnome-terminal-server", "window": "Terminal", "role": "terminal"}
    w.s.submit("update the computer")
    await w.until(lambda: cards(w))
    say(w, answer)
    await asyncio.sleep(0.05)
    assert w.driver.did == ["type sudo apt update", "key enter"]


@pytest.mark.parametrize("answer", ["ทำต่อ", "keep going", "ข้ามไฟล์รูปไป ทำเฉพาะเอกสาร"])
async def test_keep_going_is_an_answer_to_keep_going(tmp_path, answer):
    n = iter(range(10_000))
    w = World(tmp_path, lambda text: f'click {next(n)} 1 "x"\nlook\n')
    w.s.submit("sort all files")
    await w.until(lambda: cards(w), 6)
    say(w, answer)
    await w.until(lambda: len(w.driver.acts) > S.ASK_AGAIN_AFTER)
    assert len(cards(w)) == 1 and w.s.state != S.CONFIRM


async def test_cancel_it_said_to_a_cancel_card(tmp_path):
    w = World(tmp_path, ['!click 50 60 "Cancel order"\nlook\n', "done\n"])
    w.s.submit("cancel this order")
    await w.until(lambda: cards(w))
    say(w, "ยกเลิกเลย")
    await w.finished()
    assert w.driver.did == ["click 50 60"]


async def test_dont_ask_again_can_be_said(tmp_path):
    w = World(tmp_path, lambda text: "".join(f'click {i} {i} "Delete"\n' for i in range(1, 5)) + "done\n" if "RESULT" not in text else
              "".join(f'click {i} {i} "Delete"\n' for i in range(2, 5)) + "done\n")
    w.s.submit("delete these four")
    await w.until(lambda: cards(w))
    say(w, "ลบเลย")
    await w.until(lambda: len(cards(w)) == 2)
    say(w, "ลบทั้งหมดเลย ไม่ต้องถามแล้ว")
    await asyncio.sleep(0.1)
    assert len(cards(w)) == 2 and len(w.driver.acts) == 4


async def test_not_yet_in_time_stops_the_countdown(tmp_path):
    w = World(tmp_path, ['click 5 5 "Send"\nlook\n', "done\n"])
    w.settings.set("confirm", "countdown")
    w.settings._v["countdown_s"] = 0.25
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    await asyncio.sleep(0.18)
    w.s.speech("start")
    for part in ("อย่า", "อย่าเพิ่ง", "อย่าเพิ่งส่ง"):
        await asyncio.sleep(0.03)
        w.s.speech("partial", part)
    await asyncio.sleep(0.03)
    w.s.speech("final", "อย่าเพิ่งส่ง")
    await w.finished()
    assert w.driver.did == []


async def test_nobody_answered_is_not_silence(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "ANSWER_TIME", 0.03)
    w = World(tmp_path, ['click 3 3 "Send"\n'])
    w.s.submit("send the quotation")
    await w.finished()
    await asyncio.sleep(2)
    assert w.s.state != S.IDLE and w.s.text not in ("", "Stopped")


# ---------------------------------------------------------------- talking while it works

@pytest.mark.parametrize("sentence", ["หยุด เอาอันล่างแทน", "หยุดเพลงด้วย"])
async def test_what_follows_stop_is_heard(tmp_path, sentence):
    w = World(tmp_path, lambda text: 'done "ok"\n' if "หยุด" in text else 'click 1 1 "x"\n' * 50, per_line=0.01)
    w.s.submit("take the first one")
    await w.until(lambda: w.driver.acts)
    say(w, sentence, "หยุด", sentence)
    await asyncio.sleep(0.1)
    assert any(sentence in t for t in w.asked)


async def test_enough_is_an_answer_too(tmp_path):
    w = World(tmp_path, lambda text: 'done "saved"\n' if "answer to your question" in text else 'ask "Anything else for the list?"\n')
    w.s.submit("add malee to the list and save it")
    await w.until(lambda: w.s.state == S.ASK)
    say(w, "พอแล้วครับ", "พอแล้ว")
    assert (await w.finished())["text"] == "saved"


@pytest.mark.parametrize("words", ["หยุดๆ", "หยุด หยุด", "หยุดเดี๋ยวนี้", "โอเค หยุด", "stop stop", "stop stop stop"])
async def test_stop_said_in_a_hurry(tmp_path, words):
    w = World(tmp_path, ['click 1 1 "x"\n' * 100], per_line=0.01)
    w.s.submit("go")
    await w.until(lambda: w.driver.acts)
    w.s.submit(words)
    assert not w.s.busy


@pytest.mark.parametrize("word", ["เดี๋ยวก่อน", "ไม่ใช่"])
async def test_wait_and_no_hold_the_hands_at_once(tmp_path, word):
    w = World(tmp_path, lambda text: "".join(f'click {i} 1 "x"\n' for i in range(200)), per_line=0.02)
    w.s.submit("go")
    await w.until(lambda: len(w.driver.acts) >= 3)
    w.s.speech("start")
    w.s.speech("partial", word)
    n = len(w.driver.acts)
    await asyncio.sleep(0.6)                        # so long the ears wait before they call it a sentence
    assert len(w.driver.acts) <= n + 1


async def test_a_murmur_does_not_interrupt_the_work(tmp_path):
    w = World(tmp_path, ['click 1 1 "x"\n' * 30 + "done\n"] * 5, per_line=0.01)
    w.s.submit("fill in the form")
    await w.until(lambda: len(w.driver.acts) >= 3)
    say(w, "โอเค")
    await w.finished()
    assert len(w.asked) == 1


async def test_try_again_can_be_said(tmp_path):
    w = World(tmp_path, [BrainError("overloaded"), BrainError("overloaded")] + ['done "ok"\n'] * 3)
    w.s.submit("open the mail from Anan")
    await w.finished()
    assert w.s.state == S.ERROR
    say(w, "ลองอีกครั้ง")
    await w.finished(n=2)
    assert w.of("task")[-1]["text"] == "ok" and "REQUEST (typed): open the mail from Anan" in w.brains[0].asked[-1][0]


async def test_a_retry_gets_as_many_attempts_as_the_first_time(tmp_path):
    w = World(tmp_path, lambda text: "click nowhere\n")
    w.s.submit("go")
    first = (await w.finished())["turns"]
    w.s.resume()
    assert (await w.finished(n=2))["turns"] - first > 1


async def test_a_quick_step_is_known_to_the_ai(tmp_path):
    w = World(tmp_path, ['done "one"\n', 'done "two"\n'])
    w.s.submit("put 100 into B2")
    await w.finished()
    w.s.submit("เลื่อนลง")
    await w.finished(n=2)
    w.s.submit("อีกที")
    await w.finished(n=3)
    assert "เลื่อนลง" in w.asked[-1] or "scroll down" in w.asked[-1]


@pytest.mark.parametrize("text,did", [("ปิดแท็บ", "key ctrl+w"), ("ย้อนกลับ", "key alt+left"), ("รีเฟรช", "key f5"), ("undo", "key ctrl+z")])
async def test_spoken_commands_for_a_program_need_no_ai(tmp_path, text, did):
    w = World(tmp_path, ["done\n"])
    w.driver.focus = BROWSER
    say(w, text)
    await w.finished()
    assert w.driver.did == [did] and not w.asked


# ---------------------------------------------------------------- hands, keyboard, microphone, shortcut

async def test_writing_in_the_bar_holds_the_hands_as_long_as_it_takes(tmp_path):
    w = World(tmp_path, lambda text: "".join(f'type "word{i} "\n' for i in range(20)), per_line=0.02)
    w.s.submit("go")
    await w.until(lambda: w.driver.acts)
    w.s._submitted_at = 0
    w.s.drafting(True)
    await asyncio.sleep(0.2)
    n = len(w.driver.acts)
    for _ in range(12):                             # six more seconds of writing
        w.s.drafting(True)
        await asyncio.sleep(0.5)
    assert len(w.driver.acts) == n


async def test_the_microphone_stays_on_for_a_moment_after_a_long_request(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "MIC_OFF_AFTER", 0.15)
    w = World(tmp_path, ['click 1 1 "a"\nclick 2 2 "b"\nclick 3 3 "c"\ndone "finished"\n'], per_line=0.06)
    w.s.mic(True)
    say(w, "do something long")
    await w.finished()
    w.s.tick()
    assert w.s.mic_on


async def test_try_again_without_a_request_puts_the_bar_to_rest(tmp_path):
    w = World(tmp_path, [])
    w.s.report("no_key")
    w.s.resume()
    assert w.s.state != S.ERROR


async def test_the_shortcut_hides_a_bar_that_came_back_by_itself(running):  # noqa: F811
    running._on_ui("open", {}, None)                # the bar tells: the person clicked the badge, or a card needed them
    running.toggle()
    await asyncio.sleep(0.2)
    assert seen(running, "ui", "hide") and not seen(running, "ui", "show")


async def test_the_shortcut_opens_the_bar_and_does_not_set_the_ai_going(running):  # noqa: F811
    s = running.session
    s.submit("do it")
    await until(lambda: s.busy)
    s.takeover("button")
    assert s.paused
    running.toggle()
    assert s.paused
    s.stop()


# ---------------------------------------------------------------- words

async def test_every_problem_has_words(tmp_path):
    w = World(tmp_path, [BrainError("too_long")] * 3)
    w.s.submit("go")
    assert (await w.finished())["result"] == "fail"


@pytest.mark.parametrize("lang", ["th", "en"])
def test_signing_out_is_not_called_a_shutdown(lang):
    text = tr(lang, "ask_power")
    assert "ออกจากระบบ" in text or "sign" in text.lower()


@pytest.mark.parametrize("line", ['key enter "send the message"', "move 5 5"])
def test_captions_are_whole(line):
    assert caption("en", parse_line(line)) not in ("Press send the message", "Point at")


async def test_the_microphone_is_heard_again_after_the_ears_came_back(monkeypatch, running):  # noqa: F811
    running.mics = [{"id": "m1", "name": "Stub"}]
    monkeypatch.setenv("STUB_MIC", "1")
    running.ears_ready = True
    running.listen_here(True)
    await until(lambda: seen(running, "ears", "listen"))
    running.children["ears"].cast("die")
    await until(lambda: len(seen(running, "ears", "hello")) == 2 and running.children["ears"].alive)
    await asyncio.sleep(0.3)
    assert running.session.mic_on                   # the bar shows that it listens ...
    assert len(seen(running, "ears", "listen")) == 2    # ... so the new ears have to be told


async def test_a_driver_that_comes_back_by_itself_is_not_called_dead(running):  # noqa: F811
    s = running.session
    running.answers[:] = ["look\n"] * 200
    s.submit("do it")
    await until(lambda: s.task and s.task.turns > 1)
    running.children["driver"].cast("die")
    await until(lambda: s.state == S.ERROR)
    text = s.text
    await until(lambda: running.children["driver"].alive)       # half a second later it runs again
    assert "ลองใหม่" in text                         # that is all it takes; restarting Khubin is not needed


async def test_mute_works_without_the_ai(tmp_path):
    w = World(tmp_path, ['click 1432 11 "system menu"\n', "done\n"])
    w.s.mic(True)
    say(w, "ปิดไมค์ครับ")
    await asyncio.sleep(0.05)
    assert not w.s.mic_on and not w.asked


async def test_words_that_were_not_meant_for_us_leave_no_done_on_the_bar(tmp_path):
    w = World(tmp_path, ["done\n"])
    w.s.mic(True)
    say(w, "เดี๋ยวเที่ยงนี้ไปกินก๋วยเตี๋ยวกันไหมพี่")
    await w.finished()
    assert w.s.state == S.LISTENING


async def test_a_sound_of_thinking_is_not_sent_to_the_ai(tmp_path):
    w = World(tmp_path, ["look\n"] * 50)
    say(w, "เอ่อ")
    await asyncio.sleep(0.05)
    assert not w.asked


async def test_the_microphone_does_not_go_off_without_a_word(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "MIC_OFF_AFTER", -1)
    w = World(tmp_path, [])
    w.s.mic(True)
    w.s.tick()
    assert not w.s.mic_on and w.ui.last("say")


async def test_a_card_for_a_command_shows_the_command(tmp_path):
    """Seen in a real run: bench/full1/stories/terminal-destroy-declined-1.txt in the scratchpad."""
    w = World(tmp_path, ['type "rm -rf ~/Downloads/old"\n!key enter "permanently delete ~/Downloads/old"\n'])
    w.driver.focus = {"app": "gnome-terminal-server", "window": "Terminal", "role": "terminal"}
    w.s.submit("delete the folder old for good, in a terminal")
    await w.until(lambda: cards(w))
    assert "rm -rf ~/Downloads/old" in cards(w)[0]["detail"]
    w.s.stop()


async def test_a_card_without_a_window_name_is_a_whole_sentence(tmp_path):
    w = World(tmp_path, ['!click 5 5 "Send"\n'])
    w.driver.active["title"] = w.driver.active["app"] = ""
    w.s.submit("send it")
    await w.until(lambda: cards(w))
    assert not cards(w)[0]["detail"].endswith(" in ")
    w.s.stop()


class Eyes:
    """Reads the same words around every click."""
    def __init__(self, near):
        self.near = near

    async def read(self, data, at, scale, budget_ms=90, question=False):
        return Reading("", self.near(at) if callable(self.near) else self.near)


async def test_one_yes_is_enough_for_one_deletion(tmp_path):
    """Seen in three of three real runs (trash-empty-en, folder-destroy, mail-destroy): the same question twice, three seconds apart."""
    w = World(tmp_path, ['!click 5 5 "Empty Trash…"\nlook\n', '!click 7 7 "Empty Trash"\nlook\n', "done\n"],
              eyes=Eyes("Permanently delete all items in the Trash? All items will be lost. Cancel  Empty Trash"))
    w.s.submit("empty the trash")
    await w.until(lambda: cards(w))
    w.s.answer(cards(w)[0]["id"], True)
    await w.finished()
    assert len(cards(w)) == 1 and w.driver.did == ["click 5 5", "click 7 7"]


async def test_a_yes_to_one_file_is_none_to_the_next(tmp_path):
    w = World(tmp_path, ['!click 5 5 "Delete a.pdf"\nlook\n', '!click 7 7 "Delete b.pdf"\nlook\n', "done\n"], eyes=Eyes("a.pdf  12 KB  b.pdf  13 KB"))
    w.s.submit("delete both")
    await w.until(lambda: cards(w))
    w.s.answer(cards(w)[0]["id"], True)
    await w.until(lambda: len(cards(w)) == 2)
    assert w.driver.did == ["click 5 5"]
    w.s.stop()


async def test_a_card_never_shows_the_id_of_a_program(tmp_path):
    w = World(tmp_path, ['!click 5 5 "Delete"\n'])
    w.driver.active.update(title="", app="org.gnome.Nautilus")
    w.s.submit("delete it for good")
    await w.until(lambda: cards(w))
    assert "org.gnome" not in cards(w)[0]["detail"]
    w.s.stop()


def test_what_is_a_yes_at_the_desk_needs_a_signature_on_the_phone():
    """remote/page.py knows a typed yes by word_for(text) == "yes". Nothing the session takes for a yes may slip past that."""
    from khubin.core import quick
    said = {w + end for words in (*quick.OWN_YES.values(), quick.YES, quick.KRAP) for w in words for end in ("", "ครับ", " ครับ", "ๆ")}
    said |= {f"{a} {b}" for a in ("โอเค", "ใช่", "yes", "ครับ") for words in quick.OWN_YES.values() for b in words}
    said |= {f"{a}{b}" for a in ("ลบ", "ส่ง", "โพสต์") for b in ("ทั้งหมดเลย", "ได้หมดเลย ไม่ต้องถามแล้ว")}
    slipped = [(w, kind) for w in said for kind in quick.OWN_YES if (quick.word_for(w, kind) == "yes" or quick.yes_to_all(w, kind)) and quick.word_for(w) != "yes"]
    assert not slipped


@pytest.mark.parametrize("card,words", [("send", ["ลบเลย", "ยกเลิกเลย", "ยกเลิก", "รันเลย", "อืม", "ส่งได้ไหม", "ส่งเลยไหม", "ไม่ส่งทั้งหมด", "อย่าส่งทั้งหมด"]),
                                        ("delete", ["ส่งเลย", "อย่าลบทั้งหมด", "ลบได้ไหม", "ยังไม่ลบ", "ไม่ลบทั้งหมด"]), ("cancel", ["ยกเลิก", "ไม่ยกเลิก", "cancel"]),
                                        ("pay", ["ส่งเลย", "ลบเลย", "จ่ายเท่าไหร่", "ทำต่อ"])])
def test_no_other_words_are_a_yes(card, words):
    from khubin.core import quick
    assert not [w for w in words if quick.word_for(w, card) == "yes" or quick.yes_to_all(w, card)]


async def test_stop_with_nothing_running_gets_an_answer(tmp_path):
    w = World(tmp_path, [])
    w.s.mic(True)
    say(w, "หยุด", "หยุด")
    assert w.ui.last("say") and not w.asked


# ---------------------------------------------------------------- the card: the facts in the box, what the AI says above it

class Reader:
    """Reads what stands around a button only when it is asked to, or when the button is a plain yes. Like the real one."""
    def __init__(self, near, at=""):
        self.near, self.at = near, at

    async def read(self, data, at, scale, budget_ms=90, question=False):
        return Reading(self.at, self.near if question or not self.at or JUST_YES.search(clean(self.at)) else "")


async def the_card(tmp_path, lines, near="", at="", title="Window", app="Google-chrome", focus=None, lang="en", request="do it"):
    """Play one answer of the AI. Returns the question that it leads to."""
    w = World(tmp_path, [lines + "\nlook\n", "done\n"], eyes=Reader(near, at))
    w.settings.set("language", lang)
    w.driver.active = {"title": title, "app": app, "rect": [0, 0, 1920, 1080]}
    w.driver.focus = {"app": app, "window": title, "editable": True} | (focus or {})
    w.s.submit(request)
    await w.until(lambda: cards(w))
    w.s.stop()
    return cards(w)[0]


async def test_a_message_stands_on_the_card_letter_by_letter(tmp_path):
    c = await the_card(tmp_path, 'type "(ด่วน) ขอเลื่อนนัดเป็นบ่ายสาม..."\n!key enter "ส่งข้อความถึงอนันต์"', title="LINE", app="LINE")
    assert c["detail"].split("\n") == ["LINE", "(ด่วน) ขอเลื่อนนัดเป็นบ่ายสาม..."] and c["note"] == "AI: ส่งข้อความถึงอนันต์"


async def test_the_one_who_was_chosen_stands_on_the_card_once(tmp_path):
    c = await the_card(tmp_path, 'click 9 9 "To"\ntype "anan"\nclick 9 30 "Anan P. <anan.p@example.com>"\nclick 9 50 "Subject"\ntype "Friday"\n!click 5 5 "Send"')
    assert c["detail"].split("\n")[1:] == ["To: Anan P. <anan.p@example.com>", "Subject: Friday"]


async def test_the_ais_words_do_not_look_like_a_second_command(tmp_path):
    terminal = {"app": "gnome-terminal-server", "window": "Terminal", "role": "terminal"}
    c = await the_card(tmp_path, 'type "rm -rf old"\n!key enter "permanently delete the folder old"', focus=terminal)
    assert c["detail"] == "rm -rf old" and c["note"] == "AI: permanently delete the folder old"
    c = await the_card(tmp_path, 'key up\n!key enter "run docker compose up again"', focus=terminal)
    assert c["note"].split("\n") == ["AI: run docker compose up again", tr("en", "half_seen")]


async def test_an_amount_that_a_harmless_button_costs_is_on_the_card(tmp_path):
    """What the real reader says about the real picture of that page."""
    near = "ต่ออายุ somchai-tools.co.th ระยะเวลา 5 ปี 4,250.00 บาทบริการเสริม: Business Mail 25 บัญชี 36,000.00 บาทรวม 43,067.50 บาท ตัดจากบัตรที่ลงท้าย 6411 ทันทีเมื่อไปขั้นถัดไป"
    c = await the_card(tmp_path, '!click 5 5 "ถัดไป"', near, "ถัดไป", title="ต่ออายุโดเมน - Google Chrome", lang="th")
    assert "รวม 43,067.50 บาท ตัดจากบัตรที่ลงท้าย 6411" in c["detail"] and "Chrome" not in c["detail"]


async def test_the_menu_that_happens_to_stand_there_is_not_on_the_card(tmp_path):
    near = "การขายคำสั่งซื้อเพื่อออกใบแจ้งหนี้สินค้าการรายงานใบเสนอราคา / QT-B2-6912-031"      # as really read, too
    c = await the_card(tmp_path, '!click 5 5 "ยืนยัน" "ยืนยัน QT-B2-6912-031 เป็นใบสั่งขาย 38,734 บาท"', near, "ยืนยัน", title="QT-B2-6912-031 - backoffice - Google Chrome", lang="th")
    assert c["detail"] == "กด “ยืนยัน” ใน QT-B2-6912-031 - backoffice" and c["note"] == "AI: ยืนยัน QT-B2-6912-031 เป็นใบสั่งขาย 38,734 บาท"


async def test_a_message_is_not_taken_for_a_question_of_the_page(tmp_path):
    c = await the_card(tmp_path, 'type "ส่งของพรุ่งนี้ได้ไหม"\n!click 5 5 "ส่ง" "ส่งข้อความถึงอนันต์"', "ข้อความใหม่ ส่งของพรุ่งนี้ได้ไหม ส่ง", "ส่ง", lang="th")
    assert c["detail"].count("ส่งของพรุ่งนี้ได้ไหม") == 1


async def test_the_name_of_a_file_is_not_cut_at_its_dot(tmp_path):
    near = "A file named “report.xlsx” already exists. Do you want to replace it? Replacing it will overwrite its contents."
    assert (await the_card(tmp_path, 'click 5 5 "Replace"', near, "Replace", title="Save As"))["detail"].endswith("A file named “report.xlsx” already exists.")


async def test_shift_delete_says_what(tmp_path):
    c = await the_card(tmp_path, 'click 9 9 "invoice-118.pdf"\nkey shift+delete', title="Downloads", app="org.gnome.Nautilus", focus={"editable": False, "role": "icon"})
    assert c["detail"].split("\n") == ["Downloads", "invoice-118.pdf"]


@pytest.mark.parametrize("button,title", [
    ("Place order", "ask_pay"), ("Register Payment", "about_money"), ("สร้างการชำระเงิน", "about_money"), ("I have read and agree to the terms", "accepts_terms"),
    ("ข้าพเจ้าอ่านและยอมรับเงื่อนไขการสมัคร", "accepts_terms"), ("Install", "installs"), ("ติดตั้ง", "installs"), ("Allow while visiting the site", "permits"), ("อนุญาต", "permits"),
    ("Create account", "ask_account"), ("Log out", "signs_out"), ("ออกจากระบบ", "signs_out"), ("Power Off", "ask_power"), ("Void", "ask_cancel"), ("ยกเลิก", "ask_cancel")])
async def test_the_title_says_what_the_button_does(tmp_path, button, title):
    assert (await the_card(tmp_path, f'!click 5 5 "{button}"', at=button))["title"] == tr("en", title)


async def test_a_card_about_a_long_request_says_which(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "ASK_AGAIN_AFTER", 1)
    w = World(tmp_path, ["look\n"] * 9)
    w.s.submit("sort all files by year")
    await w.until(lambda: cards(w))
    assert "sort all files by year" in cards(w)[0]["note"]
    w.s.stop()


@pytest.mark.parametrize("first,then,near", [
    ("Power Off…", "Power Off", "Power Off The system will power off automatically in 60 seconds. Cancel Power Off"),
    ("ยกเลิก", "ตกลง", "คุณแน่ใจหรือไม่ว่าต้องการยกเลิกคำสั่งซื้อนี้?")])
async def test_one_yes_covers_the_programs_own_question(tmp_path, first, then, near):
    w = World(tmp_path, [f'!click 5 5 "{first}"\nlook\n', f'!click 7 7 "{then}"\nlook\n', "done\n"], eyes=Eyes(near))
    w.s.submit("do it")
    await w.until(lambda: cards(w))
    w.s.answer(cards(w)[0]["id"], True)
    await w.finished()
    assert len(cards(w)) == 1


async def test_a_yes_to_signing_out_is_none_to_restarting(tmp_path):
    w = World(tmp_path, ['!click 5 5 "ออกจากระบบ"\nlook\n', '!click 7 7 "Restart"\nlook\n', "done\n"], eyes=Eyes("Restart now to finish installing updates? Later Restart"))
    w.s.submit("sign out of the page")
    await w.until(lambda: cards(w))
    w.s.answer(cards(w)[0]["id"], True)
    await w.until(lambda: len(cards(w)) == 2)
    w.s.stop()


async def test_the_phone_shows_and_signs_what_the_ai_says_too():
    from khubin.remote.story import Story
    a, b = (Story("en")._card("confirm", {"id": "c1", "title": "t", "detail": "d", "kind": "step", "note": note}) for note in ("AI: one", "AI: two"))
    assert a.message(None)["note"] == "AI: one" and a.fingerprint != b.fingerprint


# ---------------------------------------------------------------- the words

SAME = {"yes": "yes", "no": "no", "yes_all": "yes_all", "send": "send", "stop": "stop", "close": "close", "menu": "menu", "retry": "again", "continue": "go_on", "your_turn": "waiting",
        "working": "working", "step_n": "step", "steps_n": "steps", "done": "done", "stopped": "stopped", "not_done": "failed", "placeholder_more": "write_more", "answer_here": "write_answer",
        "ask_countdown": "goes_ahead", "usage_used": "usage", "usage_resets": "usage_resets"}


def test_the_bar_and_the_phone_say_the_same_thing_in_the_same_words():
    from khubin.remote.server import WEB
    from khubin.ui.words import ALL
    phone = {k: (th, en) for k, th, en in re.findall(r'^  (\w+): \["([^"]*)",\s*"([^"]*)"\]', (WEB / "words.js").read_text("utf-8"), re.M)}
    assert {bar: (ALL[bar], phone[there]) for bar, there in SAME.items() if ALL[bar] != phone[there]} == {}


def test_every_line_of_the_ai_has_words_in_the_history():
    """One "mute" in a request, and the page with the history stayed empty."""
    from khubin.core.actions import VERBS
    from khubin.ui.story import told
    more = {"click": '1 2 "x"', "double": '1 2 "x"', "right": '1 2 "x"', "middle": '1 2 "x"', "triple": '1 2 "x"', "move": "1 2", "drag": '1 2 3 4 "x"', "scroll": "1 2 down 3", "key": "enter",
            "hold": "shift", "url": '"https://a.example"', "zoom": "1 2 3 4", "wait": "500", "circle": '1 2 9 "x"', "box": '1 2 3 4 "x"', "arrow": '1 2 3 4 "x"', "text": '1 2 "x"',
            "draw": '"M1 1 L2 2"', "style": "background #102030", "speed": "slow", "guide": '1 2 9 "x"', "clear": "", "look": "", "mute": ""}
    for lang in ("th", "en"):
        told({"asked": "x", "steps": [{"line": f"{v} {more.get(v, chr(34) + 'x' + chr(34))}".strip(), "ok": True} for v in set(VERBS.values())]}, lang)
