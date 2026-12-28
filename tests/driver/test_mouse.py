"""How the mouse travels, clicks, drags and scrolls, on the desktop of pretend.py."""
import contextlib
import threading
import time

import pytest

from khubin.driver.mouse import BETWEEN, HOLD, Mouse
from khubin.driver.own import Own
from khubin.driver.stop import Refused, Stop

from .pretend import BESIDE, RETINA, SLOW, Desk, until


class Rig:
    def __init__(self, desk: Desk):
        here = desk.system
        self.desk, self.stop, self.own = desk, Stop(), Own()
        self.screen = here.Screen()
        self.keyboard = here.Keyboard(self.screen, self.stop, lambda: 0.0)
        self.mouse = Mouse(self.screen, here.Hand(self.screen), self.stop, self.keyboard, self.own)

    def did(self, *kinds):
        return [d for d in self.desk.hand_did if d[0] in kinds]


@pytest.fixture
def rig(desk):
    return Rig(desk)


def test_to_what_is_to_be_pressed_it_goes_in_one_step(rig):
    """On its way it would open what it passes."""
    page = rig.desk.open("Page")
    page.add("Go", 300, 200)
    rig.mouse.click(*page.middle("Go"), "left", 1, [], "normal", 0)
    assert rig.desk.hand_did == [("to", *page.middle("Go")), ("down", "left", page.middle("Go"), 1), ("up", "left", page.middle("Go"), 1)]
    assert page.clicks == [("Go", "left", 1)]


def test_a_slow_hand_travels(rig):
    rig.mouse.go(100, 100, "slow", 0)
    way = [d[1:] for d in rig.did("to")]
    assert len(way) > 15 and way[-1] == (100, 100) and all(a[0] >= b[0] for a, b in zip(way, way[1:]))


def test_where_it_is_already_the_program_below_is_told_all_the_same(rig):
    at = rig.screen.pointer()
    rig.mouse.move(at.x, at.y, "normal", 0)
    assert rig.desk.hand_did == [("to", at.x, at.y)]


@pytest.mark.parametrize("button,times", [("left", 2), ("left", 3), ("right", 1), ("middle", 1)])
def test_kinds_of_clicks(rig, button, times):
    page = rig.desk.open("Page")
    t = time.monotonic()
    rig.mouse.click(400, 400, button, times, [], "fast", 0)
    assert [(d[0], d[1], d[3]) for d in rig.did("down", "up")] == [(what, button, n) for n in range(1, times + 1) for what in ("down", "up")]
    assert page.clicks == [("", button, n) for n in range(1, times + 1)] and time.monotonic() - t > times * HOLD + (times - 1) * BETWEEN


def test_with_a_key_held(rig):
    held = []
    page = rig.desk.open("Page")
    page.add("Link", 40, 40, does=lambda: held.append(list(rig.desk.held)))
    rig.mouse.click(*page.middle("Link"), "left", 1, ["Control_L", "Shift_L"], "normal", 0)
    assert held == [["Control_L", "Shift_L"]] and rig.desk.held == []


def test_a_key_that_the_person_holds_is_waited_for_and_then_let_go_of(rig):
    """A remote desktop has left it hanging: the click would open a new tab."""
    page, seen = rig.desk.open("Page"), []
    page.add("Link", 40, 40, does=lambda: seen.append(list(rig.desk.held)))
    rig.desk.person.holds("Control_L")
    rig.mouse.click(*page.middle("Link"), "left", 1, [], "normal", 0)
    assert seen == [[]]


def test_the_last_look_can_still_prevent_it(rig):
    def sure():
        assert rig.did("to") and not rig.did("down")
        raise Refused("stale")
    with pytest.raises(Refused):
        rig.mouse.click(400, 400, "left", 1, [], "normal", 0, sure)
    assert not rig.did("down")


def test_through_our_own_bar_to_the_program_below(rig):
    page, bar = rig.desk.open("Page"), rig.desk.our_bar((200, 80, 400, 200))
    page.add("Under", 120, 30)
    rig.own.set([bar.id], [bar.id], 0)
    x, y = page.middle("Under")
    assert rig.screen.top_at(x, y) == bar.id
    rig.mouse.click(x, y, "left", 1, [], "normal", 0)
    assert page.clicks == [("Under", "left", 1)] and bar.clicks == [] and not bar.passes


