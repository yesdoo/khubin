"""Waiting until the screen has reacted and come to rest, on the desktop of pretend.py."""
import math
import threading
import time

import numpy as np
import pytest

from khubin.driver.own import Own
from khubin.driver.settle import Settler
from khubin.driver.stop import Refused, Stop

from .pretend import ALONE, BESIDE, RETINA, SLOW, Desk


class Rig:
    def __init__(self, desk: Desk):
        self.desk, self.stop, self.own = desk, Stop(), Own()
        self.screen = desk.system.Screen()
        self.s = Settler(self.screen, self.stop, self.own, 2.0, desk.system.cpu_seconds)

    def after(self, does=lambda: None, what="click", final=True, **more):
        """A step that has these effects. Returns the answer and how many seconds it took."""
        self.s.about_to()
        does()
        self.s.done()
        t = time.monotonic()
        return self.s.wait(what, final, 0, **more), time.monotonic() - t


@pytest.fixture
def rig(desk):
    r = Rig(desk)
    r.page = desk.open("Page")
    r.page.add("Button", 20, 20)
    return r


def test_a_step_that_does_nothing_is_over_soon(rig):
    r, t = rig.after()
    assert r["settled"] and not r["changed"] and 0.3 < t < 0.8 * SLOW and abs(r["ms"] - 1000 * t) < 50 * SLOW
    r, t = rig.after(final=False)
    assert r["settled"] and t < 0.35 * SLOW


def test_a_step_that_does_something_too(rig):
    r, t = rig.after(lambda: rig.page.add("Sent", 40, 100))
    assert r["settled"] and r["changed"] and t < 0.8 * SLOW


def test_what_comes_late_and_bit_by_bit_is_waited_for(rig):
    def fill():
        for i in range(8):
            rig.desk.later(0.15 + 0.12 * i, lambda i=i: rig.page.add(f"line {i} of a list", 40, 60 + 30 * i))
    r, t = rig.after(fill)
    assert r["settled"] and r["changed"] and t > 0.95 and len(rig.page.parts) == 9


def spinner(rig, seconds):
    began = time.monotonic()
    rig.page.add("o", 500, 40, moves=lambda now: (500 + 6 * math.sin(40 * now), 40 + 6 * math.cos(40 * now)))
    rig.desk.later(seconds, lambda: (rig.page.remove("o"), rig.page.add("The answer", 40, 120)))
    return began


def test_a_small_thing_that_begins_to_turn_means_wait(rig):
    r, t = rig.after(lambda: spinner(rig, 1.6))
    assert r["settled"] and t > 1.5 and rig.page.part("The answer")


def test_and_the_next_time_in_the_same_place_too(rig):
    """It has just been there and gone when the answer came. That is no lamp: the second click on a slow page was not waited for."""
    for n in range(3):
        r, t = rig.after(lambda: spinner(rig, 1.6))
        assert r["settled"] and t > 1.5 and rig.page.part("The answer"), n
        rig.page.remove("The answer")
        time.sleep(1)


def test_a_lamp_that_blinks_all_the_time_does_not(rig, monkeypatch):
    """It has changed at every look. With a rhythm of its own it falls into step with the looks of a slow computer, 60 ms apart on GitHub's Macs, and then
    nobody could see that it blinks."""
    lamp, look = rig.page.add("live", 500, 40), rig.screen.grab

    def grab():
        rig.page.alter("live", paper=lamp.paper ^ 0x00FFFFFF)
        return look()
    monkeypatch.setattr(rig.screen, "grab", grab)
    rig.after()
    time.sleep(1.5)                                                 # the AI thinks, and nobody looks at the screen
    r, t = rig.after(lambda: rig.page.add("There it is", 40, 120))
    assert r["settled"] and r["changed"] and t < 1.6 * SLOW


def test_nor_on_a_computer_that_can_only_look_five_times_a_second(rig, monkeypatch):
    """Without a graphics card, or with much to do. Every click took the longest time there is, because of a lamp."""
    lamp, look = rig.page.add("live", 500, 40), rig.screen.grab

    def grab():
        until = time.monotonic() + 0.18
        while time.monotonic() < until:                             # not sleep: that takes up to twice as long on GitHub's Macs
            pass
        rig.page.alter("live", paper=lamp.paper ^ 0x00FFFFFF)
        return look()
    monkeypatch.setattr(rig.screen, "grab", grab)
    rig.after()
    r, t = rig.after(lambda: rig.page.add("There it is", 40, 120))
    assert r["settled"] and r["changed"] and t < 2.7


