"""The page's server together with the real core (its helpers and the AI are stand-ins): what a phone asks for happens."""
import asyncio

import pytest

from khubin.remote import address, server
from tests.remote_pages.kit import Phone, free_port, until
from tests.test_app import chosen, running, seen, service      # noqa: F401  the running core, a fixture


@pytest.fixture
async def phone(running, monkeypatch):       # noqa: F811
    port = free_port()

    async def here(p):
        return {"origin": f"http://localhost:{port}", "owner": None, "published": False, "command": "sudo tailscale serve ...", "problem": ""}

    monkeypatch.setattr(address, "find_address", here)
    monkeypatch.setattr(server, "PORT", port)
    monkeypatch.setattr(server.Remote.__init__, "__kwdefaults__", server.Remote.__init__.__kwdefaults__ | {"port": port})
    await running.remote_switch(True)
    told = seen_until(running, "remote", lambda p: p.get("code"))
    p = Phone(running.remote)
    assert await p.pair((await told)["code"]) is None
    await p.start()
    yield p
    await p.leave()


async def seen_until(app, event, fits):
    for _ in range(300):
        for p in reversed(seen(app, "ui", event)):
            if fits(p):
                return p
        await asyncio.sleep(0.01)
    raise AssertionError(f"the bar was not told: {event}")


async def test_pairing_reaches_the_bar_and_the_settings(running, phone):       # noqa: F811
    p = await seen_until(running, "remote", lambda p: p["connected"])
    assert p["on"] and p["connected"] == ["iPhone (Safari)"] and p["devices"][0]["name"] == "iPhone (Safari)" and "key" not in p["devices"][0]
    assert running.settings["remote"]["devices"][0]["key"] == phone.key
    await phone.leave()
    await seen_until(running, "remote", lambda p: p["on"] and not p["connected"])


async def test_a_request_from_the_phone_is_done_and_told(running, phone):       # noqa: F811
    await until(lambda: any(p.get("on") for p in seen(running, "driver", "stream")))
    await phone.send("submit", text="do it for me", by="b1")
    items = []
    while not items or items[-1]["kind"] != "end":
        items += (await phone.next("story", 8))["items"]
    kinds = [i["kind"] for i in items]
    assert kinds[0] == "you" and items[0]["by"] == "b1" and "step" in kinds
    assert items[-1]["result"] == "done" and items[-1]["text"] == "ok"


async def test_confirmation_from_the_core_is_approved_on_the_phone(running, phone):       # noqa: F811
    for b in (running.answers,):
        b[:] = ['click 5 5 "Send"\ndone "sent"\n'] * 20
    await phone.send("submit", text="send it for me now please")
    card = await phone.next("card", 8)
    assert card["card"] == "confirm" and card["kind"] == "send" and "Send" in card["detail"]
    await phone.decide(card)
    end = None
    while not end:
        end = next((i for i in (await phone.next("story", 8))["items"] if i["kind"] == "end"), None)
    assert end["result"] == "done" and end["text"] == "sent"


async def test_the_phone_gives_no_more_time_than_the_core(running, phone):       # noqa: F811
    """It counted down from 60 seconds, and the question was gone after 30."""
    running.settings.set("answer_wait_s", 30)
    running.answers[:] = ['click 5 5 "Send"\ndone "sent"\n'] * 20
    await phone.send("submit", text="send it for me now please")
    card = await phone.next("card", 8)
    assert 28 < card["seconds"] <= 30
    await phone.decide(card)
    await until(lambda: running.session.task.outcome == ("done", "sent"), 2)


async def test_the_phone_does_not_give_up_somebody_who_is_answering(running, phone):       # noqa: F811
    """The core waits for them, and the phone said that nobody had answered."""
    running.settings._v["answer_wait_s"] = 3
    running.answers[:] = ['click 5 5 "Send"\ndone "sent"\n'] * 20
    await phone.send("submit", text="send it for me now please")
    card = await phone.next("card", 8)
    assert card["seconds"] <= 3
    running._on_ears("speech_start", {}, None)
    await asyncio.sleep(3.2)
    assert running.session.card_info
    await phone.decide(card)
    await until(lambda: running.session.task.outcome == ("done", "sent"), 2)


