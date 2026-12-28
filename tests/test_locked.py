"""Behind a locked screen the microphone of this computer is closed, and what is open again after it is what would be open if nobody had locked it."""
import asyncio
import random
import time
import types

import pytest

from khubin.core import app as A
from khubin.core import session as S
from tests.test_app import chosen, running, seen, service, until  # noqa: F401  (running and service are fixtures)


@pytest.fixture
async def listens(running, monkeypatch):  # noqa: F811
    """The bar is open, and so is the microphone. The driver is asked when a test wants that, see `looks`."""
    monkeypatch.setattr(A, "LOCK", 1000)
    (running.tmp / "log.headset").touch()
    running.show()
    await until(lambda: told(running))
    await looks(running)
    return running


async def looks(app, by=None):
    """The driver is asked about the screen. by: how that is from now on: "", "lock", "uac", or a driver that says nothing ("hang") or does not know the
    question ("old")."""
    if by is not None:
        (app.tmp / "log.locked").write_text(by)
    await app._ask_about_lock()


def told(app):
    return [(p["on"], p["dropped"]) for p in seen(app, "ears", "listen")]


async def follows(app, monkeypatch, driver, lock, unlock):
    """The core and a real driver on a real desktop: the microphone goes with the lock screen. driver: the command that starts it. unlock: None where nobody can
    do that. Returns the milliseconds for a question while the screen is open, and while it is locked. Also for tests/real."""
    stub = A.App.helper_command
    monkeypatch.setattr(A.App, "helper_command", lambda app, name: driver if name == "driver" else stub(app, name))
    await app.restart("driver")
    (app.tmp / "log.headset").touch()
    app.show()
    await until(lambda: app.session.mic_on)

    async def asked(answer):
        began = time.perf_counter()
        for _ in range(20):
            assert await app.driver.call("locked") == {"by": answer}
        return round((time.perf_counter() - began) * 50, 1)
    took = [await asked("")]
    lock()
    await until(lambda: not app.session.mic_on, 10)
    assert app.session.mic_waits
    took.append(await asked("lock"))
    await asyncio.sleep(A.LOCK + 1.5)
    assert not app.session.mic_on and told(app)[-1] == (False, True)
    if unlock:
        unlock()
        await until(lambda: app.session.mic_on, 10)
        await asyncio.sleep(A.LOCK + 1.5)
        assert app.session.mic_on and told(app) == [(True, False), (False, True), (True, False)] and not seen(app, "ui", "say")
    return took


async def test_it_closes_with_the_screen_and_opens_with_it(listens, monkeypatch):
    monkeypatch.setattr(A, "LOCK", 0)
    (listens.tmp / "log.locked").write_text("lock")
    await until(lambda: seen(listens, "ui", "mic")[-1] == {"on": False, "available": True, "from": ""} and len(told(listens)) == 2)
    assert listens.session.state == "idle" and told(listens) == [(True, False), (False, True)], "half a sentence is no request"
    await asyncio.sleep(1.2)
    assert not listens.session.mic_on
    (listens.tmp / "log.locked").write_text("")
    await until(lambda: seen(listens, "ui", "mic")[-1]["on"] and seen(listens, "ui", "state")[-1]["state"] == "listening" and len(told(listens)) == 3)
    assert listens.session.mic_on and told(listens)[2:] == [(True, False)] and not seen(listens, "ui", "say"), "nobody has to hear of it"
    monkeypatch.setattr(A, "LOCK", 1000)
    listens.listen_here(False)
    n = len(seen(listens, "driver", "locked"))
    monkeypatch.setattr(A, "LOCK", 0)
    await asyncio.sleep(1.2)
    assert len(seen(listens, "driver", "locked")) == n, "nobody asks while no microphone is open"


@pytest.mark.parametrize("by", ["uac", "hang", "old", "gone"])
async def test_without_a_clear_answer_nothing_changes(listens, monkeypatch, by):
    """Windows asks for a permission for a moment; or the driver is slow, older than the core, or gone."""
    if by == "gone":
        monkeypatch.setattr(A, "RESTARTS", 0)
        listens.children["driver"].cast("die")
        await until(lambda: "driver" in listens.given_up)
    await looks(listens, by)
    assert listens.session.mic_on and told(listens) == [(True, False)]
    if by == "gone":
        assert not listens.children["driver"].alive, "our question is no reason to start it again"
        return
    await looks(listens, "lock")
    await looks(listens, by)
    assert not listens.session.mic_on
    await looks(listens, "")
    assert listens.session.mic_on


