import asyncio
import gc
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import replace

import pytest

from khubin import host
from khubin.core import app as A
from khubin.core import models
from khubin.core.brain import BrainError, ScriptedBrain
from khubin.core.mind import Mind
from khubin.core.settings import Settings
from tests import stub_hearing
from tests.dial import dial


class NoEyes:
    async def start(self):
        return False

    async def close(self):
        pass


@pytest.fixture
async def running(home, monkeypatch):
    monkeypatch.setenv("STUB_LOG", str(home / "log"))
    monkeypatch.setenv("PYTHONPATH", os.getcwd())
    monkeypatch.setattr(host, "desktop_is_gone", lambda: False)         # there is no screen here
    monkeypatch.setattr(models, "there", lambda files, folder: True)    # nothing is fetched, and what it says does not depend on this computer
    monkeypatch.setattr(A, "Eyes", NoEyes)
    monkeypatch.setattr(A.brain, "load", lambda: ScriptedBrain)
    monkeypatch.setattr(A.App, "helper_command", lambda self, name: [sys.executable, "tests/stub_helper.py", name])
    app = A.App()
    app.answers = ['click 5 5 "x"\ndone "ok"\n'] * 20
    app.mind = app.session.mind = Mind(lambda: ScriptedBrain(app.answers))
    task = asyncio.create_task(app.run())
    app.tmp = home
    await asyncio.wait_for(app.ready.wait(), 10)
    await until(lambda: seen(app, "ui", "state"))
    yield app
    app.quitting.set()
    await asyncio.wait_for(task, 10)


def log(app, helper):
    """What it was told. It is still writing: of a line that goes over the end of a page of the file, the first half can be read a moment before the rest. So all
    is read in one go: line by line, that rest would be the next line."""
    try:
        return [json.loads(x) for x in (app.tmp / f"log.{helper}").read_text().split("\n")[:-1]]
    except FileNotFoundError:
        return []


def seen(app, helper, event):
    return [p for e, p in log(app, helper) if e == event]


async def ask(method, **p):
    r, w = await dial()
    w.write(json.dumps({"id": 1, "m": method, "p": p}).encode() + b"\n")
    out = json.loads(await asyncio.wait_for(r.readline(), 5))
    w.close()
    return out


async def until(what, seconds=5):
    for _ in range(int(seconds * 100)):
        if what():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("waited too long")


async def test_everything_starts_and_knows_each_other(running):
    st = (await ask("status"))["r"]
    assert st["ready"] and st["parts"] == {"driver": True, "ui": True, "ears": True} and st["state"] == "idle"
    assert running.session.scale == 2
    own = seen(running, "driver", "own")[-1]
    assert own["bar"] == [11] and own["overlay"] == 12 and 11 in own["windows"]
    assert seen(running, "driver", "hotkey")[-1] == {"open": host.DEFAULTS["hotkey"]}
    assert seen(running, "ui", "mic")[-1] == {"on": False, "available": False, "from": ""}
    running.change("hearing", {"way": "other", "of": {}})
    st = (await ask("status"))["r"]["hearing"]
    assert (st["way"], st["trouble"]) == ("other", "address") and "ที่อยู่" in st["says"], "nobody could have chosen that in the settings"


async def test_a_request_through_the_command_is_done_and_can_be_watched(running):
    r, w = await dial()
    w.write(b'{"id":1,"m":"watch"}\n{"id":2,"m":"submit","p":{"text":"do it for me"}}\n')
    got = []
    while not got or got[-1].get("e") != "task":
        got.append(json.loads(await asyncio.wait_for(r.readline(), 5)))
    w.close()
    kinds = [m["e"] for m in got if "e" in m]
    assert "action" in kinds and "turn" in kinds and got[-1]["p"]["result"] == "done"


async def test_an_update_can_be_asked_for_in_the_settings_and_in_a_terminal(running, monkeypatch):
    """Here it runs from its source folder: the bar offers nothing then, and the command says so."""
    assert seen(running, "ui", "update")[-1] == {"possible": False, "state": ""}
    assert (await ask("update"))["r"] == {"possible": False} and (await ask("status"))["r"]["update"] == {"state": ""}
    wishes = []
    monkeypatch.setattr(running.updates, "wish", wishes.append)
    running._on_ui("update", {"do": "look"}, None)
    await ask("update")
    assert wishes == ["look", "install"]


async def test_nonsense_on_the_socket_does_no_harm(running):
    assert (await ask("launch_missiles"))["ok"] is False
    assert (await ask("submit"))["ok"] is False
    r, w = await dial()
    w.write(b"\xff\xfe garbage\n")
    assert await asyncio.wait_for(r.read(), 5) == b""
    assert (await ask("status"))["ok"]


async def test_a_helper_that_dies_comes_back(running):
    first = running.children["ui"].proc.pid
    running.children["ui"].cast("die")
    await until(lambda: running.children["ui"].alive and running.children["ui"].proc.pid != first and len(seen(running, "ui", "hello")) == 2)
    await until(lambda: len(seen(running, "driver", "own")) >= 2)      # the driver learns the new windows


async def test_a_helper_that_keeps_dying_is_given_up(running, monkeypatch):
    for n in range(2, 6):
        running.children["driver"].cast("die")
        await until(lambda: not running.children["driver"].alive)
        if n <= 4:
            await until(lambda: len(seen(running, "driver", "hello")) == n and running.children["driver"].alive)
    await until(lambda: seen(running, "ui", "state")[-1]["state"] == "error")
    await asyncio.sleep(1.5)
    assert not running.children["driver"].alive and running.session.trouble_code == "driver_dead"
    monkeypatch.setattr(A, "PULSE", 0)
    await asyncio.sleep(1.2)
    assert not running.children["driver"].alive, "our own question whether it lives is no reason to start it"
    running.session.submit("open the calculator")       # now somebody needs it, and what it died of may be over
    await until(lambda: running.session.log)
    assert running.session.log[-1]["result"] == "done" and running.children["driver"].alive


async def test_without_a_bar_the_desktop_says_what_is_wrong(running, monkeypatch):
    said = []
    monkeypatch.setattr(host, "notify", said.append)
    for n in range(2, 6):
        running.children["ui"].cast("die")
        await until(lambda: not running.children["ui"].alive)
        if n <= 4:
            await until(lambda: len(seen(running, "ui", "hello")) == n and running.children["ui"].alive)
    await until(lambda: said)
    assert "khubin doctor" in said[0] and not running.children["ui"].alive
    running.show()                                      # they open it once more
    await until(lambda: running.children["ui"].alive and seen(running, "ui", "show"))
    assert len(said) == 1


