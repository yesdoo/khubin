import asyncio
import time
import types

import pytest

from khubin.core import session as S
from khubin.core.brain import BrainError
from khubin.core.eyes import Reading
from khubin.core.hands import TYPING
from khubin.core.prompt import WHY, Step, result_line
from khubin.core.texts import TEXTS
from khubin.core.turn import MOST_FAILURES
from khubin.driver.keys import PACES, PATIENCE
from khubin.wire import WireError
from tests.fakes import World
from tests.pace import SLOW

pytestmark = pytest.mark.usefixtures("as_on_linux")


async def test_steps_are_carried_out_in_order(tmp_path):
    w = World(tmp_path, ['click 10 20 "To"\ntype "anan@example.com"\nkey tab\ndone "Filled in"\n'])
    w.s.submit("fill in the address")
    r = await w.finished()
    assert (r["result"], r["text"], r["turns"], r["actions"]) == ("done", "Filled in", 1, 3)
    assert w.driver.did == ["click 10 20", "type anan@example.com", "key tab"]
    assert w.ui.states[:3] == ["thinking", "acting", "done"]
    assert "REQUEST (typed): fill in the address" in w.asked[0]
    assert w.brains[0].asked[0][1] == (b"picture1",)


async def test_the_first_step_runs_while_the_ai_is_still_writing(tmp_path):
    w = World(tmp_path, ['click 1 1 "a"\n' + 'click 2 2 "b"\n' * 5 + "done\n"], per_line=0.05)
    w.s.submit("go")
    await w.until(lambda: w.driver.acts)
    assert len(w.driver.acts) == 1 and not w.of("task")
    await w.finished()
    assert len(w.driver.acts) == 6


async def test_look_brings_a_new_picture_and_a_result(tmp_path):
    w = World(tmp_path, ['click 1 2 "File"\nlook\n', 'click 3 4 "Save"\ndone "Saved"\n'])
    w.s.submit("save the file under its own name")
    r = await w.finished()
    assert r["turns"] == 2
    assert w.driver.did == ["click 1 2", "click 3 4"]
    assert "RESULT: all 2 lines were carried out." in w.asked[1] and "REQUEST" not in w.asked[1]
    assert w.brains[0].asked[1][1] == (b"picture2",)


async def test_a_failed_step_stops_the_rest_and_the_ai_hears_why(tmp_path):
    w = World(tmp_path, ['click 1 1 "a"\nclick 2 2 "b"\nclick 3 3 "c"\ndone\n', 'done "ok"\n'])
    w.driver.fail["click"] = "stale"
    w.s.submit("go")
    await w.finished()
    assert w.driver.did == []
    assert "0 of 1 lines" in w.asked[1] and "changed before the click" in w.asked[1]


@pytest.mark.parametrize("was_empty,now_there,clicks", [
    (True, "Add another card", True),       # the AI has written where the button will be once the first card is there
    (True, "Delete list", False),
    (True, "", False),
    (False, "Add another card", False),     # there was something in the picture, and it has changed: a box is ticked now
])
async def test_a_button_that_turns_up_where_the_ai_expected_it(tmp_path, was_empty, now_there, clicks):
    w = World(tmp_path, ['click 5 5 "Add another card"\ndone\n', "done\n"])
    w.driver.changed[(5, 5)] = was_empty
    w.driver.names[(5, 5)] = {"name": now_there, "role": "button"}
    w.s.submit("add two cards to the list")
    await w.finished()
    assert (w.driver.did == ["click 5 5"]) is clicks
    if not clicks:
        assert "changed before the click" in w.asked[1]


async def test_a_button_that_has_moved_is_read_where_it_is_now(tmp_path):
    """The driver follows what moves all the time. What stands there was read where the thing had been in the picture."""
    w = World(tmp_path, ['click 5 5 "Play"\n', "done\n"])
    w.driver.moved[(5, 5)] = (60, 40)
    w.driver.names[(60, 40)] = {"name": "Pay now", "role": "button"}
    w.s.submit("catch the play button")
    await w.until(lambda: w.ui.last("confirm"))
    assert "Pay now" in w.ui.last("confirm")["detail"] and w.driver.did == []
    w.s.stop()


@pytest.mark.parametrize("said,cut,sent", [("ส่งเลย", False, True), ("ส่งเลย", True, False), ("ไม่ต้องส่ง", True, False)])
async def test_a_sentence_that_was_cut_off_approves_nothing(tmp_path, said, cut, sent):
    """The line dropped after "ส่งเลย". Perhaps they went on: "เดี๋ยวก่อน"."""
    w = World(tmp_path, ['click 50 60 "Send"\ndone\n', "done\n"])
    w.s.submit("send it to Anan")
    await w.until(lambda: w.ui.last("confirm"))
    w.s.speech("start")
    w.s.speech("pause", said)
    w.s.speech("final", said, cut=cut)
    await asyncio.sleep(0.05)
    assert (w.driver.did == ["click 50 60"]) is sent
    assert bool(w.ui.last("close_card")) is (sent or said != "ส่งเลย")


@pytest.mark.parametrize("asked,starts", [("password manager", False), ("text editor", True)])
async def test_a_blocked_program_does_not_start_under_another_name(tmp_path, asked, starts):
    w = World(tmp_path, [f'open "{asked}"\ndone\n', "done\n"])
    w.driver.apps = [{"name": "KeePassXC", "id": "org.keepassxc.KeePassXC", "exec": "keepassxc", "called": "password manager"},
                     {"name": "Text Editor", "id": "org.gnome.TextEditor", "exec": "gnome-text-editor", "called": "text editor"}]
    w.s.submit("have a look at what is in there")
    await w.finished()
    assert (w.driver.did == [f"open {asked}"]) is starts


async def test_what_the_person_left_on_a_command_line_is_not_run_without_a_question(tmp_path):
    """They had typed "rm -rf " in the terminal before they asked for anything. Our "ls" would be added to it."""
    w = World(tmp_path, ['type "ls"\nkey enter\ndone\n'] * 3)
    w.driver.focus = {"app": "gnome-terminal-server", "window": "~", "role": "terminal", "xid": 7, "typed": 7}
    w.s.submit("what is in this folder")
    await w.until(lambda: w.ui.last("confirm"))
    assert w.ui.last("confirm")["kind"] == "command" and w.driver.did == ["type ls"]
    w.s.answer(w.ui.last("confirm")["id"], True)
    await w.finished()
    w.ui.events.clear()
    w.s.submit("once more please")                      # they have not touched it since
    await w.finished(n=2)
    assert not w.ui.last("confirm") and w.driver.did[-1] == "key enter"


