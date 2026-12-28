"""When does the screen of a Mac count as locked? The values are those of macOS 15.8 and 26.7."""
import importlib

import pytest

from . import standin
from .test_hands import window


@pytest.fixture
def s(monkeypatch):
    with standin.macos() as m:
        monkeypatch.setattr(m.windows, "AS_IT_IS", 0)
        standin.S.__init__()
        session = importlib.import_module("khubin.driver.mac.session")
        session.Q.CGSessionCopyCurrentDictionary = lambda: session.says
        session.says = {}
        m.whose.path = lambda pid: {11: "/System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow"}.get(pid, "/Applications/Notes.app/Contents/MacOS/Notes")
        yield session


def test_a_program_that_crashes_does_not_lock_the_screen(s):
    standin.S.front, standin.S.windows = 10, [window(5, 10, "Notes")]
    assert not s.is_locked()
    standin.S.front, standin.S.windows = 11, []
    assert not s.is_locked(), "macOS 15 calls the lock screen the program in front, and it is not to be seen"
    standin.S.windows = [window(6, 11, "", layer=2004)]
    assert s.is_locked(), "the screen saver, or a dark screen, without a password"
    standin.S.front, s.says = 10, {"CGSSessionScreenIsLocked": 1}
    assert s.is_locked()
    s.says = None
    assert s.is_locked()


def test_a_dark_screen_counts_as_locked_at_once(s):
    """The display had been sent to sleep, and macOS 26.7 and 27.0 called neither the screen locked nor the lock screen the program in front: that was to come
    after the five minutes that somebody had chosen."""
    standin.S.front, standin.S.windows = 10, [window(5, 10, "Notes")]
    s.Q.CGDisplayIsAsleep = lambda display: True
    assert s.is_locked()