def test_it_belongs_to_the_place_that_was_asked_for_whoever_pushes_the_mouse(rig):
    """The hand of the person moves in the last moment before the button goes down."""
    page = rig.desk.open("Page")
    page.add("Follow", 40, 40)
    page.add("Delete", 300, 200)
    rig.mouse.click(*page.middle("Follow"), "left", 1, [], "normal", 0, lambda: rig.desk.person.goes(100 + 320, 60 + 210))
    assert page.clicks == [("Follow", "left", 1)]


def test_drag_begins_small_waits_until_the_thing_moves_and_ends_where_it_should(rig):
    page, waited = rig.desk.open("Page"), []

    def still():
        assert rig.did("down")
        return waited.append
    rig.mouse.drag(300, 300, 700, 500, "normal", 0, still)
    did = rig.desk.hand_did
    down, up = did.index(("down", "left", (300, 300), 1)), did.index(("up", "left", None, 1))
    way = [d[1:] for d in did[down + 1:up]]
    assert waited == [1.0] and way[0] != (700, 500) and (698, 500) in way and way[-1] == (700, 500) and page.clicks
    first = [w for w in way if abs(w[0] - 300) + abs(w[1] - 300) <= 40]
    assert len(first) >= 2, "a program begins to drag only after some movement"
    assert rig.screen.pointer() == (700, 500) and not rig.desk.down


@pytest.mark.parametrize("speed,notches,pieces", [("slow", 3, [1, 1, 1]), ("normal", 7, [3, 3, 1]), ("fast", 10, [8, 2])])
def test_the_wheel_turns_a_few_notches_at_a_time(rig, speed, notches, pieces):
    page = rig.desk.open("Page")
    rig.mouse.scroll("down", notches, speed, 0)
    assert [d[2] for d in rig.did("wheel")] == pieces and page.wheel == ["down"] * notches


@pytest.mark.parametrize("what", ["drag", "travel", "scroll", "click"])
def test_a_stop_takes_hold_at_once_and_leaves_nothing_pressed(rig, what):
    rig.desk.open("Page")
    do = {"drag": lambda: rig.mouse.drag(300, 300, 900, 700, "slow", 0, lambda: lambda s: rig.stop.wait(s, 0)), "travel": lambda: rig.mouse.move(10, 10, "slow", 0),
          "scroll": lambda: rig.mouse.scroll("down", 400, "slow", 0), "click": lambda: rig.mouse.click(300, 300, "left", 90, [], "normal", 0)}[what]
    ended = []

    def later():
        until(lambda: len(rig.desk.hand_did) >= 4)              # in the middle of it. After 0.2 s a slow computer had finished before it noticed
        ended.append(time.monotonic())
        rig.stop.newer(1)
    threading.Thread(target=later, daemon=True).start()
    with pytest.raises(Refused) as e:
        do()
    assert e.value.code == "cancelled" and time.monotonic() - ended[0] < 0.15 * SLOW and not rig.desk.down
    n = len(rig.desk.hand_did)
    time.sleep(0.1)
    assert len(rig.desk.hand_did) == n


def test_a_press_becomes_a_whole_click_even_when_somebody_stops_us_in_the_middle(rig):
    page = rig.desk.open("Page")
    page.add("Go", 40, 40, does=lambda: rig.stop.newer(1))
    rig.mouse.click(*page.middle("Go"), "left", 1, [], "normal", 0)
    assert [d[0] for d in rig.did("down", "up")] == ["down", "up"]


def test_release(rig):
    with contextlib.suppress(Refused):
        rig.mouse._button("left", True)
    rig.mouse.release()
    assert not rig.desk.down
    rig.mouse.release()
    assert len(rig.did("up")) == 1


def test_on_a_monitor_that_begins_below_zero_and_on_one_with_two_pixels_to_a_point():
    desk = Desk(RETINA, BESIDE)
    main, side = desk.open("Main"), desk.open("Side", rect=(50, 50, 400, 300), monitor=1)
    for w in (main, side):
        w.add("Go", 100, 100)
        rig = Rig(desk)
        rig.screen.use(desk.monitors[w.monitor])
        rig.mouse.click(*w.middle("Go"), "left", 1, [], "normal", 0)
        assert w.clicks == [("Go", "left", 1)] and rig.screen.pointer() == w.middle("Go")
    assert desk.pointer[0] < 0