async def test_the_ai_hears_which_key_there_is_not_and_which_programs_come_near(tmp_path):
    """All it heard was "bad", and what the driver knows of programs with a similar name was dropped."""
    w = World(tmp_path, ['key fn+f5\ndone\n', 'open "video player"\ndone\n', "done\n"])
    call, wrong = w.driver.call, {"fn+f5": WireError("bad", "unknown key: fn"), "video player": WireError("no_app", "no program fits", {"suggestions": ["Videos", "Cheese"]})}

    async def refusing(method, data=None, **p):
        if method == "act" and (e := wrong.pop(p["a"]["text"], None)):
            raise e
        return await call(method, data, **p)
    w.driver.call = refusing
    w.s.submit("play the holiday film for me")
    await w.finished()
    assert "Not done: key fn+f5 — unknown key: fn." in w.asked[1]
    assert "no such program is installed" in w.asked[2] and "Videos, Cheese" in w.asked[2]


async def test_the_ai_hears_what_stands_there_instead_of_its_text(tmp_path):
    """The driver of Windows looks at what a program has made of a text. The request goes on: the AI can put it right."""
    w = World(tmp_path, ['type "Total: 25"\nkey enter\ndone\n', "done\n"])
    call = w.driver.call

    async def refusing(method, data=None, **p):
        if method == "act" and p["a"]["verb"] == "type":
            raise WireError("garbled", "the program has made something else of the text: 'TOTAL' stands there instead of 'Total: 25'")
        return await call(method, data, **p)
    w.driver.call = refusing
    w.s.submit("write the total")
    await w.finished()
    assert "'TOTAL' stands there" in w.asked[1] and "key enter" not in w.driver.did


def test_every_step_that_failed_is_reported_with_its_own_reason():
    """A step that was broken off is heard of late, perhaps together with one that failed after it. That one was "skipped"."""
    text = result_line([Step('open "Calc"', False, "broken_off"), Step("click 5 5", False, "stale")])
    assert "0 of 2 lines" in text and "broken off" in text and "changed before the click" in text and "skipped" not in text


async def test_a_line_that_cannot_be_understood_is_reported_back(tmp_path):
    w = World(tmp_path, ['click the button\nkey enter\n', "done\n"])
    w.s.submit("go")
    await w.finished()
    assert w.driver.did == [] and "click needs x y" in w.asked[1]


@pytest.mark.parametrize("how,yes", [("button", True), ("button", False), ("ส่งเลย", True), ("ไม่ต้องครับ", False), ("Go ahead and send it.", True)])
async def test_sending_waits_for_the_person(tmp_path, how, yes):
    w = World(tmp_path, ['click 50 60 "Send"\nlook\n', 'done "ok"\n'])
    w.s.submit("send it to Anan")
    await w.until(lambda: w.ui.last("confirm"))
    await asyncio.sleep(0.05)
    assert w.driver.did == [] and w.s.state == S.CONFIRM
    card = w.ui.last("confirm")
    assert card["kind"] == "send" and "Send" in card["detail"] and card["seconds"] is None
    if how == "button":
        w.s.answer(card["id"], yes)
    else:
        w.s.speech("final", how)
    await w.finished()
    assert w.driver.did == (["click 50 60"] if yes else [])
    assert ("the person said no" in w.asked[1]) is not yes
    assert w.ui.last("close_card")["id"] == card["id"]


async def test_the_mouse_is_free_while_a_card_waits(tmp_path):
    w = World(tmp_path, ['click 50 60 "Send"\n', "done\n"])
    w.s.submit("send")
    await w.until(lambda: w.s.state == S.CONFIRM)
    assert [p["on"] for e, p in w.driver.casts if e == "arm"][-1] is False
    w.s.takeover("move")                            # the person moves towards the button
    assert w.s.state == S.CONFIRM and not w.s.paused
    w.s.answer(w.ui.last("confirm")["id"], True)
    await w.finished()


async def test_what_we_read_ourselves_beats_what_the_ai_says(tmp_path):
    w = World(tmp_path, ['click 5 5 "Next"\n', "done\n"])
    w.driver.names[(5, 5)] = {"name": "Pay ฿1,250 now", "role": "button", "app": "Google-chrome"}
    w.s.submit("continue")
    await w.until(lambda: w.ui.last("confirm"))
    assert w.ui.last("confirm")["kind"] == "pay"
    w.s.answer(w.ui.last("confirm")["id"], False)
    await w.finished()
    assert w.driver.did == []


async def test_countdown_sends_by_itself_but_never_deletes_by_itself(tmp_path):
    w = World(tmp_path, ['click 5 5 "Send"\nclick 6 6 "Delete"\n', "done\n"])
    w.settings.set("confirm", "countdown")
    w.settings._v |= {"countdown_s": 0.05, "answer_wait_s": 0.2}
    w.s.submit("send then delete")
    r = await w.finished()
    assert w.driver.did == ["click 5 5"] and r["result"] == "stopped"


async def test_yes_to_all_covers_the_same_kind_in_this_request_only(tmp_path):
    w = World(tmp_path, ['click 1 1 "Delete"\nclick 2 2 "Delete"\nclick 3 3 "Delete"\ndone\n', 'click 4 4 "Delete"\ndone\n'])
    w.s.submit("delete all three")
    await w.until(lambda: w.ui.last("confirm"))
    assert w.ui.last("confirm")["offer_all"] is False
    w.s.answer(w.ui.last("confirm")["id"], True)
    await w.until(lambda: len([1 for e, _ in w.ui.events if e == "confirm"]) == 2)
    assert w.ui.last("confirm")["offer_all"] is True
    w.s.answer(w.ui.last("confirm")["id"], True, all_=True)
    await w.finished()
    assert len(w.driver.acts) == 3
    w.s.submit("delete one more")
    await w.until(lambda: len([1 for e, _ in w.ui.events if e == "confirm"]) == 3)
    w.s.stop()


async def test_a_new_instruction_is_heard_at_once(tmp_path):
    w = World(tmp_path, lambda text: 'done "blue"\n' if "make it blue" in text else 'click 1 1 "x"\n' * 50, per_line=0.02)
    w.s.submit("make it red")
    await w.until(lambda: len(w.driver.acts) >= 2)
    gen = w.driver.gen
    w.s.submit("no wait, make it blue")
    n = len(w.driver.acts)
    r = await w.finished()
    assert r["text"] == "blue" and w.driver.gen > gen
    assert len(w.driver.acts) <= n + 1
    assert "REQUEST (typed): no wait, make it blue" in w.asked[-1]