async def test_it_opens_when_a_new_driver_says_so(listens):
    await looks(listens, "lock")
    listens.children["driver"].cast("die")
    await until(lambda: listens.deaths.get("driver"))
    await looks(listens)
    assert not listens.session.mic_on
    await until(lambda: listens.children["driver"].alive and "driver" not in listens.starting)
    await looks(listens)
    assert not listens.session.mic_on
    await looks(listens, "")
    assert listens.session.mic_on


async def test_new_ears_do_not_open_it_behind_the_lock(listens):
    """The bar is open, and with that they were told to listen as soon as they came."""
    await looks(listens, "lock")
    listens.children["ears"].cast("die")
    await until(lambda: len(seen(listens, "ears", "hello")) == 3)       # the second was the question which microphones there are
    listens._on_ears("ready", {}, None)
    await asyncio.sleep(0.2)
    assert not listens.session.mic_on and told(listens) == [(True, False), (False, True)]
    await looks(listens, "")
    assert listens.session.mic_on


async def test_who_opens_the_bar_from_a_terminal_opens_no_microphone_behind_the_lock(running, monkeypatch):  # noqa: F811
    monkeypatch.setattr(A, "LOCK", 1000)
    (running.tmp / "log.headset").touch()
    (running.tmp / "log.locked").write_text("lock")
    running.show()
    await until(lambda: running.session.mic_waits, 1)
    await looks(running, "")
    assert running.session.mic_on


@pytest.mark.parametrize("how", ["the bar is closed", "switched off", "written on a phone", "silence", "a phone listens instead", "the ears are broken"])
async def test_what_would_be_closed_without_the_lock_stays_closed(listens, how):
    listens.session._voice_at -= 40
    await looks(listens, "lock")
    if how == "the bar is closed":
        listens.hide()
    elif how == "switched off":
        listens._on_ui("mic", {"on": False}, None)
    elif how == "written on a phone":
        A.RemoteHub(listens).submit("ปิดไมค์")
        assert not listens.session.busy
    elif how == "silence":
        listens.session._voice_at -= 30                 # which makes more than a minute since the last voice
        listens.session.tick()
    elif how == "a phone listens instead":
        phone = A.RemoteHub(listens)
        phone.listen(True, device="iPhone (Safari)")
        await looks(listens)
        assert listens.session.mic_on, "who speaks into it sees its page"
        phone.listen(False)
    else:
        listens._on_ears("trouble", {"code": "engine", "msg": "out of memory"}, None)
    await looks(listens, "")

    def opened():
        return [on for on, _ in told(listens)].count(True)
    before = 2 if how == "a phone listens instead" else 1
    await until(lambda: opened() == before)
    await asyncio.sleep(0.1)
    assert not listens.session.mic_on and opened() == before
    assert how == "the ears are broken" or not seen(listens, "ui", "say"), "it was off already, and nobody hears of the silence"


async def test_one_that_never_closes_by_itself_is_open_again_after_a_night(listens):
    listens.change("mic_off_s", 0)
    await looks(listens, "lock")
    listens.session._voice_at -= 30_000
    listens.session.tick()
    await looks(listens, "")
    assert listens.session.mic_on


@pytest.mark.parametrize("off, noticed", [(60, True), (60, False), (0, True)])
async def test_a_laptop_that_was_closed_over_night_does_not_listen_in_the_morning(listens, monkeypatch, off, noticed):
    """Its own clock stands still while it sleeps: by that they had spoken a moment ago. noticed: the lock, before it slept."""
    listens.change("mic_off_s", off)
    if noticed:
        await looks(listens, "lock")
    monkeypatch.setattr(S, "time", types.SimpleNamespace(monotonic=time.monotonic, time=lambda: time.time() + 30_000))
    listens.session.tick()
    await looks(listens, "lock")
    assert not listens.session.mic_on
    await looks(listens, "")
    assert listens.session.mic_on is (off == 0)


async def test_a_request_goes_on_behind_the_lock_and_the_microphone_comes_back(listens):
    listens.answers[:] = ['ask "Which one?"\n', 'done "ok"\n']
    listens.session.submit("help me with this please")
    await until(lambda: listens.session.card_info)
    await looks(listens, "lock")
    listens.session._voice_at -= 60                     # while a question waits no silence is too long
    listens.session.tick()
    listens.session.reply(listens.session.card_info["id"], "the blue one")      # on the phone
    await until(lambda: listens.session.log)
    assert listens.session.log[-1]["result"] == "done" and not listens.session.mic_on
    await looks(listens, "")
    assert listens.session.mic_on


