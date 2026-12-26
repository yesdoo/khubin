"""The stream of pictures on a Mac, on the stand-in of standin.py."""
import time

import numpy as np
import pytest

from khubin.driver.system import Monitor, NotAllowed

from . import standin
from .test_hands import window

RED, BLUE = 0xFFFF0000, 0xFF0000FF


@pytest.fixture(scope="module")
def m():
    with standin.macos() as modules:
        yield modules


@pytest.fixture
def now(monkeypatch):
    """A clock that can be put forward."""
    ahead, real = [0.0], time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: real() + ahead[0])
    return lambda seconds: ahead.__setitem__(0, ahead[0] + seconds)


@pytest.fixture
def cam(m, now, monkeypatch):
    standin.S.__init__()
    standin.P.__init__()
    standin.S.windows = [window(3, 10, "Inbox"), window(40, 90, "")]
    monkeypatch.setattr(m.windows, "AS_IT_IS", 0)
    monkeypatch.setattr(m.camera, "_rests", lambda: None)
    monkeypatch.setattr(m.camera.rights, "version", lambda: (26, 0))
    m.may = {"screen": True, "control": True}
    monkeypatch.setattr(m.camera.rights, "allowed", lambda: m.may)
    c = m.camera.Camera(False)
    c.monitor = m.camera.monitors.monitors()[0]
    return c


def test_the_picture_is_what_is_there(cam):
    standin.P.paint(RED)
    p = cam.picture()
    assert p.shape == (60, 100) and (p == RED).all(), "the longer rows do not show"
    standin.P.paint(BLUE)
    assert (cam.picture() == BLUE).all() and (p == RED).all(), "whoever holds a picture keeps it"
    assert standin.P.opened == 1
    with pytest.raises(ValueError):
        p[0, 0] = 1


def test_our_own_windows_are_left_out(cam, now):
    cam.picture()
    assert standin.P.streams[0].shown.without == {90}
    standin.S.windows.append(window(41, 91, ""))        # our ui has ended and comes anew
    now(1)
    cam.picture()
    assert standin.P.streams[0].shown.without == {90, 91} and standin.P.opened == 1


def test_for_the_phone_they_are_there(m, cam):
    phone = m.camera.Camera(True)
    phone.monitor = cam.monitor
    phone.picture()
    assert standin.P.streams[0].shown.without == set()


def test_another_resolution(m, cam, now):
    cam.picture()
    standin.P.size = (80, 50)
    standin.P.shows = np.full((50, 80), BLUE, np.uint32)
    now(1)
    assert cam.picture().shape == (50, 80) and len(standin.P.streams) == 1


def test_it_closes_when_nobody_looks(cam, now):
    cam.picture()
    cam.rest()
    assert standin.P.streams
    now(10)
    cam.rest()
    assert not standin.P.streams
    cam.picture()
    assert standin.P.streams


def test_not_allowed(m, cam):
    m.may = {"screen": False, "control": True}
    with pytest.raises(NotAllowed) as e:
        cam.picture()
    assert e.value.what == "screen" and not standin.P.opened


def test_while_macos_asks_nothing_is_started(m, cam, now, monkeypatch):
    """The stream has been started, no picture comes, and every new one could put one more question on the screen."""
    asks = [True]
    monkeypatch.setattr(m.camera.rights, "question_is_open", lambda: asks[0])
    monkeypatch.setattr(m.camera, "FIRST", 0.02)
    standin.P.silent = True
    for _ in range(3):
        with pytest.raises(NotAllowed):
            cam.picture()
        now(100)
    assert standin.P.opened == 1
    standin.P.silent = False
    standin.P.paint(RED)
    assert (cam.picture() == RED).all() and standin.P.opened == 1


def test_a_question_about_something_else_can_be_seen(m, cam, monkeypatch):
    monkeypatch.setattr(m.camera.rights, "question_is_open", lambda: True)
    assert cam.picture().shape == (60, 100)


def test_who_ends_it_in_the_menu_bar_has_ended_it(cam, now):
    cam.picture()
    standin.P.streams[0].out.stream_didStopWithError_(None, standin.Error(-3817))
    for _ in range(3):
        with pytest.raises(OSError):
            cam.picture()
    assert standin.P.opened == 1
    now(10)                                             # they have asked for something new
    cam.picture()


def test_a_no_of_a_moment(cam):
    """macOS has been seen to refuse a stream although it is allowed, while another program takes pictures."""
    standin.P.refuses = standin.Error(-3801)
    now, real = [0], standin.Stream.startCaptureWithCompletionHandler_

    def soon_yes(self, answered):
        now[0] += 1
        if now[0] == 2:
            standin.P.refuses = None
        real(self, answered)
    standin.Stream.startCaptureWithCompletionHandler_ = soon_yes
    try:
        assert cam.picture().shape == (60, 100)
    finally:
        standin.Stream.startCaptureWithCompletionHandler_ = real


def test_a_no_that_stays(cam):
    standin.P.refuses = standin.Error(-3801)
    with pytest.raises(NotAllowed):
        cam.picture()
    assert standin.P.opened == 4


def test_a_stream_that_has_fallen_silent(cam, now):
    cam.picture()
    standin.P.silent = True
    now(30)
    assert (cam.picture() == 0).all() and standin.P.opened == 1, "a still screen is no dead stream"
    standin.P.paint(RED)
    now(30)
    standin.P.silent = False
    assert (cam.picture() == RED).all() and standin.P.opened == 2


def test_on_macos_15_whoever_only_looks_sees_it_too(m, cam, now, monkeypatch):
    monkeypatch.setattr(m.camera.rights, "version", lambda: (15, 8, 3))
    cam.picture()
    standin.P.silent = True
    standin.P.paint(RED)
    now(1.5)
    assert (cam.picture() == RED).all()


def test_a_change_that_the_stream_leaves_out(cam):
    cam.picture()
    standin.P.silent = True
    standin.P.paint(RED)
    assert (cam.picture() == 0).all()
    cam.catch_up()
    assert (cam.picture() == RED).all() and (cam.picture() == RED).all()
    standin.P.silent = False
    standin.P.paint(BLUE)
    assert (cam.picture() == BLUE).all(), "the stream goes on"


def test_the_picture_with_our_drawings(cam):
    cam.picture()
    standin.P.shows[10:20, 10:20] = BLUE
    assert (cam.with_window(40)[10:20, 10:20] == BLUE).all()


def test_a_monitor_is_what_the_mode_says(m):
    standin.P.size = (100, 60)
    assert m.camera.monitors.monitors() == [Monitor(0, 0, 0, 100, 60, 1.0, 1.0)]