async def test_no_from_the_phone_and_stop(running, phone):       # noqa: F811
    running.answers[:] = ['click 5 5 "Delete"\ndone "gone"\n'] * 20
    await phone.send("submit", text="delete all of it for me")
    card = await phone.next("card", 8)
    await phone.decide(card, "false")
    assert (await phone.next("close"))["id"] == card["id"]
    await phone.send("stop")
    await until(lambda: running.session.task and running.session.task.outcome is not None)
    assert not running.session.busy


@pytest.mark.parametrize("how", ["speaking", "writing"])
async def test_countdown_of_the_core_waits_once_somebody_says_something(running, phone, how):       # noqa: F811
    running.settings.set("confirm", "countdown")
    running.settings.set("countdown_s", 3)
    running.answers[:] = ['click 5 5 "Send"\ndone "sent"\n'] * 20
    await phone.send("submit", text="send it for me now please")
    card = await phone.next("card", 8)
    assert card["goes_ahead"] and card["seconds"] <= 3
    await asyncio.sleep(0.8)                                        # the core takes no draft for one right after a request
    if how == "writing":
        await phone.send("draft")
    else:
        running._on_ears("speech_start", {}, None)
    again = await phone.next("card")
    assert (again["id"], again["goes_ahead"], again["seconds"]) == (card["id"], False, 60)
    await asyncio.sleep(2.6)
    assert running.session.card_info and running.session.busy, "the three seconds are over and it has not been sent"
    await phone.decide(again)
    await until(lambda: running.session.task.outcome == ("done", "sent"), 1)


async def test_question_is_answered_and_guide_goes_on(running, phone):       # noqa: F811
    running.answers[:] = ['ask "Which one?"\n', 'guide 100 100 30 "Click here"\n', 'done "fine"\n'] + ['done "fine"\n'] * 20
    await phone.send("submit", text="help me with these two things")
    card = await phone.next("card", 8)
    assert (card["card"], card["title"]) == ("ask", "Which one?")
    await phone.send("reply", id=card["id"], text="the first")
    card = await phone.next("card", 8)
    assert (card["card"], card["title"]) == ("guide", "Click here")
    await phone.send("resume")
    await until(lambda: running.session.task.outcome == ("done", "fine"), 8)


async def test_sound_goes_to_the_ears_and_words_come_back(running, phone):       # noqa: F811
    await phone.send("listen", on=True)
    await until(lambda: any(p.get("on") and p.get("source") == "remote" for p in seen(running, "ears", "listen")))
    for _ in range(3):
        await phone.speak(b"\1\0" * 320)
    await until(lambda: len(seen(running, "ears", "pcm")) == 3)
    running._on_ears("partial", {"text": "open"}, None)
    assert (await phone.next("words"))["text"] == "open"
    running._on_ears("final", {"text": "do this thing for me"}, None)
    items = []
    while not items:
        items = (await phone.next("story"))["items"]
    assert items[0]["kind"] == "you" and items[0]["text"] == "do this thing for me" and items[0]["spoken"]


async def test_the_button_on_the_bar_ends_the_listening_to_a_phone(running, phone):       # noqa: F811
    await phone.send("listen", on=True)
    await seen_until(running, "mic", lambda p: p == {"on": True, "available": False, "from": "phone"})
    running._on_ui("mic", {"on": False}, None)
    assert await phone.next("mic") == {"t": "mic", "on": False, "why": ""}
    await seen_until(running, "mic", lambda p: p == {"on": False, "available": False, "from": ""})
    await phone.speak(b"\1\0" * 320)
    await phone.next("got")
    assert not seen(running, "ears", "pcm")