async def give_up(app, name, monkeypatch):
    """This helper has died too often. For the test once is enough."""
    monkeypatch.setattr(A, "RESTARTS", 0)
    monkeypatch.setattr(host, "notify", lambda text: None)
    app.children[name].cast("die")
    await until(lambda: name in app.given_up)


async def test_the_first_press_of_the_shortcut_brings_a_bar_back_that_was_given_up(running, monkeypatch):
    """It counted as open, so the first press closed it, and until then the microphone listened with nothing to show it."""
    (running.tmp / "log.headset").touch()
    running.show()
    await until(lambda: running.session.mic_on)
    await give_up(running, "ui", monkeypatch)
    assert not running.session.mic_on
    running._on_driver("hotkey", {"name": "open"}, None)
    await until(lambda: running.children["ui"].alive and running.session.mic_on)


@pytest.mark.parametrize("who", ["here", "on the phone"])
async def test_whoever_wants_to_speak_gets_the_ears_back_that_were_given_up(running, monkeypatch, who):
    (running.tmp / "log.headset").touch()
    await give_up(running, "ears", monkeypatch)
    listen = running.listen_here if who == "here" else A.RemoteHub(running).listen
    listen(True)
    await until(lambda: running.ears_ready)
    if who == "here":
        await until(lambda: running.session.mic_on)
    else:                                               # the sound of a phone cannot wait: they are told, and press again
        assert not running.session.mic_on and "ฟังเสียง" in seen(running, "ui", "say")[-1]["text"]
        listen(True)
    await until(lambda: seen(running, "ears", "listen"))
    assert running.session.mic_on and [p["on"] for p in seen(running, "ears", "listen")] == [True]


async def test_try_again_without_a_request_brings_the_driver_back(running, monkeypatch):
    """The bar went to rest as if all was well, but there was no shortcut any more until the next request."""
    await give_up(running, "driver", monkeypatch)
    assert running.session.state == "error"
    running._on_ui("resume", {}, None)
    await until(lambda: running.children["driver"].alive and len(seen(running, "driver", "hotkey")) == 2)
    assert running.session.state == "idle"


async def test_two_may_need_a_helper_at_once_that_was_given_up(running, monkeypatch):
    """A phone that shows the screen, and a request. The second one heard that the driver was gone, while the first was bringing it back."""
    await give_up(running, "driver", monkeypatch)
    look, _ = await asyncio.gather(running.driver.call("look"), running.driver.call("stream", on=True))
    assert look["frame"] and len(seen(running, "driver", "hello")) == 2


async def test_a_helper_that_takes_its_time_to_start_does_not_hang(running, monkeypatch):
    """On a computer that is busy a helper may need longer than the five seconds after which one counts as hanging. It was ended
    in the middle of its start, and so was the next one, until nobody tried any more."""
    monkeypatch.setattr(A, "HUNG", 0.4)
    monkeypatch.setattr(A, "PULSE", 0)
    slow = "import runpy, sys, time; time.sleep(2.5); sys.argv = ['', 'ui']; runpy.run_path('tests/stub_helper.py')"
    monkeypatch.setattr(A.App, "helper_command", lambda self, name: [sys.executable, "-c", slow])
    running.children["ui"].cast("die")
    await until(lambda: len(seen(running, "ui", "hello")) == 2, 10)
    assert len(running.deaths["ui"]) == 1


async def test_when_the_screen_cannot_be_controlled_it_says_so_and_leaves(home, monkeypatch):
    said = []
    monkeypatch.setattr(host, "notify", said.append)
    monkeypatch.setattr(A, "Eyes", NoEyes)
    monkeypatch.setattr(A.App, "helper_command", lambda self, name: [sys.executable, "-c", "import sys; sys.exit(3)"])
    assert await asyncio.wait_for(A.App().run(), 10) == 2 and "khubin doctor" in said[0]


async def test_the_shortcut_opens_and_closes(running):
    running._on_driver("hotkey", {"name": "open"}, None)
    await until(lambda: seen(running, "ui", "show"))
    running._on_driver("hotkey", {"name": "open"}, None)
    await until(lambda: seen(running, "ui", "hide"))


async def test_our_icon_opens_the_bar_as_the_shortcut_does(running):
    running._on_ui("wanted", {}, None)
    await until(lambda: seen(running, "ui", "show"))
    assert seen(running, "ui", "show")[-1]["focus"] and running.visible
    running._on_ui("wanted", {}, None)                  # it does not close it
    await until(lambda: len(seen(running, "ui", "show")) == 2)
    assert running.visible and not seen(running, "ui", "hide")


async def test_the_driver_hears_of_every_window_of_ours(running):
    """Some systems need more than three."""
    running._on_ui("ready", {"bar": 11, "overlay": 12, "others": [13, 14], "scale": 2}, None)
    await until(lambda: seen(running, "driver", "own")[-1]["windows"] == [11, 12, 13, 14])
    running._on_ui("keyboard", {"on": True}, None)      # what nobody here needs does no harm
    running._on_ui("ready", {"bar": 11, "overlay": 12, "scale": 2}, None)
    await until(lambda: seen(running, "driver", "own")[-1]["windows"] == [11, 12])


async def test_a_taken_shortcut_is_explained(running):
    running.change("hotkey", "ctrl+space")
    await until(lambda: seen(running, "ui", "say"))
    assert "ปุ่มลัด" in seen(running, "ui", "say")[-1]["text"]


async def test_when_another_program_has_the_usual_shortcut_the_second_one_is_taken_for_good(running, monkeypatch):
    monkeypatch.setitem(host.DEFAULTS, "hotkey", "ctrl+space")          # the stub says that this one is taken
    monkeypatch.setitem(host.DEFAULTS, "second_hotkey", "ctrl+alt+j")
    running.change("hotkey", "ctrl+space")
    await until(lambda: running.settings["hotkey"] == "ctrl+alt+j")
    assert seen(running, "driver", "hotkey")[-1] == {"open": "ctrl+alt+j"} and Settings()["hotkey"] == "ctrl+alt+j"
    await until(lambda: seen(running, "ui", "settings")[-1]["values"]["hotkey"] == "ctrl+alt+j")
    assert not seen(running, "ui", "say")


async def test_wrong_settings_are_refused_and_good_ones_kept(running):
    running.change("speed", "warp")
    assert running.settings["speed"] == "normal"
    running.change("speed", "fast")
    assert json.loads((running.tmp / "config/settings.json").read_text())["speed"] == "fast"
    assert sys.platform == "win32" or oct(os.stat(running.tmp / "config").st_mode)[-3:] == "700"


