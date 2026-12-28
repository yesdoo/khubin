"""Our own windows: neither clicked nor typed into, and out of the way when something below them is meant."""
import threading
import time

import numpy as np
import pytest

from khubin.driver.own import Aside, Own, Unseen
from khubin.driver.stop import Refused

from .pretend import SLOW


@pytest.fixture
def own():
    return Own()


def ours(own, *bars, settings=(), glass=None):
    own.set([w.id for w in (*bars, *settings, *([glass] if glass else []))], [w.id for w in bars], glass.id if glass else 0)


@pytest.mark.parametrize("framed", [False, True], ids=["as it is", "in a frame of the system"])
def test_the_settings_are_for_the_person_only_but_not_what_floats(desk, own, framed):
    settings = desk.open("Settings of Khubin", "Khubin", (300, 200, 200, 100))
    settings.framed = framed
    bar, glass = desk.our_bar(), desk.our_glass()
    ours(own, bar, settings=[settings], glass=glass)
    screen = desk.system.Screen()
    assert own.is_at(screen, 700, 500) and not own.is_at(screen, 500, 40) and not own.is_at(screen, 60, 900)
    above = desk.open("Something in front", rect=(300, 200, 100, 100))
    assert not own.is_at(screen, 700, 500) and own.is_at(screen, 900, 500), above.title


def test_nobody_looks_for_our_windows_when_there_are_none(desk, own):
    desk.open("Page")
    assert not own.is_at(desk.system.Screen(), 700, 500) and not own.have_keyboard(desk.system.Screen())


def test_the_program_in_front_is_the_one_behind_ours(desk, own):
    first, last, bar = desk.open("First"), desk.open("Last"), desk.our_bar()
    ours(own, bar)
    screen = desk.system.Screen()
    assert own.front(screen) == last.id
    desk.keys_at, own.last_front = bar.id, first.id                 # they came from there, although another one lies above it
    assert own.front(screen) == first.id
    first.change(minimised=True)
    assert own.front(screen) == last.id
    last.change(elsewhere=True)
    assert own.front(screen) == 0


def test_giving_the_keyboard_back(desk, own):
    page, bar = desk.open("Page"), desk.our_bar()
    ours(own, bar)
    screen = desk.system.Screen()
    desk.keys_at, own.last_front = bar.id, page.id
    own.give_back(screen)
    assert desk.keys_at == page.id
    desk.keys_at = 0                                                # a menu of the system: that is none of our business
    own.give_back(screen)
    assert desk.keys_at == 0


def test_the_truth_about_the_keyboard_and_not_what_the_system_says(desk, own):
    page, bar = desk.open("Page"), desk.our_bar()
    ours(own, bar)
    desk.keys_at, desk.says_active = bar.id, page.id
    assert own.have_keyboard(desk.system.Screen())


def test_a_click_goes_through_all_of_ours_that_lie_there_and_only_for_the_moment(desk, own):
    page, low, high = desk.open("Page"), desk.our_bar((200, 80, 400, 200)), desk.our_bar((200, 80, 300, 200), (0, 0, 300, 44))
    ours(own, low, high)
    screen = desk.system.Screen()
    assert screen.top_at(500, 200) == high.id
    with own.aside(screen, 500, 200):
        assert screen.top_at(500, 200) == page.id
    assert screen.top_at(500, 200) == high.id and screen.top_at(1150, 200) == low.id
    with own.aside(screen, 500, 700):                               # nothing of ours is there
        assert not low.passes and not high.passes
    with pytest.raises(ZeroDivisionError), own.aside(screen, 500, 200):
        raise ZeroDivisionError
    assert screen.top_at(500, 200) == high.id


def test_what_lies_below_ours_comes_forward_before_the_click(desk, own):
    behind, front, bar = desk.open("Behind"), desk.open("Front", rect=(500, 60, 300, 300)), desk.our_bar((200, 80, 200, 200), (0, 0, 200, 44))
    ours(own, bar)
    screen = desk.system.Screen()
    own.bring_forward(screen, 1100, 200)                            # not below ours: the click itself will do it
    assert desk.keys_at == front.id
    own.bring_forward(screen, 500, 200)
    assert desk.keys_at == behind.id and [w.title for w in desk.wins][:2] == ["bar", "Behind"]


def test_where_our_bar_can_be_seen(desk, own):
    bar, hidden = desk.our_bar((200, 10, 400, 200), (0, 0, 400, 44)), desk.our_bar()
    hidden.change(minimised=True)
    ours(own, bar, hidden)
    assert own.shapes(desk.system.Screen()) == [(400, 20, 800, 88)]


def test_a_system_whose_pictures_are_without_us():
    s = Unseen()
    assert s.without(None, None, 2.0) == [] and s.without_drawings(None, None, None, None) is None and s.programs(None, None) is None and s.shape(5) == []
    hidden = s.hidden(None, (10, 10, 301, 77))
    assert hidden.shape == (39, 151) and hidden.dtype == np.bool_ and not hidden.any() and s.sees_us is False


# ------------------------------------------------------------------ when only our own ui may do it


def test_our_ui_is_asked_and_waited_for():
    told = []

    def tell(event, **p):
        told.append((event, p))
        threading.Timer(0.1, aside.done, [p["n"]]).start()
    aside = Aside(tell)
    for on in (True, False):
        t = time.monotonic()
        aside(on)
        assert 0.05 < time.monotonic() - t < 0.45 * SLOW
    assert told == [("aside", {"n": 1, "on": True}), ("aside", {"n": 2, "on": False})]


def test_without_an_answer_nothing_is_pressed():
    """The click would go into our own bar. And a ui that is only slow must not let the mouse through for good."""
    told = []
    aside = Aside(lambda event, **p: told.append((p["n"], p["on"])))
    with pytest.raises(Refused) as e:
        aside(True)
    assert e.value.code == "own_window" and told == [(1, True), (2, False)]
    aside(False)                                                    # that they come back is not worth a refusal
    aside.done(1)                                                   # too late, and about something else
    with pytest.raises(Refused):
        aside(True)