async def test_stop_means_nothing_more_happens(tmp_path):
    w = World(tmp_path, ['click 1 1 "x"\n' * 100], per_line=0.005)
    w.driver.act_time = 0.02
    w.s.submit("go")
    await w.until(lambda: len(w.driver.acts) >= 3)
    w.s.stop()
    n = len(w.driver.acts)
    r = await w.finished()
    await asyncio.sleep(0.15)
    assert len(w.driver.acts) == n and r["result"] == "stopped"
    assert [p["on"] for e, p in w.driver.casts if e == "arm"][-1] is False
    assert not w.s.busy and w.s.text == "Stopped"


@pytest.mark.parametrize("phrase", ["หยุด", "stop", "พอแล้วครับ"])
async def test_a_spoken_stop_works_before_the_sentence_is_finished(tmp_path, phrase):
    w = World(tmp_path, ['click 1 1 "x"\n' * 100], per_line=0.01)
    w.s.submit("go")
    await w.until(lambda: w.driver.acts)
    w.s.speech("start")
    w.s.speech("partial", phrase)
    assert not w.s.busy
    w.s.speech("final", phrase)
    await w.finished()
    assert len(w.of("task")) == 1


async def test_a_nudge_of_the_mouse_pauses_and_it_goes_on_by_itself(tmp_path):
    w = World(tmp_path, lambda text: 'done "ok"\n' if "used the mouse" in text else 'click 1 1 "x"\n' * 50, per_line=0.02)
    w.settings._v["hand_wait_s"] = 0.08 * SLOW
    w.s.submit("go")
    await w.until(lambda: w.driver.acts)
    w.s.takeover("move")
    assert w.s.state == S.PAUSED
    n = len(w.driver.acts)
    await asyncio.sleep(0.05)
    w.s.hand("move")                                # still moving
    await asyncio.sleep(0.05)
    assert w.s.paused
    r = await w.finished()
    assert r["text"] == "ok" and len(w.driver.acts) == n


async def test_a_click_of_the_person_waits_until_told(tmp_path):
    w = World(tmp_path, lambda text: 'done "ok"\n' if "used the mouse" in text else 'click 1 1 "x"\n' * 50, per_line=0.02)
    w.settings._v["hand_wait_s"] = 0.03
    w.s.submit("go")
    await w.until(lambda: w.driver.acts)
    w.s.takeover("move")
    w.s.hand("button")                              # first the mouse moved, then they clicked: real work
    await asyncio.sleep(0.15)
    assert w.s.paused and not w.of("task")
    w.s.submit("ทำต่อ")
    assert (await w.finished())["text"] == "ok"


async def test_the_paused_bar_speaks_of_talking_only_while_somebody_listens(tmp_path):
    w = World(tmp_path, ['click 1 1 "x"\n' * 50], per_line=0.02)
    w.s.submit("do a")
    await w.until(lambda: w.driver.acts)
    w.s.takeover("key")
    assert w.s.state == S.PAUSED and w.s.sub == "Press ▶ when you are ready", "no microphone here, or it is off"
    w.s.mic(True)
    assert w.s.state == S.PAUSED and "say “continue”" in w.s.sub
    w.s.mic(False)
    assert "say" not in w.s.sub
    w.s.resume()
    w.s.takeover("move")
    w.s.mic(True)
    assert w.s.paused and w.s.sub == "", "after a nudge it goes on by itself"
    w.s.stop()


async def test_typing_something_new_ends_the_pause(tmp_path):
    w = World(tmp_path, lambda text: 'done "b"\n' if "do b" in text else 'click 1 1 "x"\n' * 50, per_line=0.02)
    w.s.submit("do a")
    await w.until(lambda: w.driver.acts)
    w.s.takeover("key")
    w.s.submit("do b instead")
    assert (await w.finished())["text"] == "b"


async def test_it_starts_while_the_person_is_still_talking_but_only_with_harmless_steps(tmp_path):
    w = World(tmp_path, ['open "Chrome"\nkey ctrl+l\ndone\n'])
    w.s.speech("start")
    w.s.speech("partial", "open Chrome and")
    w.s.speech("pause", "open Chrome and then go to the address bar")
    await w.until(lambda: w.driver.acts)
    await asyncio.sleep(0.05)
    assert w.driver.did == ["open Chrome"]
    assert "may still be talking" in w.asked[0]
    w.s.speech("final", "open Chrome and then go to the address bar")
    await w.finished()
    assert w.driver.did == ["open Chrome", "key ctrl+l"] and len(w.asked) == 1


async def test_a_longer_sentence_replaces_the_shorter_one(tmp_path):
    w = World(tmp_path, lambda text: 'type "b"\ndone\n' if "and type b" in text else 'open "Notes"\ntype "a"\ndone\n')
    w.s.speech("pause", "open the notes window and")
    await w.until(lambda: w.driver.acts)
    w.s.speech("final", "open the notes window and type b")
    await w.finished()
    assert w.driver.did == ["open Notes", "type b"]
    assert "open the notes window and type b" in w.asked[-1] and "still be talking" not in w.asked[-1]


async def test_the_ai_hears_that_a_sentence_is_over_when_its_end_never_comes(tmp_path, monkeypatch):
    """The ears were restarted in the middle of it. The AI had been told to take only the steps that are certain, and waited."""
    monkeypatch.setattr(S, "SENTENCE_LOST", -1)
    w = World(tmp_path, lambda text: 'type "hello"\ndone "ok"\n' if "finished speaking" in text else 'open "Notes"\nlook\n')
    w.s.speech("pause", "open the notes window and write hello")
    await w.until(lambda: w.driver.acts)
    w.s.tick()
    assert (await w.finished())["text"] == "ok"


async def test_early_start_can_be_switched_off(tmp_path):
    w = World(tmp_path, ['open "Chrome"\ndone\n'])
    w.settings.set("start_early", False)
    w.s.speech("pause", "open Chrome and go to example dot com")
    await asyncio.sleep(0.05)
    assert not w.asked
    w.s.speech("final", "open Chrome and go to example dot com")
    await w.finished()
    assert w.driver.did == ["open Chrome"]


async def test_a_question_is_answered_by_typing_or_talking(tmp_path):
    w = World(tmp_path, lambda text: 'done "sent to Anan"\n' if "answer to your question) Anan" in text else 'ask "Who?"\nclick 1 1 "x"\n')
    w.s.submit("send the report")
    await w.until(lambda: w.s.state == S.ASK)
    assert w.ui.last("ask")["text"] == "Who?"
    w.s.speech("final", "Anan")
    assert (await w.finished())["text"] == "sent to Anan"
    assert w.driver.did == []


async def test_a_question_nobody_answers_does_not_wait_all_night(tmp_path):
    w = World(tmp_path, ['ask "Who?"\n'])
    w.settings._v["answer_wait_s"] = 0.05
    w.s.submit("send the report")
    assert (await w.finished())["result"] == "stopped"