async def test_asking_for_the_microphone_without_one_says_so(running):
    running.listen_here(True)
    await until(lambda: seen(running, "ui", "say"))
    assert "ไมโครโฟน" in seen(running, "ui", "say")[-1]["text"] and not running.session.mic_on


async def test_the_command_line_talks_to_it(running, capsys):
    from khubin.cli import main
    out = []
    t = threading.Thread(target=lambda: out.append(main(["status"])))
    t.start()
    await asyncio.to_thread(t.join, 10)
    assert out == [0] and "idle" in capsys.readouterr().out


@pytest.mark.parametrize("language,said", [("th", "ยังไม่ได้เปิด"), ("en", "is not running")])
def test_the_command_line_complains_in_the_persons_language(home, capsys, language, said):
    from khubin.cli import main
    Settings().set("language", language)
    assert main(["stop"]) == 3 and said in capsys.readouterr().err


async def test_a_second_one_does_not_start(running):
    with pytest.raises(A.AlreadyRunning):
        await A.App()._listen()


@pytest.mark.parametrize("language", ["th", "en"])
@pytest.mark.parametrize("ends", ["soon", "now"])
async def test_a_brain_may_keep_an_eye_on_its_own_way_to_the_ai(running, monkeypatch, language, ends):
    """A sign-in, for instance. Its words are its own: nobody else in here knows what a sign-in is."""
    class Watching(ScriptedBrain):
        @classmethod
        async def watch(cls, report, say):
            if ends == "soon":
                say(("ใกล้หมดอายุ", "It ends soon"))
            else:
                report(BrainError("signed_out", says=("หมดอายุแล้ว", "It has ended"), fix=("พิมพ์: renew", "Type: renew")))
    monkeypatch.setattr(A.brain, "load", lambda: Watching)
    running.settings.set("language", language)
    await running._watch_brain()
    if ends == "soon":
        await until(lambda: seen(running, "ui", "say"))
        assert seen(running, "ui", "say")[-1]["text"] == {"th": "ใกล้หมดอายุ", "en": "It ends soon"}[language]
    else:
        await until(lambda: seen(running, "ui", "state")[-1]["state"] == "error")
        shown = seen(running, "ui", "state")[-1]
        assert (shown["text"], shown["sub"]) == {"th": ("หมดอายุแล้ว", "พิมพ์: renew"), "en": ("It has ended", "Type: renew")}[language]
        assert running.session.trouble_code == "signed_out"


async def test_a_headset_that_is_plugged_in_later_is_found_when_the_bar_opens(running):
    assert running.mics == []
    (running.tmp / "log.headset").touch()
    running.settings.set("listen_on_open", True)
    running.show()
    await until(lambda: running.session.mic_on)
    assert seen(running, "ui", "mic")[-1] == {"on": True, "available": True, "from": ""} and seen(running, "ears", "listen")[-1]["on"]
    assert seen(running, "ui", "settings")[-1]["options"]["mics"] == [{"id": "m1", "name": "Stub"}]
    running.hide()
    (running.tmp / "log.headset").unlink()
    running._on_ui("open_settings", {}, None)           # and gone again
    await until(lambda: running.mics == [])


async def test_another_microphone_than_the_chosen_one_is_named(running):
    running._on_ears("mic", {"id": "m2", "name": "Built-in", "missing": "usb"}, None)
    await until(lambda: seen(running, "ui", "say"))
    assert "Built-in" in seen(running, "ui", "say")[-1]["text"]


async def test_the_microphone_is_opened_once_when_the_ears_come_later_than_the_bar(running):
    """It was opened, closed and opened again, in the very moment in which the bar says that one can speak now."""
    (running.tmp / "log.headset").touch()
    running.visible = True
    running.children["ears"].cast("die")
    await until(lambda: running.session.mic_on)
    await asyncio.sleep(0.3)
    assert [p["on"] for p in seen(running, "ears", "listen")] == [True]


@pytest.mark.parametrize("off", ["button", "silence"])
@pytest.mark.parametrize("then", ["the model is ready", "the ears are started again"])
async def test_a_microphone_that_was_switched_off_stays_off(running, off, then):
    """They mute it while the model still loads. A moment later it was open again: the bar is open, and it had never listened."""
    (running.tmp / "log.headset").touch()
    running.show()
    await until(lambda: running.session.mic_on)
    if off == "button":
        running._on_ui("mic", {"on": False}, None)
    else:
        running.session._voice_at -= 100
        running.session.tick()
    if then == "the model is ready":
        running._on_ears("ready", {}, None)
    else:
        running.children["ears"].cast("die")
        await until(lambda: len(seen(running, "ears", "hello")) == 3)       # the second was the question which microphones there are
        await asyncio.sleep(0.2)
    assert not running.session.mic_on
    running.hide()
    running.show()                                      # opened anew it listens again, as always
    await until(lambda: running.session.mic_on)


async def test_closing_the_bar_here_does_not_end_the_microphone_of_a_phone(running):
    A.RemoteHub(running).listen(True)
    running.show()
    running.hide()
    assert running.session.mic_on


async def test_the_bar_hears_that_the_microphone_is_gone_in_the_middle_of_a_request(running):
    running.mics = [{"id": "m1", "name": "Stub"}]
    running._ears_state(True, "")
    running.listen_here(True)
    running.answers[:] = ['ask "Which one?"\n']
    running.session.submit("help me with this please")
    await until(lambda: running.session.card_info)
    running._on_ears("trouble", {"code": "mic_lost", "msg": "unplugged"}, None)
    await until(lambda: "ไมโครโฟน" in (seen(running, "ui", "say") or [{"text": ""}])[-1]["text"])
    assert not running.session.mic_on and seen(running, "ui", "mic")[-1]["on"] is False


async def test_a_phone_that_has_gone_quiet_does_not_give_this_computer_a_microphone(running):
    A.RemoteHub(running).listen(True)
    running.session._voice_at -= 100
    running.session.tick()
    await until(lambda: [p["on"] for p in seen(running, "ears", "listen")] == [True, False])
    await until(lambda: seen(running, "ui", "say"))
    assert seen(running, "ui", "mic")[-1] == {"on": False, "available": False, "from": ""}


async def test_whatever_is_started_again_the_bar_goes_on_showing_the_phone(running):
    """With new ears, and when they choose another microphone in the settings, the listening begins once more. A new bar has to be told."""
    A.RemoteHub(running).listen(True, device="iPhone (Safari)")
    running.children["ears"].cast("die")
    await until(lambda: len(seen(running, "ears", "listen")) == 2)
    running.change("mic", "m2")
    await until(lambda: len(seen(running, "ears", "listen")) == 3)
    before = len(seen(running, "ui", "mic"))
    running.children["ui"].cast("die")
    await until(lambda: len(seen(running, "ui", "mic")) > before)
    assert seen(running, "ui", "mic")[-1]["on"] and {p["from"] for p in seen(running, "ui", "mic") if p["on"]} == {"phone"}