def game(window):
    """Large things that fly about all the time, now here and now there."""
    for n in (1, 2, 3):
        window.add("*" * 4, 0, 0, 90, 60, moves=lambda now, n=n: (250 + 240 * math.sin((1.3 + n / 3) * now + n), 150 + 140 * math.cos((1.1 + n / 7) * now)))


def test_a_game_is_not_waited_for_again_and_again(rig):
    """There is no moment of rest. Its squares are learned, and what is waited for once all the same ends after 3 s."""
    game(rig.page)
    times = sorted(rig.after()[1] for _ in range(5))
    assert times[-1] < 3.8 * SLOW and times[2] < 2.2 * SLOW, times               # mostly 1.0; it was 3 each time
    moving = np.argwhere(rig.s.moving)                              # not where one of them is by now: it flies on, and this thread may have had to wait
    assert len(moving) > 3 and all(rig.s.moves_at(60 * x + 30, 60 * y + 30) for y, x in moving) and not rig.s.moves_at(5, 5)


def test_a_caret_in_the_field_we_type_into_is_nothing(rig):
    rig.page.add("", 60, 200, 1, 20, paper=0xFF000000, blinks=0.5)
    r, t = rig.after(lambda: rig.desk.write("a"), "type")
    assert r["settled"] and t < 1.4 * SLOW


@pytest.mark.parametrize("after,final,longest", [("key", False, 0.4), ("type", False, 0.35), ("scroll", False, 0.45), ("enter", False, 0.8), ("scroll", True, 0.7)])
def test_every_kind_of_step_has_its_time(rig, after, final, longest):
    assert rig.after(what=after, final=final)[1] < longest * SLOW


def test_not_longer_than_somebody_wants_to_wait(rig):
    r, t = rig.after(lambda: rig.desk.later(3, lambda: rig.page.add("Late", 40, 100)), limit=0.1)
    assert not r["changed"] and t < 0.6 * SLOW


def test_whoever_asks_late_gets_a_quiet_screen_all_the_same(rig):
    """The AI has gone on writing for some seconds after its last step."""
    rig.s.about_to()
    rig.s.done()
    time.sleep(3.3)
    t = time.monotonic()
    assert rig.s.wait("click", True, 0)["settled"] and time.monotonic() - t < 1 * SLOW


def test_a_stop_ends_the_waiting(rig):
    threading.Timer(0.2, rig.stop.newer, [1]).start()
    t = time.monotonic()
    with pytest.raises(Refused) as e:
        rig.after(lambda: spinner(rig, 9))
    assert e.value.code == "cancelled" and time.monotonic() - t < 0.5 * SLOW


# ------------------------------------------------------------------ windows


def starts(rig, seconds, **window):
    def go():
        rig.s.due = "window"
        rig.desk.later(seconds, lambda: rig.desk.open("New", **window))
    return go


def test_a_program_that_starts_is_waited_for(rig):
    r, t = rig.after(starts(rig, 0.8), "open")
    assert r["settled"] and r["changed"] and 0.8 < t < 2.5 * SLOW and rig.desk.wins[0].title == "New" and rig.s.due == ""


def test_until_its_window_can_be_seen(rig):
    """The list of windows has it earlier, empty."""
    def go():
        rig.s.due = "window"
        rig.desk.later(0.3, lambda: rig.desk.open("New").change(drawn=False))
        rig.desk.later(1.2, lambda: rig.desk.wins[0].change(drawn=True))
    r, t = rig.after(go, "open")
    assert r["settled"] and t > 1.5


def test_and_as_long_as_it_is_still_at_work(rig):
    def go():
        rig.s.due = "window"
        w = rig.desk.open("New")
        rig.desk.busy[w.pid] = 0.9
        rig.desk.later(1.5, rig.desk.busy.clear)
    r, t = rig.after(go, "open")
    assert r["settled"] and 1.4 < t < 3.5 * SLOW


def test_one_that_comes_without_the_keyboard_is_given_it(rig):
    rig.after(starts(rig, 0.2, keys=False), "open")
    assert rig.desk.win(rig.desk.keys_at).title == "New"