async def test_teaching_waits_for_the_persons_own_click(tmp_path):
    w = World(tmp_path, ['guide 100 200 30 "Click here"\n', 'done "That is it"\n'])
    w.s.submit("show me how to change the wallpaper")
    await w.until(lambda: w.ui.last("mark"))
    op = w.ui.last("mark")["ops"][0]
    assert (op["op"], op["x"], op["y"], op["r"], op["label"]) == ("circle", 100, 200, 30, "Click here")
    assert ("watch", {"clicks": True, "changes": False}) in w.driver.casts
    w.s.takeover("move")                            # moving the mouse is what we asked for
    assert not w.s.paused
    w.s.person_click(105, 195)
    await w.finished()
    assert "inside your circle" in w.asked[1] and w.driver.did == []
    assert any(e == "unmark" for e, _ in w.ui.events)


async def test_what_the_ai_drew_goes_with_the_page_that_it_was_drawn_on(tmp_path):
    w = World(tmp_path, ['circle 50 50 20 "here"\nask "Do you see it?"\n', 'done "Good"\n'])
    drawn = lambda: [e for e, _ in w.ui.events if e in ("mark", "unmark")][-1] == "mark"
    w.s.submit("where is the save button")
    await w.until(lambda: w.s.state == S.ASK)
    w.s.screen_changed(0.9)                         # the work goes on, and the drawing belongs to it
    assert drawn()
    w.s.submit("yes")
    await w.finished()
    w.s.screen_changed(0.1)                         # something small, a clock perhaps
    assert drawn()
    w.s.screen_changed(0.9)
    assert not drawn() and ("watch", {"clicks": False, "changes": False}) in w.driver.casts


async def test_problem_with_the_key_is_shown_and_can_be_retried(tmp_path):
    w = World(tmp_path, [BrainError("bad_key", "401"), 'done "ok"\n'])
    w.s.submit("go")
    r = await w.finished()
    assert r["result"] == "fail" and w.s.state == S.ERROR
    assert w.ui.last("state")["text"] == "The AI does not accept this key" and w.ui.last("state")["sub"].startswith("Check it, or enter another one")
    w.s.resume()
    assert (await w.finished(n=2))["text"] == "ok"
    assert "REQUEST (typed): go" in w.asked[-1] and w.s.trouble_code == ""      # `khubin status` went on speaking of the trouble


async def test_the_usage_limit_says_when_it_is_over(tmp_path):
    w = World(tmp_path, [BrainError("limit", "five hour", resets_at=int(time.time()) + 3600)])
    w.s.submit("go")
    await w.finished()
    assert w.ui.last("state")["text"].startswith("Your usage limit for the AI") and "Available again" in w.ui.last("state")["sub"]


async def test_a_dead_driver_ends_in_a_clear_message(tmp_path):
    w = World(tmp_path, ["done\n"])
    w.driver.gone = True
    w.s.submit("do something")
    assert (await w.finished())["result"] == "fail"
    assert w.s.state == S.ERROR and w.s.trouble_code == "driver_dead"


async def test_a_bug_of_ours_never_leaves_the_bar_hanging(tmp_path):
    w = World(tmp_path, ['click 1 1 "x"\n'])
    w.s.guard.before_click = lambda *a: 1 / 0
    w.s.submit("go")
    assert (await w.finished())["result"] == "fail"
    assert w.s.state == S.ERROR and any("ZeroDivision" in p["text"] for p in w.of("log"))


async def test_plain_commands_need_no_ai(tmp_path):
    w = World(tmp_path, ["done\n"])
    w.s.submit("เลื่อนลงหน่อย")
    r = await w.finished()
    assert w.driver.did == ["scroll down"] and not w.asked and r["result"] == "done"


async def test_plain_commands_depend_on_the_program_in_front(tmp_path):
    w = World(tmp_path, ['done "ai"\n'])
    w.driver.focus = {"app": "Google-chrome", "window": "x"}
    w.s.submit("ปิดแท็บ")
    await w.finished()
    assert w.driver.did == ["key ctrl+w"] and not w.asked
    w.driver.focus = {"app": "gnome-text-editor", "window": "x"}
    w.s.submit("ปิดแท็บ")
    assert (await w.finished(n=2))["text"] == "ai"


async def test_an_unknown_program_goes_to_the_ai(tmp_path):
    w = World(tmp_path, ['url "https://www.youtube.com"\ndone "opened"\n'])
    w.driver.fail["youtube"] = "no_app"
    w.s.submit("เปิด YouTube")
    assert (await w.finished())["text"] == "opened"
    assert w.driver.did == ["url https://www.youtube.com"]


async def test_zoom_sends_the_enlarged_part_with_the_next_picture(tmp_path):
    w = World(tmp_path, ["zoom 10 10 200 100\n", 'done "it says 42"\n'])
    w.s.submit("what does the small print say")
    await w.finished()
    assert w.brains[0].asked[1][1] == (b"crop", b"picture2") and "enlarged" in w.asked[1]


async def test_a_plain_answer_in_words_is_shown(tmp_path):
    w = World(tmp_path, ["There are three unread mails.\n"])
    w.s.submit("how many unread mails")
    r = await w.finished()
    assert (r["result"], r["text"]) == ("done", "There are three unread mails.")


async def test_programs_on_the_list_are_left_alone(tmp_path):
    w = World(tmp_path, ['click 5 5 "Copy password"\n', 'type "x"\n', "done\n"])
    w.driver.active["app"] = "KeePassXC"
    w.driver.focus = {"app": "org.keepassxc.KeePassXC", "window": "Passwords"}
    w.s.submit("go")
    await w.finished()
    assert w.driver.did == [] and "must not use" in w.asked[1] and "must not use" in w.asked[2]


async def test_password_fields_are_left_to_the_person(tmp_path):
    w = World(tmp_path, ['type "hunter2"\nkey enter\n', "done\n"])
    w.driver.focus = {"app": "Google-chrome", "window": "Sign in", "password": True}
    w.s.submit("log in")
    await w.finished()
    assert w.driver.did == [] and "only the person types there" in w.asked[1]


async def test_going_round_in_circles_ends(tmp_path):
    w = World(tmp_path, lambda text: 'click 1 1 "x"\nlook\n')
    w.s.submit("go")
    r = await w.finished()
    assert r["result"] == "fail" and r["turns"] == 5
    assert any("three times" in t for t in w.asked)


@pytest.mark.parametrize("after", [None, 5])
async def test_a_very_long_job_asks_before_going_on(tmp_path, after):
    n = iter(range(1000))
    w = World(tmp_path, lambda text: f'click {next(n)} 1 "x"\nlook\n')
    if after:
        w.settings.set("go_on_after", after)
    w.s.submit("go")
    await w.until(lambda: w.ui.last("confirm"), 6)
    assert w.ui.last("confirm")["kind"] == "long" and len(w.driver.acts) == (after or 40)
    w.s.answer(w.ui.last("confirm")["id"], False)
    assert (await w.finished())["result"] == "stopped"