async def test_stop_on_the_phone_is_over_a_sentence_whose_first_words_are_still_on_their_way(running, phone):       # noqa: F811
    """The ears had told of them just before they heard that nobody listens any more: "delete everything" began after Stop."""
    await phone.send("listen", on=True)
    await until(lambda: running.session.mic_on)
    running._on_ears("speech_start", {}, None)
    await phone.send("stop")
    await phone.next("stopped")
    running._on_ears("pause", {"text": "delete everything", "n": 1}, None)
    running._on_ears("final", {"text": "delete everything", "n": 1, "cut": True}, None)
    assert not running.session.busy and not running.session.mic_on


@pytest.mark.parametrize("then", ["they let go of the button", "the phone goes away", "another device takes over", "stop"])
async def test_a_sentence_that_a_service_still_listens_to_counts_once_whatever_becomes_of_the_phone(service, running, phone, then):       # noqa: F811
    await chosen(running, do_this_thing="do this thing for me")
    running.hearing.slow = 0.6
    await phone.send("listen", on=True)
    await until(lambda: running.session.mic_on)
    for event, sound in (("speech_start", None), ("pause", b"sound"), ("final", None)):
        running._on_ears(event, {"text": "do this thing", "n": 1} if event != "speech_start" else {}, sound)
    while (words := await phone.next("words")) != {"t": "words", "text": "do this thing", "wait": True}:
        assert words["text"] == "do this thing"
    page = phone
    if then == "they let go of the button":
        await phone.send("listen", on=False)
    elif then == "stop":
        await phone.send("stop")
    else:
        await phone.leave()
        if then == "another device takes over":
            page = Phone(running.remote)
            assert await page.pair(running.remote.new_code()["code"], name="Mac (Safari)") is None
            await page.start()
    await until(lambda: running.session.log, 5)
    await asyncio.sleep(0.8)
    assert [(x["asked"], x["result"]) for x in running.session.log] == [("do this thing", "stopped") if then == "stop" else ("do this thing for me", "done")]
    if then != "the phone goes away":                       # and nothing on its page goes on waiting
        assert not [m for m in page.got if m["t"] == "words"][-1:][0]["wait"] if page is phone else True
        assert ["do this thing", "do this thing for me"][then != "stop"] in [i["text"] for m in page.got if m["t"] == "story" for i in m["items"] if i["kind"] == "you"]
    await page.leave()


async def test_whoever_speaks_at_the_computer_takes_the_microphone_from_the_phone(running, phone):       # noqa: F811
    """The phone went on saying that it was listened to, and when it was put away the computer went deaf."""
    await phone.send("listen", on=True)
    await seen_until(running, "mic", lambda p: p["from"] == "phone")
    running.mics = [{"id": "m1", "name": "Stub"}]
    running._ears_state(True, "")
    running.listen_here(True)
    assert await phone.next("mic") == {"t": "mic", "on": False, "why": ""}
    await phone.leave()
    await until(lambda: not running.remote.connected)
    await seen_until(running, "remote", lambda p: not p["connected"])
    assert seen(running, "ui", "mic")[-1] == {"on": True, "available": True, "from": ""} and running.session.mic_on


async def test_a_second_device_takes_over_from_the_first(running, phone):       # noqa: F811
    await phone.send("listen", on=True)
    await seen_until(running, "mic", lambda p: p["from"] == "phone")
    mac = Phone(running.remote)
    assert await mac.pair(running.remote.new_code()["code"], name="Mac (Safari)") is None
    await seen_until(running, "mic", lambda p: not p["on"])
    await mac.start()
    await mac.send("listen", on=True)
    await seen_until(running, "mic", lambda p: p["on"] and p["from"] == "laptop")
    await mac.leave()                                               # it goes away in the middle of it
    await until(lambda: seen(running, "ui", "mic")[-1] == {"on": False, "available": False, "from": ""}, 5)


async def test_language_and_restart_of_the_page(running, phone):       # noqa: F811
    running.change("language", "en" if running.settings["language"] == "th" else "th")
    assert (await phone.next("language"))["code"] == running.settings["language"]
    await running.remote_switch(False)
    assert await phone.end() == 4410
    await running.remote_switch(True)
    phone.remote = running.remote
    assert await phone.sign_in() is None, "the device is remembered"