def log_of(app):
    return (app.tmp / "state/khubin.log").read_text("utf-8")


@pytest.mark.parametrize("detailed", [False, True])
async def test_only_the_detailed_log_has_what_was_asked_and_done(running, detailed):
    running.change("debug_log", detailed)
    running.answers[:] = ['click 5 5 "Purple elephant"\ndone "The zebra is ready"\n']
    running.session.submit("feed the giraffe for me")
    await until(lambda: " task " in log_of(running))
    for word in ("giraffe", "elephant", "zebra"):
        assert (word in log_of(running)) is detailed, word


async def test_a_setting_that_is_refused_is_not_written_into_the_log(running):
    running.change("instructions", "my diary " * 1000)
    assert "refused" in log_of(running) and "diary" not in log_of(running)


async def test_a_mistake_in_the_background_is_in_our_log(running):
    async def broken():
        raise RuntimeError("a mistake of ours")
    asyncio.ensure_future(broken())
    await asyncio.sleep(0.05)
    gc.collect()
    await until(lambda: "a mistake of ours" in log_of(running))


async def test_a_full_disk_stops_nothing(running, monkeypatch):
    """The wish counts as long as we run. The switch for the phone stayed at "switching on" for ever, and a request in which
    the AI changed the colours ended with "something went wrong"."""
    def full():
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(running.settings, "_save", full)
    running.answers[:] = ['style background #102030\nspeed fast\ndone "Dark blue now"\n']
    running.session.submit("make it dark blue and hurry up")
    await until(lambda: running.session.task and running.session.task.told_end)
    assert running.session.task.outcome == ("done", "Dark blue now") and running.settings["speed"] == "fast"
    running._on_ui("remote_on", {"on": False}, None)
    await until(lambda: seen(running, "ui", "remote"))
    assert "could not be saved" in log_of(running)


async def test_that_a_limit_is_near_is_said_once_and_again_the_next_time(running):
    near = A.Usage(limit="five_hour", used=0.9, resets_at=round(time.time()) + 3600, warning=True)
    for _ in range(3):
        running._on_usage(near)
    running.usage_told["five_hour"] = time.time() - 1               # some hours later: that limit has begun anew
    running._on_usage(near)
    await until(lambda: len(seen(running, "ui", "say")) == 2)
    assert len(seen(running, "ui", "usage")) == 4


async def test_a_bar_that_was_started_again_knows_how_much_of_the_limit_is_used(running):
    running._on_usage(A.Usage(limit="five_hour", used=0.5, resets_at=1))
    running.children["ui"].cast("die")
    await until(lambda: len(seen(running, "ui", "usage")) == 2)
    assert seen(running, "ui", "usage")[-1]["used"] == 0.5


def test_a_damaged_settings_file_is_put_aside(tmp_path):
    """One comma too many, and with the first change of a setting everything else in the file was gone."""
    file = tmp_path / "settings.json"
    file.write_text('{"language": "en", "instructions": "Always sign with Egg",}')
    s = Settings(file)
    assert s.problem and s["language"] == "th"
    s.set("speed", "fast")
    assert json.loads(file.read_text())["speed"] == "fast" and "sign with Egg" in (tmp_path / "settings.damaged").read_text()
    s.set("speed", "slow")
    assert "sign with Egg" in (tmp_path / "settings.damaged").read_text()


@pytest.mark.parametrize("key,default,good,bad", [
    ("mic_off_s", 60, [0, 5, 3600], [4, 3601, -5, 30.5, "60", True, None]),
    ("answer_wait_s", 300, [30, 3600], [0, 29, 3601, 60.5, True]),
    ("go_on_after", 40, [5, 500], [0, 4, 501, 7.5, False]),
    ("sentence_end_s", 0.6, [0.4, 1, 3.0], [0, 0.39, 3.1, "1", True, float("nan")]),
    ("hand_wait_s", 1.6, [0.5, 2, 10], [0, 0.4, 10.5, True]),
    ("sensitivity", "normal", ["low", "high"], ["", "loud", 1, None]),
    ("hearing", {"way": "own", "of": {}},
     [{"way": "openrouter", "of": {"openrouter": {"model": "m", "seconds": 0.8}}}, {"way": "other", "of": {"other": {"address": "http://10.0.0.5:8000/v1", "model": "m"}, "openai": {}}}],
     ["openai", {"way": "openai"}, {"way": "somebody", "of": {}}, {"way": "own", "of": {"somebody": {}}}, {"way": "own", "of": {"other": "http://10.0.0.5"}},
      {"way": "own", "of": {"other": {"key": "sk-1"}}}, {"way": "own", "of": {"other": {"model": "m" * 501}}}, {"way": "own", "of": {"other": {"seconds": -1}}},
      {"way": "own", "of": {}, "key": "sk-1"}])])
def test_what_can_be_set_about_listening_and_waiting(tmp_path, key, default, good, bad):
    s = Settings(tmp_path / "settings.json")
    assert s[key] == default
    for value in good:
        s.set(key, value)
        assert Settings(s.path)[key] == value
    for value in bad:
        with pytest.raises(ValueError):
            s.set(key, value)
        s.path.write_text(json.dumps({key: value}))     # somebody has written it into the file themselves
        assert Settings(s.path)[key] == default


BEFORE = {"language": "en", "model": "careful", "speed": "fast", "confirm": "ask", "countdown_s": 5, "instructions": "Always sign with Egg", "hotkey": "super+k", "listen_on_open": True,
          "mic": "", "theme": {"background": "", "text": "", "accent": "#00ff00"}, "position": "left", "remote": {"on": False, "devices": [{"id": "x", "name": "phone"}]},
          "start_early": True, "blocked_apps": ["1Password"], "debug_log": False}         # a file of 26 December 2026, before there was a choice of AIs and a first start