@pytest.mark.parametrize("line", ['click 5 5 "Send"', 'ask "Who?"', 'guide 5 5 20 "here"'])
async def test_stop_closes_an_open_card(tmp_path, line):
    w = World(tmp_path, [line + "\n"])
    w.s.submit("go")
    await w.until(lambda: w.s._card)
    w.s.stop()
    assert (await w.finished())["result"] == "stopped"
    assert w.s._card is None and w.driver.did == [] and w.ui.last("close_card")


@pytest.mark.parametrize("line", ['click 5 5 "Send"', 'ask "Who?"', 'guide 5 5 20 "here"'])
async def test_a_request_right_after_a_stop_is_no_answer_to_the_old_question(tmp_path, line):
    """Both in one moment, as "stop" and the next words come from a phone. The question is still there then, and took them."""
    w = World(tmp_path, [line + "\n", 'click 2 2 "b"\ndone "ok"\n'])
    w.s.submit("first thing please")
    await w.until(lambda: w.s._card)
    w.s.stop()
    w.s.submit("second thing please")
    assert (await w.finished(n=2))["asked"] == "second thing please" and w.driver.did == ["click 2 2"]


@pytest.mark.parametrize("seconds,language,says", [
    (5, "en", "after 5 seconds of silence"), (60, "en", "after 1 minute of silence"), (120, "en", "after 2 minutes of silence"),
    (5, "th", "เพราะเงียบไป 5 วินาที"), (60, "th", "เพราะเงียบไป 1 นาที"), (3600, "th", "เพราะเงียบไป 1 ชั่วโมง"), (0, "en", None)])
async def test_the_microphone_closes_after_the_silence_that_they_have_chosen_and_says_so(tmp_path, seconds, language, says):
    w = World(tmp_path, [])
    w.settings.set("language", language)
    w.s.mic(True)
    w.settings.set("mic_off_s", seconds)                # it counts at once, also for a microphone that is open
    w.s._voice_at -= (seconds or 7200) - 0.5
    w.s.tick()
    assert w.s.mic_on
    w.s._voice_at -= 1
    w.s.tick()
    assert w.s.mic_on is (seconds == 0)
    assert says is None or w.ui.last("say")["text"].endswith(says)


async def test_the_microphone_does_not_stay_open_for_nobody(tmp_path):
    w = World(tmp_path, [])
    w.s.mic(True)
    w.s.tick()
    assert w.s.mic_on
    w.s._voice_at -= 61
    w.s.tick()
    assert not w.s.mic_on and w.ears.last("listen")["on"] is False


@pytest.mark.parametrize("device,where", [
    ("iPhone (Safari)", "phone"), ("iPad (app)", "phone"), ("Android (Chrome) 2", "phone"), ("Browser", "phone"), ("", "phone"),
    ("Mac (Safari)", "laptop"), ("Windows (Edge)", "laptop"), ("Linux (Firefox)", "laptop")])
async def test_the_bar_hears_whose_microphone_it_is(tmp_path, device, where):
    w = World(tmp_path, [])
    w.s.mic(True)
    assert w.ui.last("mic") == {"on": True, "available": False, "from": ""}
    w.s.mic(True, source="remote", device=device)
    assert w.ui.last("mic") == {"on": True, "available": False, "from": where}
    w.s.mic(False, source="remote", device=device)
    assert w.ui.last("mic") == {"on": False, "available": False, "from": ""}


async def test_a_sentence_that_was_called_off_is_not_shown_any_longer(tmp_path):
    w = World(tmp_path, [])
    w.s.mic(True)
    w.s.speech("start")
    w.s.speech("partial", "open the")
    w.s.stop()
    assert w.ui.last("transcript") == {"text": "", "final": True}
    w.ui.events.clear()
    w.s.speech("final", "open the calendar")
    w.s.stop()
    assert not w.ui.last("transcript") and not w.s.busy, "what comes after it is over too, and then there is nothing to call off"


@pytest.mark.parametrize("clocks", ["wall", "wall and ours"])
async def test_a_computer_that_sleeps_in_the_middle_of_a_sentence_hears_it_once(tmp_path, monkeypatch, clocks):
    """The ears tell its end after that. When we had given it up as lost by then, the AI heard it a second time, and did it twice. On Windows our own clock
    goes on in the sleep as well."""
    w = World(tmp_path, ["wait 30000\n"] * 3)
    w.s.mic(True)
    w.s.speech("start")
    w.s.speech("pause", "write the letter")
    slept = types.SimpleNamespace(time=lambda: time.time() + 30_000, monotonic=lambda: time.monotonic() + 30_000 * (clocks != "wall"))
    monkeypatch.setattr(S, "time", slept)
    w.s.tick()
    w.s.speech("final", "write the letter and read it to me")
    assert [x.text for x in w.s.task.said] == ["write the letter and read it to me"] and w.s.task.committed.is_set()


async def test_after_a_spoken_stop_the_bar_says_so_and_not_what_else_the_word_may_have_been(tmp_path):
    """The recogniser goes on with it until its end, and for a moment takes it for quite another word. What they say behind it is shown."""
    w = World(tmp_path, ["wait 30000\n"])
    w.s.submit("do something long")
    await asyncio.sleep(0.05)
    w.s.speech("start")
    w.s.speech("partial", "หยุด")
    assert w.s.text == w.s.tr("stopped")
    w.ui.events.clear()
    for kind, text in (("partial", "ยึด"), ("pause", "หยุด"), ("partial", "หยุด เอาอันล่าง"), ("final", "หยุด เอาอันล่างแทน")):
        w.s.speech(kind, text)
    assert [p["text"] for e, p in w.ui.events if e == "transcript"] == ["หยุด เอาอันล่าง", "หยุด เอาอันล่างแทน"]


async def test_colours_of_the_notes_can_be_changed_by_asking(tmp_path):
    w = World(tmp_path, ["style background #123 text white\ndone\n"])
    w.s.submit("make the background dark blue")
    await w.finished()
    assert w.settings["theme"] == {"background": "#112233", "text": "#ffffff", "accent": ""}


async def test_the_next_request_knows_the_conversation(tmp_path):
    w = World(tmp_path, ['done "one"\n', 'done "two"\n'])
    w.s.submit("first")
    await w.finished()
    w.s.submit("second")
    await w.finished(n=2)
    assert len(w.brains[0].asked) == 2 and w.asked[1].startswith("REQUEST (typed): second")
    assert w.s.history == ["first -> done: one", "second -> done: two"]


