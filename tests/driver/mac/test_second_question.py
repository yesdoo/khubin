"""macOS asks a second time when the first picture is taken. The person has to meet that question on the page about the permission, not in their first request."""
import time
from types import SimpleNamespace

import pytest

from . import standin
from .test_hands import window


@pytest.fixture
def m(monkeypatch):
    with standin.macos() as modules:
        monkeypatch.setattr(modules.windows, "AS_IT_IS", 0)
        monkeypatch.setattr(modules.camera.rights, "threading", SimpleNamespace(Thread=lambda target, **_: SimpleNamespace(start=target)))
        monkeypatch.setitem(standin.APPS, 77, "com.apple.UserNotificationCenter")
        standin.S.__init__()
        yield modules


def test_the_screen_counts_as_allowed_when_the_second_question_has_been_answered(m, monkeypatch):
    clock, looks = [1000.0], []
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    second = m.camera.rights.Second()

    def look():                                                         # what opening a stream does
        looks.append(1)
        second.stream_opens()

    def told(screen=True, control=False):
        clock[0] += 0.5
        return second.told({"screen": screen, "control": control}, look)
    standin.S.windows = [window(5, 77, "", layer=8)]                    # something else that macOS wants to know
    assert told(screen=False) == {"screen": False, "control": False} and not looks
    assert told() == {"screen": False, "control": False, "why": {"screen": "asking"}} and looks == [1], "just allowed: a picture, and nothing said before it is there"
    standin.S.windows.append(window(6, 77, "", layer=8))
    clock[0] += 60                                                      # they read it, slowly
    assert told()["screen"] is True, "nobody has seen it within the time in which it comes"
    second.stream_opens()
    standin.S.windows.append(window(7, 77, "", layer=8))
    for _ in range(200):
        assert told()["why"] == {"screen": "asking"}
    standin.S.windows = [window(8, 77, "", layer=8)]                    # answered, and now it asks about the microphone
    assert told()["screen"] is True and told()["screen"] is True and looks == [1]


def test_started_anew_by_macos_in_the_middle_of_the_first_start_it_asks_too_but_not_later(m):
    for control, expected in ((False, [1]), (True, [])):
        looks = []
        second = m.camera.rights.Second()
        assert second.told({"screen": True, "control": control}, lambda: looks.append(1))["screen"] is True
        second.told({"screen": True, "control": control}, lambda: looks.append(1))
        assert looks == expected