@pytest.mark.parametrize("key", ["sk-ant-something", ""])
async def test_who_comes_from_an_older_version_goes_on(home, monkeypatch, key):
    """They would have had to connect again the AI that is connected, and to learn what they do every day; and the microphone did not open with the bar any more."""
    (home / "config/settings.json").write_text(json.dumps(BEFORE))
    asked = []
    monkeypatch.setattr(host, "secret_get", lambda name: asked.append(name) or (key if name == "anthropic" else ""))
    app = A.App()
    assert {k: app.settings[k] for k in BEFORE} == BEFORE
    await app._take_over()
    await asyncio.gather(*app._chores)
    assert Settings()["ai"]["way"] == ("claude" if key else "") and asked and Settings().older is not bool(key)
    f, first = replace(app.welcome.facts, ai=True, mic="yes", ears="here"), app.welcome.first
    assert first.now(f) == "hello", "who gets the pictures is new: they are asked once"
    first.press("start", f)
    assert first.now(f) == "ready" and first.now(replace(f, ai=False)) == "ai"
    app.ears_ready, app.mics, heard = True, [{"id": "a"}], []
    monkeypatch.setattr(app, "listen_here", heard.append)
    app._listen_if_wanted()
    assert heard == [True]


def ports():
    """The TCP ports on which this process waits for somebody."""
    ours = {os.readlink(f"/proc/self/fd/{fd}") for fd in os.listdir("/proc/self/fd") if os.path.exists(f"/proc/self/fd/{fd}")}
    rows = [line.split() for name in ("tcp", "tcp6") for line in open(f"/proc/self/net/{name}").readlines()[1:]]
    return [int(r[1].rsplit(":", 1)[1], 16) for r in rows if r[3] == "0A" and f"socket:[{r[9]}]" in ours]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="reads /proc")
async def test_no_port_is_open_until_the_page_for_the_phone_is_switched_on(running, monkeypatch):
    from khubin.remote import address, server
    from tests.remote_pages.kit import free_port
    assert running.remote is None and ports() == []
    port = free_port()

    async def here(_port):
        return {"origin": f"http://localhost:{port}", "owner": None, "published": False, "command": "", "problem": ""}
    monkeypatch.setattr(address, "find_address", here)
    monkeypatch.setattr(server.Remote.__init__, "__kwdefaults__", server.Remote.__init__.__kwdefaults__ | {"port": port})
    await running.remote_switch(True)
    assert ports() == [port]
    await running.remote_switch(False)
    assert ports() == []


async def test_the_screen_does_not_lock_while_somebody_is_at_work(running):
    """Also when they only watch from a phone, and a driver that was started again has to be asked anew."""
    running.answers[:] = ['ask "Which one?"\n', "wait 30000\n"]
    running.session.submit("help me with this please")
    await until(lambda: seen(running, "driver", "awake") == [{"on": True}])
    running.children["driver"].cast("die")
    await until(lambda: seen(running, "driver", "awake") == [{"on": True}] * 2, 8)
    running.session._card.opened -= 400                 # they have left, and it waits for as long as they have chosen
    await until(lambda: seen(running, "driver", "awake")[-1] == {"on": False})
    running.session.reply(running.session.card_info["id"], "the blue one")
    await until(lambda: seen(running, "driver", "awake")[-1] == {"on": True})
    running.session.stop()
    await until(lambda: seen(running, "driver", "awake")[-1] == {"on": False})


@pytest.mark.parametrize("wanted", [True, False])
async def test_it_listens_when_the_bar_opens_if_the_person_wants_that(running, wanted):
    (running.tmp / "log.headset").touch()
    running.settings.set("listen_on_open", wanted)
    running.show()
    await until(lambda: running.mics)
    await asyncio.sleep(0.1)
    assert running.session.mic_on is wanted


async def test_the_bar_knows_the_scale_best_and_the_driver_is_told(running):
    assert running.session.scale == 2                   # what the driver guessed
    running._on_ui("scale", {"scale": 1}, None)
    await until(lambda: seen(running, "driver", "own")[-1].get("scale") == 1)
    assert running.session.scale == 1
    first = running.children["driver"].proc.pid
    running.children["driver"].cast("die")
    await until(lambda: running.children["driver"].alive and running.children["driver"].proc.pid != first and seen(running, "driver", "own")[-1].get("scale") == 1)
    assert running.session.scale == 1, "a new driver guesses again, and that does not count"
    assert seen(running, "driver", "own")[-1]["windows"] == [11, 12]


async def test_it_leaves_with_the_desktop(running, monkeypatch):
    """Otherwise it would live on after a logout, and the next login would find it "already running", without a screen."""
    running.children["ui"].cast("die")
    await until(lambda: len(seen(running, "ui", "hello")) == 2)
    assert not running.quitting.is_set(), "the bar died, but the desktop is there"
    monkeypatch.setattr(host, "desktop_is_gone", lambda: True)
    running.children["driver"].cast("die")
    await until(running.quitting.is_set)
    assert len(seen(running, "driver", "hello")) == 1


async def test_the_bar_hears_how_long_ago_they_started_us(running):
    """Then it takes the keyboard only when they have not gone on writing something else, see test_ui_bar.py."""
    running._greet = True
    for _ in range(2):                                  # the second time it is a bar that had to be started again
        running._on_ui("ready", {"bar": 11, "overlay": 12, "scale": 2}, None)
    await until(lambda: len(seen(running, "ui", "show")) == 2)
    first, again = seen(running, "ui", "show")
    assert first["focus"] and 0.1 < first["age"] < 3600 and again == {"focus": False} and running.visible


def on_monitor(app, id_, x):
    (app.tmp / "log.where").write_text(json.dumps({"id": id_, "x": x, "y": 0, "w": 1920, "h": 1080, "scale": id_}))


async def test_the_bar_is_told_on_which_monitor_it_belongs_before_it_is_shown(running):
    def told():
        return [(e, p) for e, p in log(running, "ui") if e in ("screen", "show")]
    running.show()
    await until(lambda: told())
    assert told() == [("show", {"focus": True, "age": 0})], "there is one screen, and nothing to say about it"
    on_monitor(running, 1, 0)
    running.show()
    await until(lambda: len(told()) == 3)
    on_monitor(running, 2, 1920)                        # they go on working on the other monitor
    running._on_driver("hotkey", {"name": "open"}, None)
    running._on_driver("hotkey", {"name": "open"}, None)
    await until(lambda: len(told()) == 5)
    assert [(e, p.get("id")) for e, p in told()[1:]] == [("screen", 1), ("show", None), ("screen", 2), ("show", None)]
    assert running.session.scale == 2, "drawings fit at once, also when that monitor has another scale"
    running.children["ui"].cast("die")
    await until(lambda: len(told()) == 7)
    assert [e for e, _ in told()[5:]] == ["screen", "show"], "a bar that was started again has to hear it too"