async def test_while_the_person_types_into_our_bar_the_hands_stay_still(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "DRAFT_HOLD", 0.15)
    w = World(tmp_path, ['click 1 1 "x"\ndone\n'])
    w.s.submit("go")
    w.s._submitted_at = 0
    w.s.drafting(True)
    await asyncio.sleep(0.08)
    assert w.driver.did == []
    await w.finished()
    assert w.driver.did == ["click 1 1"]


async def test_word_of_typing_that_comes_after_the_request_is_old_news(tmp_path):
    w = World(tmp_path, ['click 1 1 "x"\ndone\n'])
    w.s.submit("go")
    w.s.drafting(True)
    await w.finished(1.0)
    assert w.driver.did == ["click 1 1"]


async def test_a_long_text_gets_the_time_it_takes(tmp_path):
    """4,000 characters take 21 s in Writer, and 28 s in a program that shows nothing. After 15 s the driver was taken for dead and
    started again, in the middle of the letter."""
    w = World(tmp_path, ['type "' + "a" * 4000 + '"\ndone\n'])
    call, seconds = w.driver.call, []

    async def timed(method, data=None, *, timeout=10, **p):
        if method == "act":
            seconds.append(timeout)
        return await call(method, data, timeout=timeout, **p)
    w.driver.call = timed
    w.s.submit("write the letter for me")
    await w.finished()
    assert seconds[0] > 40


@pytest.mark.parametrize("speed", ["slow", "normal", "fast"])
def test_the_core_is_more_patient_than_the_driver_can_be_slow(speed):
    pace = PACES[speed]
    assert TYPING[speed] > 1.3 * (pace.pause / pace.batch + PATIENCE / pace.ahead)


def settles(w):
    return [p for m, p in w.driver.calls if m == "settle"]


async def test_the_screen_is_quiet_before_the_next_picture(tmp_path):
    w = World(tmp_path, ['click 1 2 "File"\nlook\n', "done\n"])
    w.s.submit("go")
    await w.finished()
    order = [p["a"]["verb"] if m == "act" else m for m, p in w.driver.calls if m in ("look", "act", "settle")]
    assert order == ["look", "aim", "click", "settle", "look"]
    assert settles(w)[0]["final"] is True and settles(w)[0]["after"] == "click"


@pytest.mark.parametrize("still_coming,order", [(1.5, ["look", "aim", "click", "settle", "look"]), (0, ["look", "aim", "click", "look"])])
async def test_after_an_interruption_the_next_picture_shows_what_the_last_step_has_done(tmp_path, monkeypatch, still_coming, order):
    """Real: they said something 40 ms after a click. The next picture showed nothing of what the click had done, so the AI clicked
    once more, and that was refused because the place had changed by then. Long after the step there is nothing to wait for."""
    monkeypatch.setattr("khubin.core.turn.STILL_COMING", still_coming)
    w = World(tmp_path, ['click 1 2 "File"\n' + 'wait 5000\n' * 3, "done\n"], per_line=0.05)
    w.s.submit("open the file menu")
    await w.until(lambda: w.driver.acts)
    w.s.submit("and what does it say there?")
    await w.finished()
    steps = [p["a"]["verb"] if m == "act" else m for m, p in w.driver.calls if m in ("look", "act", "settle")]
    assert [m for m in steps if m != "wait"][:len(order)] == order
    if still_coming:
        assert settles(w)[0]["final"] is True and settles(w)[0]["after"] == "click"


async def test_no_second_waiting_after_a_full_wait(tmp_path):
    w = World(tmp_path, ['key enter\nwait\nlook\n', "done\n"])
    w.s.submit("go")
    await w.finished()
    assert len(settles(w)) == 1


async def test_only_a_short_wait_between_two_steps(tmp_path):
    w = World(tmp_path, ['key enter\ntype "a"\ndone\n'])
    w.s.submit("go")
    await w.finished()
    assert [(p["after"], p["final"]) for p in settles(w)] == [("enter", False)]


async def test_a_stop_in_the_same_moment_still_ends_the_request(tmp_path):
    w = World(tmp_path, ["done\n"])
    w.s.submit("go")
    w.s.stop()
    assert (await w.finished())["result"] == "stopped"
    await asyncio.sleep(0.05)
    assert len(w.of("task")) == 1 and not w.asked


async def test_the_card_shows_what_is_about_to_be_sent(tmp_path):
    w = World(tmp_path, ['click 1 1 "To"\ntype "anan@example.com"\nclick 2 2 "Message"\ntype "See you\\nat two"\nclick 3 3 "Send"\n', "done\n"])
    w.s.submit("write to Anan")
    await w.until(lambda: w.ui.last("confirm"))
    d = w.ui.last("confirm")["detail"]
    assert "To: anan@example.com" in d and "Message: See you at two" in d
    w.s.stop()


async def test_a_bar_that_was_restarted_gets_the_open_card_again(tmp_path):
    w = World(tmp_path, ['click 3 3 "Send"\n'])
    w.s.submit("send it")
    await w.until(lambda: w.ui.last("confirm"))
    first = w.ui.last("confirm")
    w.ui.events.clear()
    w.s.refresh()
    assert w.ui.last("confirm") == first and w.ui.last("state")["state"] == S.CONFIRM
    w.s.stop()


async def test_failing_again_and_again_ends(tmp_path):
    w = World(tmp_path, lambda text: "click nowhere\n")
    w.s.submit("go")
    r = await w.finished()
    assert r["result"] == "fail" and r["turns"] == MOST_FAILURES


async def test_when_the_ai_gives_up_the_reason_is_shown_and_it_can_try_again(tmp_path):
    w = World(tmp_path, ['fail "The file is not there."\n', 'done "found it"\n'])
    w.s.submit("open the report")
    assert (await w.finished())["result"] == "fail"
    assert w.s.state == S.ERROR and w.s.text == "The file is not there."
    w.s.resume()
    assert (await w.finished(n=2))["text"] == "found it"


async def test_nobody_answers_and_the_bar_says_so(tmp_path):
    w = World(tmp_path, ['click 3 3 "Send"\n'])
    w.settings._v["answer_wait_s"] = 0.03
    w.s.submit("send it")
    assert (await w.finished())["result"] == "stopped"
    assert w.s.state == S.ERROR and "nobody answered" in w.s.text and w.driver.did == []


