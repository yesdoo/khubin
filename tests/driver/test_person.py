"""What counts as the person, and what follows from it. First as a Watch tells it, then with somebody at the pretend desk."""
import threading
import time

import pytest

from khubin.driver import person as module
from khubin.driver.keys import parse
from khubin.driver.own import Own
from khubin.driver.person import Person, wait_for_modifiers
from khubin.driver.stop import Refused, Stop

from .pretend import SLOW, Desk, code_of

ESC, SUPER, CTRL, A = (code_of(k) for k in ("Escape", "Super_L", "Control_L", "a"))


class Told(list):
    """What the person did, and whether the hands of the AI had been stopped by then."""

    def __init__(self, desk: Desk):
        self.desk, self.stop, self.own = desk, Stop(), Own()
        self.person = Person(desk.system.Screen(), self.stop, self.own, 2.0, lambda event, **p: self.append((event, p.get("kind", ""), self.stop.ended_by_person)))

    def key(self, code, kind="", **more):
        for pressed in (True, False):
            self.person.key(code, pressed, kind, **more)


@pytest.fixture
def told(desk):
    return Told(desk)


TAKEN = lambda kind: ("takeover", kind, True)


# ------------------------------------------------------------------ the mouse


def test_a_hand_takes_the_mouse_and_a_tremor_does_not(told):
    told.person.arm(True)
    for _ in range(5):
        told.person.moved(2)
        time.sleep(0.09)                                            # 12 px would be a hand, but not over half a second
    assert told == []
    for _ in range(4):
        told.person.moved(4)
    assert told == [TAKEN("move")] and not told.person.armed


def test_the_hands_of_the_ai_stop_first_and_then_it_is_told(told):
    """Whoever is told may take its time."""
    told.person.arm(True)
    told.person.button(1, 5, 5)
    assert told == [TAKEN("button")]
    with pytest.raises(Refused) as e:
        told.stop.check(0)
    assert e.value.code == "person"


def test_while_the_ai_thinks_only_clicks_keys_and_the_wheel_count(told):
    told.person.arm(True, moves=False)
    told.person.moved(500)
    assert told == [] and told.person.moved_at > 0
    told.person.wheel()
    assert told == [TAKEN("scroll")]


@pytest.mark.parametrize("does,kind", [(lambda p: p.moved(100), "move"), (lambda p: p.button(3, 5, 5), "button"), (lambda p: p.wheel(), "scroll"), (lambda p: p.touched(), "button"),
                                       (lambda p: p.key(A, True), "key")])
def test_nobody_hears_of_it_while_nothing_is_armed(told, does, kind):
    does(told.person)
    assert told == []
    told.person.arm(True)
    does(told.person)
    assert told == [TAKEN(kind)]


def test_after_a_takeover_the_hand_is_told_of_but_not_all_the_time(told):
    told.person.arm(True)
    began = time.monotonic()
    for _ in range(50):
        told.person.moved(20)
        time.sleep(0.01)
    assert 2 <= [t[0] for t in told].count("person") <= 5 * max(1, 2 * (time.monotonic() - began)) and [t[0] for t in told].count("takeover") == 1
    del told[:]
    for _ in range(4):
        told.person.wheel()                                         # every turn of the wheel, click and key
    assert [t[:2] for t in told] == [("person", "scroll")] * 4
    told.stop.newer(1)
    told.person.arm(True)
    del told[:]
    told.person.moved(1)
    assert told == []


def test_an_arm_that_has_crossed_the_takeover_changes_nothing(told):
    told.person.arm(True)
    told.person.moved(100)
    told.person.arm(True)                                           # sent before the core had heard of it
    del told[:]
    told.person.wheel()
    assert told == [("person", "scroll", True)]


def test_a_click_is_reported_when_somebody_teaches(desk, told):
    clicks = []
    told.person._tell = lambda event, **p: clicks.append((event, p))
    told.person.button(1, 30, 40)
    told.person.clicks = True
    bar = desk.our_bar()
    told.own.set([bar.id], [bar.id], 0)
    told.person.button(1, 30, 40)
    told.person.button(1, 500, 40)                                  # in our own bar
    assert clicks == [("person_click", {"x": 30, "y": 40, "button": 1})]


# ------------------------------------------------------------------ keys