async def test_a_driver_that_does_not_answer_does_not_hold_up_the_bar(running, monkeypatch):
    monkeypatch.setattr(A, "AT_ONCE", 0.1)
    (running.tmp / "log.where").write_text("hang")
    running.show()
    await until(lambda: seen(running, "ui", "show"), 1)
    running.hide()
    running.show()
    running.hide()                                      # they have changed their mind before the driver said anything
    await asyncio.sleep(0.4)
    assert len(seen(running, "ui", "show")) == 1 and seen(running, "ui", "hide")


@pytest.mark.parametrize("way", ["show", "toggle"])
async def test_the_first_request_from_a_terminal_finds_the_bar_open(running, way):
    on_monitor(running, 1, 0)
    r, w = await dial()
    w.write(b'{"id":1,"m":"%s","p":{"focus":false}}\n{"id":2,"m":"submit","p":{"text":"do it for me"}}\n' % way.encode())
    await until(lambda: running.session.log)
    w.close()
    said = [e for e, p in log(running, "ui") if e in ("show", "screen") or p.get("state") == "thinking"]
    assert said[:3] == ["screen", "show", "state"]


async def test_a_click_below_the_bar_goes_through_it_where_the_driver_cannot_do_that_itself(running):
    running._on_driver("aside", {"n": 7, "on": True}, None)
    await until(lambda: seen(running, "driver", "aside_done") == [{"n": 7}])
    assert seen(running, "ui", "aside") == [{"n": 7, "on": True}]
    running.children["ui"].kill()
    await until(lambda: not running.children["ui"].alive)
    running._on_driver("aside", {"n": 8, "on": True}, None)
    await until(lambda: seen(running, "driver", "aside_done")[-1] == {"n": 8}, 2)       # no bar is in the way


async def test_a_microphone_that_the_system_does_not_let_us_use(running):
    """Not "there is none": the person has to hear where to allow it, and it works as soon as they have."""
    (running.tmp / "log.headset").write_text("denied")
    running.show()
    await until(lambda: running.ears_error == "mic_denied")
    running.listen_here(True)
    await until(lambda: seen(running, "ui", "say"))
    assert seen(running, "ui", "say")[-1]["text"] == running.tr("mic_denied") and not running.session.mic_on
    (running.tmp / "log.headset").write_text("")
    running.show()
    await until(lambda: running.session.mic_on)
    running._on_ears("trouble", {"code": "mic_denied", "msg": "taken away again"}, None)
    await until(lambda: len(seen(running, "ui", "say")) == 2)
    assert seen(running, "ui", "say")[-1]["text"] == running.tr("mic_denied") and not running.session.mic_on


async def test_any_brain_will_do(running, monkeypatch):
    """It says itself what can be chosen in the settings, and what stands behind it."""
    made = []

    class Small(ScriptedBrain):
        models = {"light": "small-1"}

        def __init__(self, system, model, *, on_usage=None):
            super().__init__(['done "ok"\n'] * 9)
            made.append((model, on_usage, "You are Khubin" in system))
    monkeypatch.setattr(A.brain, "load", lambda: Small)
    assert running.settings["model"] == "standard" and (await ask("status"))["r"]["model"] == "small-1"
    running.change("instructions", "Always be brief")
    running.session.submit("please do it for me")
    await until(lambda: running.session.log)
    assert made[0] == ("light", running._on_usage, True) and running.session.log[-1]["result"] == "done"
    running._tell_settings()
    await until(lambda: seen(running, "ui", "settings")[-1]["options"].get("models") == ["light"])


async def test_without_a_way_to_the_ai_the_bar_says_what_to_do(running, monkeypatch):
    def none():
        raise BrainError("no_key", "nobody has entered one")
    monkeypatch.setattr(A.brain, "load", none)
    running.change("instructions", "Always be brief")
    running.show()
    await until(lambda: seen(running, "ui", "show"))
    await asyncio.sleep(0.2)
    assert seen(running, "ui", "state")[-1]["state"] == "idle", "they may have opened it for a plain command, which needs no AI"
    running.session.submit("do it for me")
    await until(lambda: seen(running, "ui", "state")[-1]["state"] == "error" and seen(running, "ui", "welcome"))
    assert seen(running, "ui", "welcome")[-1]["step"] == "ai" and seen(running, "ui", "welcome_window")[-1]["open"]
    shown = seen(running, "ui", "state")[-1]
    assert (shown["text"], shown["sub"]) == (running.tr("no_key"), running.tr("no_key_sub")) and (await ask("status"))["r"]["trouble"] == "no_key"


def test_our_age_counts_from_the_moment_we_were_started():
    code = "import time; t = time.time(); from khubin.host import our_age; a = our_age(); print(a - (time.time() - t))"
    begun = time.time()
    before = float(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout)
    assert -0.02 <= before < time.time() - begun + 0.02     # what Python itself needed until our first line; Linux counts in hundredths


async def test_the_shortcut_may_come_from_the_ui(running):
    """On a Mac. While a new one is chosen it opens nothing, wherever it comes from."""
    running._on_ui("recording", {"on": True}, None)
    running._on_ui("hotkey", {}, None)
    assert not running.visible
    running._on_ui("recording", {"on": False}, None)
    running._on_ui("hotkey", {}, None)
    assert running.visible
    running._on_ui("hotkey", {}, None)
    assert not running.visible


@pytest.mark.parametrize("by_login", [True, False])
async def test_who_logs_in_does_not_get_the_bar_and_who_opens_it_does(home, monkeypatch, by_login):
    """macOS opens us both ways without a word on the command line, and later tells us when somebody opens Khubin once more."""
    told = []
    monkeypatch.setattr(host, "check_in", lambda loop, again, leave: told.append((again, leave)) or by_login)
    for name, value in (("STUB_LOG", str(home / "log")), ("PYTHONPATH", os.getcwd())):
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(host, "desktop_is_gone", lambda: False)
    monkeypatch.setattr(A, "Eyes", NoEyes)
    monkeypatch.setattr(A.brain, "load", lambda: ScriptedBrain)
    monkeypatch.setattr(A.App, "helper_command", lambda self, name: [sys.executable, "tests/stub_helper.py", name])
    app = A.App()
    app.mind = app.session.mind = Mind(lambda: ScriptedBrain([]))
    task = asyncio.create_task(app.run(show=True))
    await asyncio.wait_for(app.ready.wait(), 10)
    await asyncio.sleep(0.2)
    assert app.visible is not by_login
    (again, leave), = told
    again()
    assert app.visible
    leave()
    assert await asyncio.wait_for(task, 10) == 0


def alive_ones(monkeypatch):
    """Every helper that is started from now on."""
    started, start = [], A.Child.start

    async def noted(child):
        started.append(child)
        await start(child)
    monkeypatch.setattr(A.Child, "start", noted)
    return lambda: [c.name for c in started if c.alive]


