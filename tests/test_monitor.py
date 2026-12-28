"""Parts of the driver that need no screen: above all the thread that sends the live picture and notices large changes."""
import threading
import time

import numpy as np
import pytest

from khubin.driver import monitor, service
from khubin.driver.system import Pointer


class Screen:
    """Stands for that of a system. look: from the number of the picture to what it shows."""

    def __init__(self, look):
        self.look, self.n = look, 0

    def pointer(self):
        return Pointer(5, 5)

    def grab(self):
        self.n += 1
        return self.look(self.n)

    def close(self):
        pass


def page(shade: int) -> np.ndarray:
    return np.full((400, 600), 0xFF000000 + shade, np.uint32)


class Watching:
    """A monitor at work. Counts the pictures it sends and the changes it tells."""

    def __init__(self, look):
        self.pictures, self.changes, self.more = 0, 0, threading.Condition()
        self.m = monitor.Monitor(lambda: Screen(look), 2.0, lambda *_a, **_p: self._count("changes"), lambda *_a: self._count("pictures"))
        self.m.start()

    def _count(self, what):
        with self.more:
            setattr(self, what, getattr(self, what) + 1)
            self.more.notify_all()

    def until(self, what, seconds=5):
        with self.more:
            return self.more.wait_for(what, seconds)

    def end(self):
        self.m.end()
        self.m.join(5)
        assert not self.m.is_alive()


def test_one_picture_that_cannot_be_had_does_not_end_the_live_picture():
    """It ended the thread, and the phone kept its last picture until Khubin was started again."""
    def look(n):
        if n == 3:
            raise OSError("the X server gave no picture")
        return page(n)
    w = Watching(look)
    w.m.stream(True, 30)
    assert w.until(lambda: w.pictures > 5)
    w.end()


@pytest.mark.parametrize("fps", [0, 10, 30])
def test_a_change_is_noticed_while_a_phone_watches_too(fps):
    """The page changed between two judgements, but not in the last picture: then the drawings of the AI stayed on the screen."""
    w = Watching(lambda n: page(0 if n < 3 else 977))
    if fps:
        w.m.stream(True, fps)
    w.m.changes(True)
    assert w.until(lambda: w.changes)
    time.sleep(0.6)
    w.end()
    assert w.changes == 1


def test_a_mistake_of_ours_is_not_taken_for_a_wrong_request_without_a_word(capsys):
    """Every TypeError counted as one, so that a mistake deep in the driver left no trace in the log."""
    def deep(picture=None):
        return picture[0]
    try:
        deep()
    except TypeError as e:
        code, _ = service._reason(e)
    assert code == "bad" and "in deep" in capsys.readouterr().err
