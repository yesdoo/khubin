"""A microphone that breaks off and is there again, one that is gone, and one that the system refuses."""
import threading
import time

import pytest

from khubin.ears import service as S
from khubin.ears.mic import Mic, NoMic
from tests.pace import SLOW
from tests.test_ears_service import LOUD, QUIET, Core, FakeRecorder, folder  # noqa: F401  (folder is a fixture)

BUILT_IN, HEADSET = Mic("m1", "Built in"), Mic("m2", "Headset")


@pytest.fixture
def core(folder, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "STEADY", 0.1)
    monkeypatch.setattr(S, "AGAIN", (0, 0.1, 0.1))
    c = Core(folder, monkeypatch, mics=[HEADSET, BUILT_IN])
    c.call("hello")
    return c


def listening(core, number=0):
    core.cast("listen", on=True, source="mic", mic="m2")
    r = core.recorder(number)
    time.sleep(0.12)
    return r


def test_the_same_microphone_goes_on(core):
    r = listening(core)
    r.heard(QUIET.tobytes() + LOUD.tobytes() + b"x")
    core.wait_for("partial")
    r.lost(True, "Windows has set it up anew", False)
    new = core.recorder(1)
    assert new.mic == HEADSET
    new.heard(QUIET.tobytes() + LOUD.tobytes() + QUIET.tobytes())
    core.wait_for("final", 2)
    finals = [p for e, p in core.events if e == "final"]
    assert finals[0]["text"] == "" and "cut" not in finals[0], "half a sentence is no request, and approves nothing"
    assert finals[1]["text"] and "cut" not in finals[1]
    assert core.names().count("mic") == 1 and "trouble" not in core.names()


def test_it_may_take_a_moment(core):
    r = listening(core)
    core.mics.remove(HEADSET)
    r.lost(True, "the sound service has started anew", False)
    time.sleep(0.05)
    core.mics.insert(0, HEADSET)
    assert core.recorder(1).mic == HEADSET and "trouble" not in core.names()


def test_it_is_in_the_list_but_cannot_be_opened_yet(core):
    listening(core).lost(True, "the sound service has started anew", False)
    for n in (1, 2):
        core.recorder(n).lost(False, "cannot be opened", False)
    r = core.recorder(3)
    r.heard(QUIET.tobytes() + LOUD.tobytes() + QUIET.tobytes())
    core.until(lambda: [p for e, p in core.events if e == "final" and p["text"]])
    assert r.mic == HEADSET and "trouble" not in core.names()


def test_it_is_open_and_says_nothing(core, monkeypatch):
    listening(core).lost(True, "broke off", False)
    monkeypatch.setattr(S, "AT_ONCE", 0.05)
    r = core.recorder(1)
    time.sleep(0.1)
    r.lost(False, "no sound for 10 s", False)
    assert core.wait_for("trouble") == {"code": "mic_lost", "msg": "no sound for 10 s"} and len(FakeRecorder.made) == 2


@pytest.mark.parametrize("two_words", [True, False])
def test_never_another_one(core, two_words):
    """They have taken the headset off: the microphone in the room is not what they meant."""
    r = listening(core)
    core.mics.remove(HEADSET)
    r.lost(*(True, "unplugged") if two_words else (True, "unplugged", False))
    assert core.wait_for("trouble") == {"code": "mic_lost", "msg": "unplugged"} and len(FakeRecorder.made) == 1


def test_does_not_go_round_in_circles(core):
    core.cast("listen", on=True, source="mic", mic="")
    core.recorder().lost(True, "broken", False)
    assert core.wait_for("trouble") == {"code": "mic_lost", "msg": "broken"} and len(FakeRecorder.made) == 1
    listening(core, 1).lost(True, "broken again", False)
    for n in range(2, 5):
        core.recorder(n).lost(False, "cannot be opened", False)     # it had worked before: it is lost, not missing
    assert core.wait_for("trouble", 2) == {"code": "mic_lost", "msg": "cannot be opened"}
    time.sleep(0.2)
    assert len(FakeRecorder.made) == 5


@pytest.mark.parametrize("late", [True, False])
def test_the_system_refuses(core, monkeypatch, late):
    """macOS after the person's "no", Windows when the recording begins (late), or before."""
    if not late:
        def choose(_wanted):
            raise NoMic("not allowed", denied=True)
        monkeypatch.setattr(S, "choose", choose)
    core.cast("listen", on=True, source="mic", mic="")
    if late:
        time.sleep(0.12)
        core.recorder().lost(False, "not allowed", True)
    assert core.wait_for("trouble") == {"code": "mic_denied", "msg": "not allowed"}


def test_the_permission_is_taken_back_while_we_listen(core, monkeypatch):
    def denied():
        raise NoMic("not allowed any more", denied=True)
    r = listening(core)
    monkeypatch.setattr(S, "microphones", denied)
    t = time.monotonic()
    r.lost(True, "broke off", False)
    assert core.wait_for("trouble") == {"code": "mic_denied", "msg": "not allowed any more"} and time.monotonic() - t < 0.1 * SLOW


def test_a_mistake_of_ours_is_told_too(core, monkeypatch):
    r = listening(core)
    monkeypatch.setattr(S, "microphones", lambda: 1 / 0)
    r.lost(True, "broke off", False)
    p = core.wait_for("trouble")
    assert p["code"] == "mic_lost" and "ZeroDivisionError" in p["msg"]


def test_switched_off_while_it_is_looked_for(core, monkeypatch):
    """Otherwise the microphone would stay on after the person has switched it off."""
    r = listening(core)
    asked, go = threading.Event(), threading.Event()

    def slow():
        asked.set()
        go.wait(3)
        return [HEADSET], ""

    monkeypatch.setattr(S, "microphones", slow)
    r.lost(True, "broke off", False)
    assert asked.wait(3)
    core.cast("listen", on=False)
    core.until(lambda: core.service._turn == 2)
    go.set()
    time.sleep(0.1)
    assert len(FakeRecorder.made) == 1 and core.service._recorder is None and "trouble" not in core.names()


def test_an_old_recorder_has_nothing_to_say(core):
    core.cast("listen", on=True, source="mic", mic="m1")
    old = core.recorder()
    core.cast("listen", on=True, source="mic", mic="m2")
    core.recorder(1)
    old.lost(True, "too late", False)
    core.settled()
    assert "trouble" not in core.names() and not FakeRecorder.made[1].closed