@pytest.mark.parametrize("when", ["two permissions at once", "it has just died", "it was given up"])
async def test_there_is_never_a_second_one_of_a_helper(running, monkeypatch, when):
    """Both would press the mouse, or hear the shortcut, and nobody would ever end the first one."""
    alive = alive_ones(monkeypatch)
    if when == "it was given up":
        await give_up(running, "driver", monkeypatch)
        monkeypatch.setattr(A, "RESTARTS", 3)
        await running.restart("driver")
    elif when == "it has just died":
        running.children["driver"].cast("die")
        await until(lambda: running.deaths.get("driver"))
        await running.restart("driver")
    else:
        await asyncio.gather(running.restart("driver"), running.restart("driver"))
    assert (await running.driver.call("look"))["frame"] and "driver" not in running.given_up
    await asyncio.sleep(0.6)                            # as long as the one that has died would have been waited with
    assert alive() == ["driver"] and running.children["driver"].alive


async def test_a_new_driver_hears_who_has_the_keyboard_and_that_the_ai_is_at_work(running):
    """The bar says it only once, and nobody else can see it on a Mac: what the person writes there would have counted as their hand on the keyboard,
    and a hand on the mouse while the AI thinks as nobody's."""
    running._on_ui("keyboard", {"on": True}, None)
    running.session.arm(moves=False)
    await until(lambda: seen(running, "driver", "keyboard") and seen(running, "driver", "arm"))
    running.children["driver"].cast("die")
    await until(lambda: len(seen(running, "driver", "keyboard")) == 2)
    assert seen(running, "driver", "keyboard")[-1] == {"on": True} and seen(running, "driver", "arm") == [{"on": True, "moves": False}] * 2
    order = [e for e, _ in log(running, "driver")]
    assert order[::-1].index("keyboard") < order[::-1].index("own"), "it has to know the bar first"
    running.session.arm(False)
    running.children["driver"].cast("die")
    await until(lambda: len(seen(running, "driver", "keyboard")) == 3)
    assert len(seen(running, "driver", "arm")) == 3, "and nothing about a request that is over"


async def test_a_bar_that_dies_does_not_keep_the_keyboard(running):
    running._on_ui("keyboard", {"on": True}, None)
    running._on_ui("recording", {"on": True}, None)
    running.children["ui"].cast("die")
    await until(lambda: [p["on"] for p in seen(running, "driver", "keyboard")] == [True, False])
    running._on_driver("hotkey", {"name": "open"}, None)
    assert running.visible, "and the shortcut is no longer one that is being chosen"


async def test_what_was_said_to_the_window_of_the_start_is_no_request(running):
    """They try whether it hears them. The words belong to the page, but at the first short silence a request had begun with them, and five seconds later it
    counted as complete: the AI took "hello can you hear me" for something to do."""
    w = running.welcome
    w.first.done, w.first.past = False, ["try", "ai", "see", "show", "control", "do"]
    (running.tmp / "log.headset").touch()
    await running._count_mics()
    running.listen_here(True)
    w.open()
    for event, text in (("speech_start", ""), ("partial", "hello can you"), ("pause", "hello can you hear me"), ("final", "hello can you hear me")):
        running._on_ears(event, {"text": text}, None)
    assert "voice" in w.first.past, "it was heard"
    await asyncio.sleep(0.1)
    assert not running.session.busy and not running.session.log, running.session.log
    w.first.past.remove("voice")
    A.RemoteHub(running).listen(True)                   # somebody with a phone does not see that window, which was left open
    running._on_ears("final", {"text": "hello can you hear me"}, None)
    await until(lambda: running.session.log)


async def test_a_sentence_for_the_window_of_the_start_ends_there(running):
    """They have set that a sentence ends late. What they had said before the window came waited for the rest of it, and the rest went to the window: so it
    waited until they spoke again, and until then nothing was done."""
    w = running.welcome
    (running.tmp / "log.headset").touch()
    await running._count_mics()
    running.change("sentence_end_s", 1)
    running.listen_here(True)
    for event, text in (("speech_start", ""), ("final", "open the mail")):
        running._on_ears(event, {"text": text, "n": 1}, None)
    w.first.done, w.first.past = False, ["try", "ai", "see", "show", "control", "do"]
    w.open()
    for event, text in (("speech_start", ""), ("partial", "hello"), ("final", "hello can you hear me")):
        running._on_ears(event, {"text": text, "n": 2}, None)
    assert "voice" in w.first.past
    await until(lambda: running.session.log)
    assert [x["asked"] for x in running.session.log] == ["open the mail"] and not running.second.waiting


# ---------------------------------------------------------------- how the ears listen, and who listens besides them


@pytest.fixture
def service(monkeypatch):
    """Before `running`: somebody else than we can be chosen to hear what is said, and it is a stand-in."""
    monkeypatch.setattr(A, "Hearing", stub_hearing.Hearing)


async def chosen(app, **answers):
    app.hearing.elsewhere, app.hearing.answers = True, {k.replace("_", " "): v for k, v in answers.items()}
    app.change("hearing", {"way": "openai", "of": {}})
    await until(lambda: any(told["sound"] for told in seen(app, "ears", "tune")))


async def test_the_ears_are_told_how_to_listen_after_each_hello_and_with_each_change(service, running):
    usual = {"end_ms": 600, "sense": "normal", "sound": False}
    await until(lambda: seen(running, "ears", "tune") == [usual])
    for key, value in (("sentence_end_s", 2), ("sentence_end_s", 0.45), ("sensitivity", "low"), ("sensitivity", "low"), ("mic_off_s", 30), ("sensitivity", "loud")):
        running.change(key, value)
    await chosen(running)
    slow = {"end_ms": 450, "sense": "low", "sound": True}
    assert seen(running, "ears", "tune") == [usual, {**usual, "end_ms": 450}, {**slow, "sound": False}, slow], "a later end is nothing for the ears"
    (running.tmp / "log.headset").touch()
    running.show()
    await until(lambda: running.session.mic_on)
    running.children["ears"].cast("die")
    await until(lambda: len(seen(running, "ears", "listen")) == 2)
    order = [e for e, _ in log(running, "ears")]
    after = order[order.index("die"):]
    assert seen(running, "ears", "tune")[4:] == [slow] and after.index("tune") < after.index("listen"), "before they hear anything"
    running.hearing.elsewhere = False                   # it has failed, and rests for a while
    running._tell_hearing(**running.hearing.told())
    await until(lambda: seen(running, "ears", "tune")[-1]["sound"] is False)