def test_a_window_that_has_the_keyboard_before_it_is_on_the_screen(rig, monkeypatch):
    """The Explorer of Windows: it is active, and in no list of windows that can be seen."""
    there, real = [], {n: getattr(rig.screen, n) for n in ("clients", "is_shown")}

    def start():
        w = rig.desk.open("New")
        rig.desk.wins.remove(w)                                         # nothing of it is on the screen
        monkeypatch.setattr(rig.screen, "active", lambda: w.id)
        monkeypatch.setattr(rig.screen, "is_shown", lambda h: real["is_shown"](h) if h != w.id or there else False)
        rig.desk.later(1.0, lambda: (rig.desk.wins.insert(0, w), there.append(w)))
        rig.s.due = "window"
    r, t = rig.after(start, "open")
    assert r["settled"] and there and t > 1.2


def test_what_lies_behind_a_new_window_is_not_taken_for_it(rig, monkeypatch):
    """The Explorer of Windows 11 has its window half a second before it can be seen, and in its place one sees the browser behind it."""
    monkeypatch.setattr(rig.screen, "shows", lambda *_: True)           # Windows cannot tell
    rig.page.add("a line of the page", 60, 100)
    hidden = []

    def picture(real=type(rig.screen).grab):
        now = real(rig.screen)
        return hidden[0].copy() if hidden and not hidden[1:] else now

    def start():
        hidden.append(rig.screen.grab().copy())
        rig.desk.open("New", rect=(150, 100, 300, 200))
        rig.desk.later(1.0, lambda: hidden.append(None))
    monkeypatch.setattr(rig.screen, "grab", picture)
    r, t = rig.after(lambda: (start(), setattr(rig.s, "due", "window")), "open")
    assert r["settled"] and t > 1.2


def test_a_picture_that_only_says_that_a_program_is_starting_is_not_its_window(rig):
    def go():
        rig.s.due = "window"
        rig.desk.open("Welcome", kind="splash", keys=False)
        rig.desk.later(1.2, lambda: rig.desk.open("New"))
    r, t = rig.after(go, "open")
    assert t > 1.2 and rig.desk.wins[0].title == "New"


def test_a_window_that_has_the_keyboard_below_the_others_is_brought_forward(rig):
    """GNOME does that to Chrome: the AI's next picture showed the program that had been in front before."""
    bar = rig.desk.our_bar()
    rig.own.windows = {bar.id}
    rig.after(starts(rig, 0.2, front=False), "url")
    assert [w.title for w in rig.desk.wins] == ["bar", "New", "Page"]


def test_a_double_click_may_start_a_program_or_only_open_a_folder(rig):
    def perhaps(does):
        def go():
            rig.s.due = "perhaps"
            does()
        return go
    r, t = rig.after(perhaps(lambda: rig.desk.later(1.4, lambda: rig.desk.open("Report"))))
    assert t > 1.4 and rig.desk.wins[0].title == "Report"
    folder = rig.desk.wins[0]
    r, t = rig.after(perhaps(lambda: rig.desk.later(0.2, lambda: (folder.change(title="Customers"), folder.add("x", 40, 40)))))
    assert t < 1.5 * SLOW                                           # that there is little in it shows too little change, but the title tells
    r, t = rig.after(perhaps(lambda: None))
    assert 2.4 < t < 3.5 * SLOW


def test_a_window_whose_close_button_was_clicked_gets_time_to_go(rig):
    other = rig.desk.open("Other")

    def go():
        rig.s.closing(other.id)
        rig.desk.later(0.7, other.close)
    r, t = rig.after(go)
    assert 0.7 < t < 1.6 * SLOW and [w.title for w in rig.desk.wins] == ["Page"]


def test_a_key_that_closes_a_window_as_well(rig):
    other = rig.desk.open("Other")

    def go():
        rig.s.go = "window"
        rig.desk.later(0.6, other.close)
    r, t = rig.after(go, "key", final=False)
    assert t > 0.6 and rig.desk.wins[0].title == "Page"


def test_what_the_person_does_themselves_is_waited_for_too(rig):
    rig.after()
    rig.desk.later(0.2, lambda: rig.page.add("Theirs", 40, 100))
    t = time.monotonic()
    r = rig.s.wait("click", True, 0, person=True)
    assert r["changed"] and time.monotonic() - t < 1 * SLOW
    t = time.monotonic()
    rig.desk.later(1.2, lambda: rig.desk.open("From the dock"))
    r = rig.s.wait("click", True, 0, person=True, starts=True)
    assert time.monotonic() - t > 1.2 and rig.desk.wins[0].title == "From the dock"


# ------------------------------------------------------------------ our own windows