def test_a_key_is_a_takeover_but_not_the_beginning_of_a_shortcut(told):
    told.person.arm(True)
    for code in (CTRL, code_of("Shift_L"), code_of("Alt_L")):
        told.key(code, "modifier")
    assert told == [] and time.monotonic() - told.person.modifier_at < 1
    told.key(A)
    assert told == [TAKEN("key")]


def test_super_by_itself_opens_the_overview(told):
    told.person.arm(True)
    told.person.key(SUPER, True, "super")
    assert told == []
    told.person.key(SUPER, False, "super")
    assert told == [TAKEN("key")]


@pytest.mark.parametrize("then", ["key", "button"])
def test_but_not_together_with_something_else(told, then):
    """The first is a shortcut of the system or ours, the second moves a window. Both are the person, but not when the Super key goes up."""
    told.person.key(SUPER, True, "super")
    told.key(A) if then == "key" else told.person.button(1, 5, 5)
    told.person.arm(True)
    told.person.key(SUPER, False, "super")
    assert told == []


def test_the_command_key_of_a_mac_opens_nothing_by_itself(told):
    told.person.arm(True)
    told.key(SUPER, "modifier")
    assert told == []


def test_a_modifier_that_is_held_was_pressed_only_once(told, monkeypatch):
    told.person.key(CTRL, True, "modifier")
    first = told.person.modifier_at
    time.sleep(0.02)
    told.person.key(CTRL, True, "modifier")
    assert told.person.modifier_at == first


def test_esc_twice_stops_even_when_nothing_is_armed(told, monkeypatch):
    told.key(ESC, "escape")
    told.key(ESC, "escape")
    assert told == [("esc2", "", True)]
    del told[:]
    told.key(ESC, "escape")                                         # a third one begins anew
    assert told == []
    told.key(A)
    told.key(ESC, "escape")                                         # something else in between
    assert told == []
    monkeypatch.setattr(module, "TWICE", 0.02)
    time.sleep(0.05)
    told.key(ESC, "escape")
    assert told == []


def test_esc_that_is_held_down_is_one(told):
    for _ in range(6):
        told.person.key(ESC, True, "escape")
    assert told == []


@pytest.mark.parametrize("alone", [False, True], ids=["the system asks us", "the system knows"])
def test_our_shortcut_is_no_takeover(told, alone):
    told.person.arm(True)
    told.person.key(SUPER, True, "super")
    if alone:
        told.person.shortcut()
    else:
        for _ in range(3):                                          # held a little too long
            told.person.key(A, True, "", lambda: told.person.held == {SUPER, A})
            told.stop.newer(told.stop.generation)
        told.person.key(A, False)
    told.person.key(SUPER, False, "super")
    assert [t[0] for t in told][:1] == ["hotkey"] and [t[0] for t in told].count("hotkey") == 1
    if alone:
        assert len(told) == 1


def test_releases_that_got_lost_do_not_spoil_everything(told):
    """A remote desktop swallows some of them."""
    for code in range(2000, 2013):
        told.person.key(code, True)
    assert told.person.held == {2012}


def test_keys_are_counted_for_the_window_that_got_them(desk, told):
    page, bar = desk.open("Page"), desk.our_bar()
    told.own.set([bar.id], [bar.id], 0)
    for _ in range(3):
        told.key(A)
    told.key(CTRL, "modifier")
    told.person.button(2, 400, 600)                                 # the middle button pastes
    desk.keys_at = bar.id
    told.key(A)
    assert told.person.typed == {page.id: 4}
    for n in range(200):
        told.person._has_typed(1000 + n)
    assert len(told.person.typed) == 100 and page.id not in told.person.typed and 1199 in told.person.typed


# ------------------------------------------------------------------ our own bar


@pytest.mark.parametrize("does", [lambda p: p.moved(500), lambda p: p.button(1, 500, 40), lambda p: p.wheel(), lambda p: p.key(A, True)])
def test_what_they_do_in_our_bar_is_theirs_and_no_takeover(desk, told, does):
    desk.open("Page")
    bar = desk.our_bar()
    told.own.set([bar.id], [bar.id], 0)
    desk.pointer, desk.keys_at = (500, 40), bar.id
    told.person.arm(True)
    does(told.person)
    assert told == []


def test_the_enter_that_has_sent_the_request_is_no_takeover_when_we_hear_of_it_late(told):
    """The process of the watch is behind, and by then the bar has given the keyboard back."""
    p, before = told.person, time.monotonic()
    p.arm(True)
    p.at = before
    p.key(A, True)
    assert told == [] and p.armed
    p.arm(True)                                         # again and again within a request: what they do meanwhile counts
    time.sleep(0.02)
    p.at = time.monotonic()
    p.arm(True)
    p.key(A, True)
    assert told == [TAKEN("key")]