async def test_the_service_hears_the_sound_and_its_words_count(service, running):
    await chosen(running, open_the_male="open the mail")
    for event, p, data in (("speech_start", {}, None), ("partial", {"text": "open the"}, None), ("pause", {"text": "open the", "n": 1}, b"the first half"),
                           ("pause", {"text": "open the male", "n": 2}, b"sound"), ("final", {"text": "open the male", "n": 2}, None)):
        running._on_ears(event, p, data)
    assert not running.session.busy
    await until(lambda: running.session.log)
    assert running.hearing.asked == [(b"sound", "open the male")] and running.session.log[-1]["asked"] == "open the mail"
    await until(lambda: {"text": "open the mail", "final": True} in seen(running, "ui", "transcript"))
    assert {"text": "open the male", "final": False, "wait": True} in seen(running, "ui", "transcript")


async def test_a_trial_on_the_window_of_the_start_is_nothing_for_a_service(service, running):
    """The page seemed to hear nothing for as long as the service took. And when they closed it meanwhile, "delete all my mails, haha" became a request."""
    w = running.welcome
    await chosen(running, first_open_the_male="first open the mail")
    running.hearing.slow = 0.3
    running._on_ears("speech_start", {}, None)
    running._on_ears("final", {"text": "first open the male", "n": 1}, b"sound")          # for us: the window was not open yet
    w.first.done, w.first.past = False, ["try", "ai", "see", "show", "control", "do"]
    (running.tmp / "log.headset").touch()
    await running._count_mics()
    running.listen_here(True)
    w.open()
    for event, text in (("speech_start", ""), ("pause", "delete all my mails"), ("final", "delete all my mails")):
        running._on_ears(event, {"text": text, "n": 2}, b"sound")
    assert "voice" in w.first.past, "it shows at once that they were heard"
    w.on_page({"do": "close"})
    await asyncio.sleep(0.6)
    assert [x["asked"] for x in running.session.log] == ["first open the mail"] and [own for _, own in running.hearing.asked] == ["first open the male"]


async def test_a_sentence_that_the_line_has_cut_off_approves_nothing(running):
    running.answers[:] = ['click 5 5 "Send"\nlook\n'] * 9
    running.session.submit("send it for me")
    await until(lambda: running.session.card_info)
    first = running.session.card_info["id"]
    for cut in (True, False):                           # they had perhaps gone on: "send it ... no, wait"
        running._on_ears("speech_start", {}, None)
        running._on_ears("final", {"text": "ส่งเลย", "n": 1, "cut": cut}, None)
        await asyncio.sleep(0.05)
        assert ((running.session.card_info or {}).get("id") == first) is cut


@pytest.mark.parametrize("what", ["the ears die", "new ears", "the microphone is gone", "ours is chosen", "another service is chosen"])
async def test_nothing_that_was_said_waits_for_a_service_that_nobody_listens_to_any_more(service, running, monkeypatch, what):
    await chosen(running)
    running.hearing.slow = 1000
    running._on_ears("speech_start", {}, None)
    running._on_ears("final", {"text": "open the male", "n": 1}, b"sound")
    assert running.second.waiting and not running.session.busy
    if what == "the ears die":                          # too often, and no new ones come
        await give_up(running, "ears", monkeypatch)
    elif what == "new ears":                            # the model has just arrived: that is no death, and nobody tells of one
        await running.restart("ears")
    elif what == "the microphone is gone":
        running._on_ears("trouble", {"code": "mic_lost", "msg": "unplugged"}, None)
    else:
        running.hearing.elsewhere = what == "another service is chosen"
        running.change("hearing", {"way": "own" if what == "ours is chosen" else "other", "of": {}})
    await until(lambda: running.session.log)
    assert running.session.log[-1]["asked"] == "open the male" and not running.second.waiting


async def test_whoever_listens_is_woken_when_a_microphone_opens_or_a_voice_begins(service, running):
    """A server at home puts its model away when it has nothing to do, and needs seconds to load it."""
    before = running.hearing.woken
    running.mics, running.ears_ready = [{"id": "m1", "name": "Stub"}], True
    running.listen_here(True)
    assert running.hearing.woken == before + 1
    running.listen_here(False)
    A.RemoteHub(running).listen(True)
    await until(lambda: running.hearing.woken == before + 2)
    running._on_ears("speech_start", {}, None)
    assert running.hearing.woken == before + 3, "they may have chosen that it never closes"


class Page:
    """In the place of First, for the page on which somebody is chosen to listen. What it shows and orders is tested in test_first_run.py."""
    ways, way, language = ("own", "openai"), "openai", "th"

    def view(self, facts, only):
        return {"step": only, "ears": facts.ears, "way": self.way}

    def press(self, do, facts, value, only):
        assert only == "hear"
        return [{"key": ("connect", json.dumps({"way": "openai", "key": value})), "way": ("choose", value), "page": ("page", "https://example.com/keys"), "back": ("cancel", "")}[do]]


async def test_the_settings_can_look_and_choose_who_listens(service, running, monkeypatch):
    opened = []
    monkeypatch.setattr(running, "_browse", opened.append)
    running.choosing_hearing = Page()
    running._on_ui("open_settings", {}, None)
    running._on_ui("hearing", {"do": "disconnect", "way": "openai"}, None)
    for do, value in (("page", ""), ("key", "sk-1"), ("way", "own"), ("back", "")):
        running._on_ui("hearing", {"press": do, "value": value}, None)
    assert running.hearing.wishes == [{"do": "look"}, {"do": "disconnect", "way": "openai"}, {"do": "connect", "way": "openai", "key": "sk-1"},
                                      {"do": "choose", "way": "own"}, {"do": "cancel", "way": ""}]
    assert opened == ["https://example.com/keys"]
    await until(lambda: len(seen(running, "ui", "hearing")) == 4)
    assert seen(running, "ui", "hearing")[-1] == {**running.hearing.told(), "here": True, "page": {"step": "hear", "ears": "here", "way": "openai"}}


async def test_the_page_about_who_listens_follows_the_language_and_the_download(service, running):
    running.choosing_hearing = Page()
    running.change("language", "en")
    await until(lambda: seen(running, "ui", "hearing"))
    assert running.choosing_hearing.language == "en"
    n = len(seen(running, "ui", "hearing"))
    await running._model_is_here("ears")
    await until(lambda: len(seen(running, "ui", "hearing")) == n + 1)


async def test_the_line_to_the_service_is_closed_at_the_end(service, home, monkeypatch):
    monkeypatch.setattr(A, "Eyes", NoEyes)
    app = A.App()
    await app._end()
    assert app.hearing.closed