@pytest.mark.parametrize("sees_us", [True, False], ids=["in the picture", "left out of it"])
def test_what_our_own_bar_shows_is_no_answer_of_the_program(sees_us):
    rig = Rig(Desk(sees_us=sees_us))
    rig.desk.open("Page")
    bar, glass = rig.desk.our_bar(), rig.desk.our_glass()
    rig.own.set([bar.id, glass.id], [bar.id], glass.id)

    def go():
        bar.add("Click Send", 40, 10)
        rig.s.went(400, 300, 900, 700)                              # the mouse has jumped, and our arrow flies after it
        rig.desk.go(900, 700)
    r, _ = rig.after(go)
    assert r["settled"] and not r["changed"]


@pytest.mark.parametrize("sees_us", [True, False], ids=["in the picture", "left out of it"])
def test_what_changes_right_at_the_mouse_is_noticed_where_our_arrow_is_not_in_the_picture(sees_us):
    """Where it is, nobody can tell the arrow from a small change of the program."""
    rig = Rig(Desk(sees_us=sees_us))
    page, glass = rig.desk.open("Page"), rig.desk.our_glass()
    rig.own.set([glass.id], [], glass.id)
    rig.desk.go(*page.desk.monitors[0].desktop(700, 500))
    r, _ = rig.after(lambda: page.add("x", 240, 180, 20, 20))
    assert r["changed"] is not sees_us


@pytest.mark.parametrize("sees_us", [True, False], ids=["in the picture", "left out of it"])
def test_the_first_stroke_of_a_pen_right_at_the_mouse_ends_the_waiting(sees_us):
    """A drag goes on when the thing has begun to move."""
    rig = Rig(Desk(sees_us=sees_us))
    page, glass = rig.desk.open("Page"), rig.desk.our_glass()
    rig.own.set([glass.id], [], glass.id)
    rig.desk.go(700, 500)
    changes = rig.s.still(0, 700, 500)
    rig.desk.later(0.3, lambda: page.add("x", 240, 180, 20, 20))
    t = time.monotonic()
    changes(5)
    assert 0.25 < time.monotonic() - t < 2 * SLOW
    t = time.monotonic()
    rig.s.still(0, 700, 500)(0.2)
    assert 0.19 < time.monotonic() - t < 0.6 * SLOW


# ------------------------------------------------------------------ several monitors, another size


def test_what_moved_on_one_monitor_says_nothing_about_another():
    rig = Rig(Desk(RETINA, BESIDE))
    game(rig.desk.open("Game"))
    for _ in range(2):
        rig.after()
    assert rig.s.moving.any()
    rig.screen.use(BESIDE)
    assert not rig.s.moving.any() and not rig.s.moves_at(200, 200)
    r, t = rig.after()
    assert r["settled"] and t < 0.9 * SLOW


def test_another_resolution_in_the_middle_of_it():
    rig = Rig(Desk())
    rig.desk.open("Page")

    r, t = rig.after(lambda: rig.desk.later(0.1, lambda: rig.desk.plug(ALONE._replace(w=1280, h=800))))
    assert r["settled"] and r["changed"] and rig.screen.grab().shape == (800, 1280)


# ------------------------------------------------------------------ pictures that come some time after a program has drawn


@pytest.fixture
def late(rig):
    rig.desk.lag = 0.06
    return rig


def test_what_is_still_on_its_way_is_waited_for(late):
    """Quiet for 20 to 50 ms says nothing when a picture takes 60."""
    settled = 0
    for i in range(6):
        late.desk.later(0.01, lambda i=i: late.page.add(f"answer {i}", 40, 60 + 40 * i))
        r, _ = late.after(final=False)
        settled += r["settled"]
        assert r["changed"] and (r["settled"] or r["ms"] >= 440), f"step {i}: {r}"          # nobody waits longer than 0.45 s between two steps
        assert (late.s._screen.grab() == late.desk.picture(0, True)).all()
    assert settled >= 4, "a computer that has to stop in between may be late once or twice"


def test_a_step_that_does_nothing_is_over_soon_there_too(late):
    asked = []
    catch_up = late.screen.catch_up
    late.screen.catch_up = lambda: asked.append(1) or catch_up()
    r, t = late.after()
    assert r["settled"] and not r["changed"] and t < 0.8 * SLOW + 0.1 and len(asked) == 1


def test_what_never_rests_is_not_waited_for_longer_because_of_it(late):
    late.page.add("live", 500, 40, blinks=0.06)
    late.after()
    r, t = late.after()
    assert t < 8 * SLOW