async def test_the_window_of_the_start_listens_again(running, monkeypatch):  # noqa: F811
    """There is no bar yet, and they are about to try whether we hear them."""
    monkeypatch.setattr(A, "LOCK", 1000)
    w = running.welcome
    w.first.done, w.first.past = False, ["try", "ai", "see", "show", "control", "do"]
    (running.tmp / "log.headset").touch()
    await running._count_mics()
    w.open()
    w.carry_out("ask", "mic")
    assert running.session.mic_on and not running.visible
    await looks(running, "lock")
    assert not running.session.mic_on
    await looks(running, "")
    running._on_ears("final", {"text": "hello can you hear me"}, None)
    assert running.session.mic_on and "voice" in w.first.past


async def test_nothing_of_what_was_being_said_goes_to_a_service_any_more(service, listens):  # noqa: F811
    await chosen(listens)
    listens.hearing.slow = 1000
    listens._on_ears("speech_start", {}, None)
    listens._on_ears("final", {"text": "open the male", "n": 1}, b"sound")
    await looks(listens, "lock")
    assert not listens.second.waiting and listens.session.task.said[0].text == "open the male", "what they had finished counts, with our words"
    listens._on_ears("final", {"text": "and close the", "n": 2, "cut": True}, b"more sound")
    await asyncio.sleep(0.1)
    assert [sound for sound, _ in listens.hearing.asked] == [b"sound"] and not listens.second.waiting


class Clock:
    """For the session: a time that stands still by itself, and the one on the wall, which goes on while the computer sleeps."""

    def __init__(self):
        self.now, self.wall = 1000.0, 1e9

    def monotonic(self):
        return self.now

    def time(self):
        return self.wall


@pytest.mark.parametrize("seed", range(40))
async def test_after_the_lock_all_is_as_if_nobody_had_locked_it(home, monkeypatch, seed):
    """Two of them live through the same. One of them has a screen that is locked now and then."""
    monkeypatch.setattr(S, "time", clock := Clock())
    monkeypatch.setattr(A.App, "_warm", lambda app: asyncio.sleep(0))
    r, by = random.Random(seed), ""
    free, locked = both = A.App(), A.App()
    for app in both:
        app.settings.path, app.ears_ready, app.mics = home / f"{id(app)}.json", True, [{"id": "a"}]
        app._count_mics = app._open_bar = lambda *_: asyncio.sleep(0)
        app._ask_driver = lambda what, seconds, app=app: asyncio.sleep(0, {} if by == "hang" else {"by": by if app is locked else ""})

    def everybody(do):
        for app in both:
            do(app)
    for step in range(300):
        what = r.choice(["lock"] * 4 + ["voice"] * 2 + ["button"] * 4 + ["shortcut", "phone", "gone", "quiet", "sleeps", "ears"] + ["time"] * 8)
        if what == "lock":
            by = r.choice(["", "", "lock", "lock", "uac", "hang"])
        elif what == "voice" and free.session.mic_on and by != "lock" and locked.session.mic_on:
            everybody(lambda app: app._on_ears("speech_start", {}, None))
        elif what == "shortcut":
            everybody(lambda app: app.toggle())
        elif what in ("button", "phone"):
            on = r.random() < 0.8
            everybody(lambda app: app._on_ui("mic", {"on": on}, None) if what == "button" else A.RemoteHub(app).listen(on))
        elif what == "gone":
            everybody(lambda app: app._on_ears("trouble", {"code": "mic_lost"}, None))
        elif what == "ears" and not locked.session.mic_waits:           # that restarts the silence, but only for one that is open
            everybody(lambda app: app.session.mic(True, source=app.mic_source) if app.session.mic_on else app._listen_if_wanted() if app.visible else None)
        elif what == "quiet":
            seconds = r.choice([0, 20, 60, 60, 600])
            everybody(lambda app: app.change("mic_off_s", seconds))
        elif what == "sleeps":
            clock.wall += r.choice([10, 30_000])
        else:
            for _ in range(r.choice([1, 3, 10, 30])):
                clock.now, clock.wall = clock.now + 1, clock.wall + 1
                everybody(lambda app: app.session.tick())
        for _ in range(5):                              # what listen_here asks at once
            await asyncio.sleep(0)
        opened = locked.session.mic_on
        await looks(locked)
        about = f"step {step}, {what}, the screen: {by!r}"
        if by == "lock":
            assert not locked._listens_here, about
        elif by == "":
            assert (locked.session.mic_on, locked.mic_source, locked.session.muted) == (free.session.mic_on, free.mic_source, free.session.muted), about
            if not opened:                              # they have come back, and get the whole time again
                locked.session._voice_at = free.session._voice_at
    for app in both:
        await asyncio.gather(*app._chores)
