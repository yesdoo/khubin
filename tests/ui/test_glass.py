"""When the sheet with the drawings is on the screen, and where it takes the mouse."""
import pytest

from khubin.ui.bar import FRAME
from khubin.ui.glass import FOLLOW, LATER, Glass, target
from khubin.ui.system import Pointer, Rect

from .pretend import Kit, system

RING = {"op": "circle", "x": 300, "y": 200, "r": 40, "label": "here"}


@pytest.fixture
def blank() -> list[bool]:
    return []


@pytest.fixture
def glass(kit: Kit, blank) -> Glass:
    g = Glass(kit, system, lambda: blank.append(True))
    g.page.view.says("ready")
    return g


def test_it_covers_the_screen_and_is_not_there(glass):
    assert glass.host.size == (1920, 1080) and not glass.host.visible() and glass.host.rects == []
    assert glass.page.view.got("size") == [{"w": 1920, "h": 1080}]


def test_a_drawing_is_seen_at_once(glass, kit):
    kit.mouse = Pointer(5, 6, False)
    assert glass.mark([RING, {"op": "nonsense"}]) == 1
    assert glass.host.visible()
    (told,) = glass.page.view.got("mark")
    assert [op["op"] for op in told["ops"]] == ["circle"] and told["mouse"] == {"x": 5, "y": 6}


def test_nothing_that_makes_sense_shows_nothing(glass):
    assert glass.mark([{"op": "circle"}]) == 1 and not glass.host.visible() and not glass.page.view.got("mark")


def test_when_the_ai_begins_to_work_it_comes_a_little_later(glass, kit):
    """The bar changes its shape first, and that must not stutter."""
    glass.mode(moving=True, removable=False)
    kit.turn(LATER - 1)
    assert not glass.host.visible()
    kit.turn(1)
    assert glass.host.visible()
    glass.mode(moving=False, removable=True)
    assert not glass.host.visible()


def test_a_request_that_is_over_at_once_never_shows_it(glass, kit):
    glass.mode(moving=True, removable=False)
    kit.turn(100)
    glass.mode(moving=False, removable=True)
    kit.turn(5000)
    assert glass.host.times_shown == 0


def test_it_stays_while_something_is_drawn_and_goes_with_the_last(glass, blank):
    glass.mark([RING])
    glass.page.view.says("empty", on=False)
    glass.mode(moving=False, removable=True)
    assert glass.host.visible() and not blank
    glass.page.view.says("empty", on=True)
    assert not glass.host.visible() and blank == [True]


def test_it_takes_the_mouse_only_at_the_small_x(glass):
    spot = {"x": 330, "y": 160, "w": 26, "h": 26}
    glass.mark([RING])
    glass.page.view.says("spots", rects=[spot])
    assert glass.host.rects == [spot]
    glass.let_through(True)
    assert glass.host.rects == []
    glass.page.view.says("spots", rects=[spot, spot])                                   # a new one, in the middle of a click
    assert glass.host.rects == []
    glass.let_through(False)
    assert glass.host.rects == [spot, spot]


def test_it_comes_anew_only_after_a_menu(glass):
    """The system draws both in the order in which they came."""
    glass.mark([RING])
    glass.mark([RING])
    assert glass.host.times_shown == 1
    glass.host.menu_came = True
    glass.mark([RING])
    assert glass.host.times_shown == 2 and glass.host.visible()


def test_the_arrowhead_follows_until_the_pointer_has_come_to_rest(glass, kit):
    glass.pointer(400, 300, "click", "Send")
    assert glass.host.visible() and glass.page.view.got("pointer") == [{"x": 400, "y": 300, "kind": "click", "label": "Send"}]
    for x in range(0, 401, 40):
        kit.mouse = Pointer(x, 300, False)
        kit.turn(FRAME)
    places = [p["x"] for p in glass.page.view.got("at")]
    assert places == [0, *range(0, 401, 40)] and kit.waiting() == 1
    kit.turn(FRAME * 8)
    assert kit.waiting() == 0 and [p["x"] for p in glass.page.view.got("at")] == places             # nobody hears of a mouse that rests


def test_it_does_not_wait_for_a_pointer_that_never_comes(glass, kit):
    glass.pointer(400, 300, "move", "")
    kit.turn(FOLLOW * 1000 - 50)
    assert kit.waiting() == 1
    kit.turn(100)
    assert kit.waiting() == 0


def test_two_places_one_after_the_other_are_followed_once(glass, kit):
    glass.pointer(400, 300, "move", "")
    kit.turn(FRAME * 3)
    glass.pointer(500, 300, "click", "")
    assert kit.waiting() == 1


def test_another_screen_or_scale_fits_it_again(glass, kit):
    glass.page.view.says("spots", rects=[{"x": 1, "y": 1, "w": 26, "h": 26}])
    kit.change(scale=1.0)
    assert glass.host.size == (3840, 2160) and glass.page.view.got("size")[-1] == {"w": 3840, "h": 2160} and len(glass.host.rects) == 1


def test_a_page_that_was_lost_is_told_everything_again(glass, kit):
    glass.words({"a": "b"}, "en")
    glass.colours({"accent": "#123456"})
    glass.mark([RING])
    glass.page.view.says("empty", on=False)
    glass.page.view.says("spots", rects=[{"x": 1, "y": 1, "w": 26, "h": 26}])
    glass.page.view.dies()
    assert not glass.host.visible() and glass.host.rects == []                          # its drawings have gone with it
    assert glass.page.view.told == []                                                   # it is only loading
    glass.page.view.says("ready")
    assert [e for e, _ in glass.page.view.told] == ["words", "colours", "size", "mode"]


@pytest.mark.parametrize("op,rect", [
    (RING, Rect(260, 160, 80, 80)), ({**RING, "ry": 10}, Rect(260, 190, 80, 20)), ({"op": "box", "x": 1, "y": 2, "w": 30, "h": 0.2}, Rect(1, 2, 30, 1)),
    ({"op": "arrow", "x": 0, "y": 0, "x2": 100, "y2": 100}, Rect(76, 76, 48, 48)), ({"op": "text", "x": 1, "y": 1, "label": "a"}, None), ({"op": "circle"}, None)])
def test_what_a_drawing_points_at(op, rect):
    assert target(op) == rect