def test_the_program_that_had_the_keyboard_before_is_remembered(desk, told):
    page, bar = desk.open("Page"), desk.our_bar()
    told.own.set([bar.id], [bar.id], 0)
    for window in (page.id, bar.id, 0):
        told.person.turned_to(window)
    assert told.own.last_front == page.id


# ------------------------------------------------------------------ waiting for their Ctrl


@pytest.mark.parametrize("pressed_ago,held_for,waits,free", [(None, 0.1, 0.1, True), (None, 9, 0.25, False), (0.0, 0.6, 0.6, True), (1.9, 9, 0.25, False)])
def test_a_modifier_that_somebody_holds_gets_a_moment(pressed_ago, held_for, waits, free):
    """0.25 s when it has been down for a while, up to 2 s when they have just pressed it."""
    begun = time.monotonic()
    pressed_at = float("-inf") if pressed_ago is None else begun - pressed_ago
    assert wait_for_modifiers(lambda: time.monotonic() - begun < held_for, lambda: pressed_at, Stop(), 0) is free
    assert waits - 0.01 <= time.monotonic() - begun < waits + 0.3 * SLOW


def test_but_a_stop_ends_that_too():
    stop = Stop()
    threading.Timer(0.1, stop.newer, [1]).start()
    with pytest.raises(Refused):
        wait_for_modifiers(lambda: True, time.monotonic, stop, 0)


# ------------------------------------------------------------------ the whole way, from the hand to the stop


@pytest.fixture(params=[False, True], ids=["asks for the shortcut", "tells the shortcut"])
def watched(request):
    desk = Desk(tells_shortcut=request.param)
    told = Told(desk)
    told.layouts = []
    told.watch = desk.system.Watch(told.person, told.own, lambda: told.layouts.append(1))
    told.watch.start()
    yield told
    told.watch.end()
    told.watch.join(5)
    assert not told.watch.is_alive()


def test_what_we_send_ourselves_is_not_the_person(watched):
    desk = watched.desk
    desk.open("Page")
    screen = desk.system.Screen()
    hand, keyboard = desk.system.Hand(screen), desk.system.Keyboard(screen, watched.stop, lambda: 0.0)
    watched.person.arm(True)
    for x in range(100, 900, 50):
        hand.to(x, 300)
    hand.button("left", True, (400, 300))
    hand.button("left", False)
    hand.wheel("down", 3)
    keyboard.type("words of the AI", "fast", 0, 1, lambda: None)
    for _ in range(3):
        keyboard.press(parse("escape")[0], 0)
    watched.watch.settled()
    assert watched == []


def test_from_the_hand_on_the_mouse_to_the_stopped_ai_in_a_tenth_of_a_second(watched):
    watched.person.arm(True)
    for _ in range(5):
        ended = []

        def wait():
            try:
                watched.stop.wait(5, watched.stop.generation)
            except Refused:
                ended.append(time.monotonic())
        waiting = threading.Thread(target=wait)
        waiting.start()
        time.sleep(0.05)
        t = time.monotonic()
        watched.desk.person.moves(40)
        waiting.join()
        assert ended[0] - t < 0.1 * SLOW
        watched.stop.newer(watched.stop.generation + 1)
        watched.person.arm(True)


def test_the_shortcut_calls_our_bar_and_reaches_no_program(watched):
    page = watched.desk.open("Page")
    assert watched.watch.set_hotkey(parse("super+j")[0]) == "" and watched.watch.set_hotkey(parse("j")[0]) == "bad"
    watched.desk.taken.add(parse("super+l")[0])
    assert watched.watch.set_hotkey(parse("super+l")[0]) == "taken"
    watched.person.arm(True)
    for _ in range(3):
        watched.desk.person.presses("Super_L", "j")
    watched.watch.settled()
    assert [t[0] for t in watched] == ["hotkey"] * 3 and page.typed == "" and page.strokes == []


def test_they_type_into_a_program(watched):
    page = watched.desk.open("Page")
    watched.person.arm(True)
    watched.desk.person.presses("h")
    watched.desk.person.presses("i")
    watched.watch.settled()
    assert page.typed == "hi" and watched[0] == TAKEN("key") and watched.person.typed == {page.id: 2}