async def test_the_computer_of_somebody_who_has_left_locks_itself_although_we_still_listen_or_ask(tmp_path):
    """They had chosen that the microphone never closes, or that a question waits for an hour, and their screen never locked itself again."""
    w = World(tmp_path, ['ask "Which one?"\n'])
    w.settings.set("mic_off_s", 0)
    w.settings.set("answer_wait_s", 3600)
    assert not w.s.at_work
    w.s.mic(True)
    w.s._voice_at -= 300
    assert w.s.at_work
    w.s._voice_at -= 100
    w.s.tick()
    assert w.s.mic_on and not w.s.at_work
    w.s.submit("clean up")
    assert w.s.at_work, "it is done for them, also when nobody is there"
    await w.until(lambda: w.s._card)
    w.s._card.opened -= 300                             # as long as a question waits when nobody has changed that
    assert w.s.at_work
    w.s._card.opened -= 100
    assert w.s.busy and not w.s.at_work
    w.s.voice()
    assert w.s.at_work


@pytest.mark.parametrize("how", ["a click", "wait"])
async def test_and_so_does_the_computer_of_somebody_who_has_left_a_paused_request(tmp_path, how):
    """They took the mouse and then went home, and the screen stayed on and open all night."""
    w = World(tmp_path, ['click 1 1 "a"\nlook\n'] * 99, per_line=0.02)
    w.s.submit("clean up")
    await w.until(lambda: w.driver.acts)

    def later(seconds):
        w.s._voice_at, w.s._hand_at = w.s._voice_at - seconds, w.s._hand_at - seconds
    later(9999)
    w.s.takeover("button") if how == "a click" else w.s.submit("wait")
    assert w.s.paused and w.s.at_work
    later(300)
    assert w.s.at_work
    later(100)
    assert w.s.busy and not w.s.at_work
    for back in (lambda: w.s.hand("move"), w.s.voice):
        back()
        assert w.s.at_work, "they are back"
        later(400)
        assert not w.s.at_work
    w.s.resume()
    assert w.s.at_work, "it goes on, and is done also when nobody is there"
    w.s.stop()


async def test_that_the_computer_has_just_been_started_is_no_sign_of_anybody(tmp_path, monkeypatch):
    """Its clock begins at 0, and 0 stood for "never": in the first minutes that counted as a moment ago."""
    started = time.monotonic() - 120
    monkeypatch.setattr(S, "time", types.SimpleNamespace(time=time.time, monotonic=lambda: time.monotonic() - started))
    w = World(tmp_path, [])
    w.s.mic(True)
    assert w.s.at_work
    w.s._voice_at -= 400
    assert not w.s.at_work


async def test_a_microphone_does_not_stay_open_for_a_request_that_is_paused(tmp_path):
    """They took the mouse and left, and whatever was said in the room for the rest of the day was heard and let the AI go on."""
    w = World(tmp_path, ['click 1 1 "a"\nlook\n'] * 99, per_line=0.02)
    w.s.mic(True)
    w.s.submit("clean up")
    await w.until(lambda: w.driver.acts)
    for paused in (False, True):
        w.s._voice_at -= 100
        w.s.tick()
        assert w.s.mic_on is not paused, "as long as it works somebody may want to say stop"
        if not paused:
            w.s.takeover("button")
            w.s.tick()
            assert w.s.mic_on and w.s.sub == TEXTS["paused_sub"][1], "they may want to say how it goes on"
    assert w.s.paused and (w.s.state, w.s.sub) == (S.PAUSED, TEXTS["paused_sub_deaf"][1])
    w.s.stop()


async def test_a_microphone_stays_open_while_their_hand_is_on_the_mouse(tmp_path):
    """The request goes on by itself when the hand rests. Whoever had chosen 5 s and moved the mouse for so long could not say stop any more."""
    w = World(tmp_path, ['click 1 1 "a"\nlook\n'] * 99, per_line=0.02)
    w.settings.set("mic_off_s", 5)
    w.settings.set("hand_wait_s", 0.5)
    w.s.mic(True)
    w.s.submit("clean up")
    await w.until(lambda: w.driver.acts)
    w.s.takeover("move")
    w.s._voice_at -= 6
    w.s.hand("move")
    w.s.tick()
    assert w.s.paused and w.s.mic_on
    await w.until(lambda: not w.s.paused)
    assert w.s.busy and w.s.mic_on
    w.s.stop()


async def test_typing_into_the_bar_in_the_middle_holds_the_next_step(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "DRAFT_HOLD", 0.2)
    w = World(tmp_path, ['click 1 1 "a"\nclick 2 2 "b"\nclick 3 3 "c"\ndone\n'], per_line=0.04)
    w.s.submit("go")
    await w.until(lambda: len(w.driver.acts) == 1)
    w.s._submitted_at = 0
    w.s.drafting(True)
    await asyncio.sleep(0.12)
    assert len(w.driver.acts) == 1
    await w.finished()
    assert len(w.driver.acts) == 3


async def test_words_that_were_broken_off_are_not_called_a_click(tmp_path):
    """The person calls the bar in the middle of a long text. The AI heard "changed before the click, so nothing was clicked",
    and would have written the whole text a second time."""
    w = World(tmp_path, ['type "a long letter to Anan"\ndone\n', "done\n"])
    w.driver.fail["type"] = "stale"
    w.s.submit("write the letter for me")
    await w.finished()
    assert "look how far it got" in w.asked[1] and "clicked" not in w.asked[1]


async def test_a_broken_reader_does_not_hang_the_request(tmp_path):
    w = World(tmp_path, ["done\n"])

    async def ask(*a):
        raise RuntimeError("boom")
        yield
    await w.s.mind.start()
    w.s.mind.ask = ask
    w.s.submit("go")
    assert (await w.finished())["result"] == "fail"


async def test_a_bare_wait_is_as_patient_as_the_step_before_it_needs(tmp_path):
    w = World(tmp_path, ['open "Calculator"\nwait\ntype "7*8"\nkey enter\nwait\nwait\ndone "56"\n'])
    w.s.submit("work out seven times eight in the calculator")
    await w.finished()
    settled = [(p["after"], p["final"]) for m, p in w.driver.calls if m == "settle"]
    assert settled == [("open", True), ("type", False), ("enter", True), ("wait", True)]


async def test_a_short_wait_ends_when_something_has_come_and_a_long_one_is_taken_literally(tmp_path, monkeypatch):
    monkeypatch.setattr("khubin.core.turn.LONG_WAIT", 100)
    w = World(tmp_path, ['open "Calculator"\nwait 90\nlook\n', 'key f5\nwait 90\nkey a\nwait 150\nlook\n', "done\n"])
    w.driver.settled = [{"settled": True, "changed": True}, {"settled": True, "changed": False}]
    w.s.submit("work something out")
    r = await w.finished()
    settled = [(p["after"], p["final"], p.get("limit_ms", 0)) for m, p in w.driver.calls if m == "settle"]
    assert settled == [("open", True, 90),                                              # it came: no second wait before the picture
                       ("enter", True, 90), ("enter", False, 0), ("key", True, 0)]      # nothing came: the usual waits follow
    assert r["seconds"] >= 0.15


