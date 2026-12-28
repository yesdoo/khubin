"""Where the bar sits, how it makes room, and how it follows a hand. Screen: 1920x1080 css px, 66 for the dock, 32 for the panel."""
import pytest

from khubin.ui.bar import FRAME, SETTLED, Bar
from khubin.ui.system import Pointer, Rect

from .pretend import Kit, system

CAPSULE = {"x": 142, "y": 10, "w": 300, "h": 44, "r": 22}


@pytest.fixture
def places() -> list[str]:
    return []


@pytest.fixture
def bar(kit: Kit, places) -> Bar:
    b = Bar(kit, system, lambda name, p: None, lambda: None, places.append)
    b.page.view.says("ready")
    b.show()
    return b


def test_it_hangs_below_the_panel_in_the_middle_of_the_screen(bar):
    """In the middle of the screen, below the clock, and not of what the dock leaves free."""
    assert bar.host.at == ((1920 - 584) // 2, 32) and bar.host.size == (584, 660)


def test_at_the_ends_it_stays_clear_of_the_dock(bar):
    bar.put("left")
    assert bar.host.at == (66, 32)
    bar.put("right")
    assert bar.host.at == (1920 - 584, 32)
    assert [p["at"] for p in bar.page.view.got("anchor")][-2:] == [0.0, 1.0]           # the page moves the capsule by the same share


def test_only_the_three_places_count(bar):
    before = bar.host.at
    bar.put("somewhere")
    assert bar.host.at == before and bar.slot == "center"


def test_it_is_put_in_its_place_before_it_is_seen(bar, kit):
    bar.host.hide()
    kit.monitor = {**kit.monitor, "w": 2560, "h": 1440}                                 # while nobody told us
    bar.show()
    assert bar.host.at == ((1280 - 584) // 2, 32)


def test_a_new_scale_moves_it_and_the_parts_that_take_the_mouse(bar, kit):
    bar.take_input([CAPSULE])
    kit.change(scale=1.0)
    assert bar.host.at == ((3840 - 584) // 2, 32) and bar.host.rects == [CAPSULE]


def test_the_free_part_of_a_new_screen_is_known_only_a_little_later(bar, kit):
    kit.change(scale=1.0)
    kit.bars = (66, 64, 0, 0)                                                           # now the system has worked it out, and tells nobody
    assert bar.host.at[1] == 32
    kit.turn(SETTLED)
    assert bar.host.at == ((3840 - 584) // 2, 64) and kit.waiting() == 0


def test_it_knows_what_it_covers(bar):
    bar.take_input([CAPSULE])
    assert bar.covered() == [{**CAPSULE, "x": 668 + 142, "y": 42}]
    assert bar.host.takes(960, 64) and not bar.host.takes(700, 64) and not bar.host.takes(960, 200)


# ---------------------------------------------------------------- making room


def over(r: Rect, *spots: Rect) -> bool:
    return any(r.x < s.x + s.w and s.x < r.x + r.w and r.y < s.y + s.h and s.y < r.y + r.h for s in spots)


def test_it_makes_room_for_what_is_pointed_at_and_comes_back(bar, kit):
    spot, home = Rect(940, 110, 40, 40), bar.host.at
    room = bar.make_room([spot])
    assert not over(room, spot)
    kit.turn(FRAME * Bar.GLIDE)
    assert bar.host.at[0] in (66, 1336) and kit.waiting() == 0
    away = bar.host.at
    bar.come_back()
    kit.turn(Bar.BACK_AFTER - 10)
    assert bar.host.at == away                                                          # the next drawing of a lesson often comes soon
    kit.turn(1000)
    assert bar.host.at == home and bar.at == 0.5 and kit.waiting() == 0


def test_it_glides_and_does_not_jump(bar, kit):
    bar.host.moves.clear()
    bar.make_room([Rect(940, 110, 40, 40)])
    kit.turn(1000)
    x = [x for x, _ in bar.host.moves]
    steps = [abs(b - a) for a, b in zip(x, x[1:])]
    assert len(x) == Bar.GLIDE and (x == sorted(x) or x == sorted(x)[::-1])
    assert max(steps) < 110 and steps[0] < max(steps) > steps[-1]                       # slowly at first and at the end


@pytest.mark.parametrize("why", ["the person wants no movement", "nobody sees it"])
def test_it_jumps_when(bar, kit, why):
    if why == "nobody sees it":
        bar.host.hide()
    else:
        kit.moves = False
    bar.make_room([Rect(940, 110, 40, 40)])
    assert bar.host.at[0] in (66, 1336) and kit.waiting() == 0


def test_the_next_step_of_a_lesson_finds_it_still_aside(bar, kit):
    bar.make_room([Rect(940, 110, 40, 40)])
    kit.turn(500)
    away = bar.host.at
    bar.come_back()
    kit.turn(1000)
    bar.make_room([Rect(940, 110, 40, 40)])
    kit.turn(10_000)
    assert bar.host.at == away


def test_what_is_far_away_leaves_it_where_it_is(bar, kit):
    bar.host.moves.clear()
    bar.make_room([Rect(900, 700, 80, 80)])
    kit.turn(5000)
    assert not bar.host.moves


def test_a_question_needs_more_room(bar):
    assert bar.make_room([], card=True).h > bar.make_room([]).h


def test_when_it_hides_something_everywhere_it_hides_the_least(bar, kit):
    everywhere = Rect(0, 32, 1920, 100)
    assert bar.make_room([everywhere, Rect(940, 110, 40, 40)]).x != bar.room(0.5).x


# ---------------------------------------------------------------- the hand


def drag(bar, kit, *way: float, grip: float = 20) -> None:
    """Pressed on the capsule, 20 px from its left end, and moved along these places."""
    kit.mouse = Pointer(960 - 150 + grip, 64, True)
    bar.drag(grip, 300)
    for x in way:
        kit.mouse = Pointer(x, 64, True)
        kit.turn(FRAME)
    kit.mouse = Pointer(way[-1], 64, False)
    kit.turn(FRAME)


def capsule(bar) -> float:
    """Where the left side of a capsule of 300 px is on the screen."""
    return bar.host.at[0] + Bar.EDGE + bar.at * (Bar.WIDTH - 2 * Bar.EDGE - 300)


def test_it_follows_the_hand_and_remembers_the_nearest_place(bar, kit, places):
    kit.mouse = Pointer(830, 64, True)
    bar.drag(20, 300)
    for x in (900, 1100, 1300):
        kit.mouse = Pointer(x, 64, True)
        kit.turn(FRAME)
        assert capsule(bar) == pytest.approx(x - 20, abs=1) and not places
    kit.mouse = Pointer(1500, 64, False)
    kit.turn(FRAME)
    assert places == ["right"] and bar.slot == "right" and kit.waiting() == 0


def test_close_to_a_place_it_sits_in_it_exactly(bar, kit, places):
    drag(bar, kit, 1000, 850)
    assert places == ["center"] and bar.at == 0.5 and bar.host.at == (668, 32)


def test_it_never_leaves_the_free_part_of_the_screen(bar, kit, places):
    drag(bar, kit, -500)
    assert bar.host.at == (66, 32) and capsule(bar) == 78
    drag(bar, kit, 5000)
    assert bar.host.at == (1336, 32) and places == ["left", "right"]


def test_a_little_beside_its_place_it_stays_there(bar, kit):
    """The setting that comes back from the core must not move it."""
    drag(bar, kit, 1000)
    x = bar.host.at[0]
    assert bar.slot == "center" and x != 668
    bar.put("center")
    assert bar.host.at[0] == x


def test_it_does_not_glide_away_under_a_finger_on_the_button(bar, kit):
    """The page would see a mouse that moves, and take the click for dragging."""
    home = bar.host.at
    bar.make_room([Rect(940, 110, 40, 40)])
    kit.turn(FRAME * 3)
    kit.mouse = Pointer(960, 54, True)
    there = bar.host.at
    kit.turn(1000)
    assert bar.host.at == there != home
    kit.mouse = Pointer(960, 54, False)
    kit.turn(1000)
    assert bar.host.at[0] in (66, 1336) and kit.waiting() == 0


def test_the_person_moves_it_while_it_makes_room(bar, kit):
    bar.make_room([Rect(940, 110, 40, 40)])
    kit.turn(FRAME * 3)
    drag(bar, kit, 1500)
    there = bar.host.at
    bar.come_back()
    kit.turn(10_000)
    assert bar.host.at == there                                                         # that is where it belongs now