async def test_text_that_ends_with_enter_is_followed_by_the_patience_of_enter(tmp_path):
    w = World(tmp_path, ['type "a\\n"\ntype "~/Downloads\\n"\nlook\n', "done\n"])
    w.s.submit("go to downloads")
    await w.finished()
    assert [(p["after"], p["final"]) for m, p in w.driver.calls if m == "settle"] == [("type", False), ("enter", True)]


async def test_nothing_is_typed_into_a_locked_screen(tmp_path):
    w = World(tmp_path, ['type "hello"\ndone\n', 'done "ok"\n'])
    w.driver.fail["type"] = "locked"
    w.s.submit("write hello")
    assert (await w.finished())["result"] == "fail"
    assert w.s.state == S.ERROR and "locked" in w.s.text and w.driver.did == []
    w.s.resume()
    assert (await w.finished(n=2))["text"] == "ok"


@pytest.mark.parametrize("step,error,says,asks_for", [
    ("look", WireError("not_allowed", details={"what": "screen"}), "not_allowed_screen", "screen"),
    ("click", WireError("not_allowed", details={"what": "control"}), "not_allowed_control", "control"),
    ("click", WireError("out_of_reach"), "out_of_reach", None),
    ("click", WireError("blind"), "blind", None),
    ("look", WireError("locked", details={"by": "uac"}), "locked_uac", None),
    ("click", WireError("locked", details={"by": "lock"}), "locked", None)])
async def test_what_only_the_person_can_put_right_ends_in_a_card_that_says_how(tmp_path, step, error, says, asks_for):
    w = World(tmp_path, ['click 5 5 "Next"\ndone "ok"\n'] * 3)
    w.driver.fail[step] = error
    w.s.submit("go on to the next page")
    assert (await w.finished())["result"] == "fail"
    assert w.s.state == S.ERROR and w.s.text == TEXTS[says][1] and w.s.sub == TEXTS.get(says + "_sub", ("", ""))[1] and w.driver.did == []
    await w.until(lambda: [p for m, p in w.driver.calls if m == "allow"] == ([{"what": asks_for}] if asks_for else []))
    w.s.resume()                                        # they have allowed it, or done that step themselves
    assert (await w.finished(n=2))["text"] == "ok" and w.driver.did == ["click 5 5"]
    heard = WHY[error.code] in w.asked[-1]
    assert heard is (step == "click" and says != "locked"), "whoever wrote the step has to know what became of it"


async def test_drawings_and_bar_follow_the_work_to_another_monitor(tmp_path):
    left, right = ({"id": n, "x": x, "y": 0, "w": 1920, "h": 1080, "scale": scale} for n, x, scale in ((1, 0, 1.0), (2, 1920, 2.0)))
    w = World(tmp_path, ["look\n", "look\n", "done\n"] * 2)
    w.driver.where = left
    w.s.submit("look around")
    await w.finished()
    assert [p for e, p in w.ui.events if e == "screen"] == [left], "told once, not with every picture"
    w.driver.where = right
    w.s.submit("and now in the other window")
    await w.finished(n=2)
    assert [p for e, p in w.ui.events if e == "screen"] == [left, right] and w.s.scale == 2.0
    w.s.refresh()                                       # the bar was started again
    assert w.ui.last("screen") == right


SCRIPT = {"app": "gnome-terminal-server", "window": "malee@plc-server: ~", "role": "terminal", "xid": 7, "typed": 0, "runs": "setup.sh"}


async def test_the_card_about_an_answer_in_a_terminal(tmp_path):
    """Real: a script asked for a name and a port, and four cards in a row said "This command is going to run", for instance "502"."""
    w = World(tmp_path, ['type "PLC-07\\n"\nkey enter "Accept the default"\ntype "y\\n"\ndone\n'])
    w.driver.focus, w.driver.active = SCRIPT, {"title": SCRIPT["window"], "app": SCRIPT["app"], "rect": [0, 0, 1920, 1080]}
    w.s.submit("run the setup, the name is PLC-07, and the rest as it proposes")
    await w.until(lambda: w.ui.last("confirm"))
    card = w.ui.last("confirm")
    assert (card["kind"], card["title"], card["detail"], card["offer_all"]) == ("answer", w.s.tr("ask_answer"), "PLC-07", False)
    assert card["note"] == "Program: setup.sh\n" + w.s.tr("in_terminal", "malee@plc-server: ~")
    w.s.answer(card["id"], True)
    await w.until(lambda: w.ui.last("confirm")["id"] != card["id"])
    card = w.ui.last("confirm")
    assert card["detail"] == "(only Enter)" and "Accept the default" in card["note"] and card["offer_all"]
    w.s.answer(card["id"], True, all_=True)
    await w.finished()
    assert w.driver.did == ["type PLC-07\n", "key enter", "type y\n"] and w.ui.last("confirm")["id"] == card["id"]


async def test_an_editor_in_a_terminal_needs_no_card(tmp_path):
    w = World(tmp_path, ['type "\\nbaud_rate = 19200\\n"\nkey ctrl+o\nkey enter\nkey ctrl+x\ndone\n'])
    w.driver.focus = {**SCRIPT, "runs": "nano"}
    w.s.submit("add the line baud_rate = 19200 and save it")
    await w.finished()
    assert not w.ui.last("confirm") and len(w.driver.did) == 4


@pytest.mark.parametrize("near,kind", [("Page Style: Default Page Style  Orientation  Portrait  Landscape  Margins", None),
                                       ("Do you want to delete all 12 records?", "delete"), ("", "step")])
async def test_the_whole_screen_is_read_before_the_person_is_asked_for_nothing(tmp_path, near, kind):
    """Real: the OK of LibreOffice's page style took a card, "This step needs your OK". The window is large, and in the part of it that
    is read around a button there was nothing."""
    parts = []

    class Eyes:
        async def read(self, picture, point, scale, budget_ms=90, question=False):
            whole = parts[-1][2:] == [1920, 1080] and budget_ms > 1000
            return Reading("OK", near if whole else "", complete=bool(near) and whole)
    w = World(tmp_path, ['click 5 5 "OK"\ndone\n', "done\n"], eyes=Eyes())
    call = w.driver.call

    async def noting(method, data=None, **p):
        if method == "zoom":
            parts.append(p["rect"])
        return await call(method, data, **p)
    w.driver.call = noting
    w.s.submit("turn the page to landscape")
    await w.until(lambda: w.ui.last("confirm") or w.of("task"))
    card = w.ui.last("confirm")
    assert (card and card["kind"]) == kind and [p[2:] for p in parts[:2]] == [[1000, 400], [1920, 1080]]
    assert w.driver.did == ([] if kind else ["click 5 5"])
    w.s.stop()
