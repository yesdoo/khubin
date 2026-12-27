"""What the bench sees of Khubin's drawings: found by their colour in a picture of the screen."""
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from bench.world import Seen, World

ORANGE = "#FF7A1A"
CELL = (1200, 900, 200, 40)             # a place on the screen: x, y, width, height


def world(tmp_path, draw) -> World:
    """A screen of 3840x2160 points before and after somebody has drawn on it."""
    before = Image.new("RGB", (3840, 2160), "#f4f6f8")
    ImageDraw.Draw(before).rectangle((300, 300, 700, 340), fill="#e8590c")          # something orange that was there before
    after = before.copy()
    draw(ImageDraw.Draw(after))
    before.save(tmp_path / "0.png")
    after.save(tmp_path / "1.png")
    return World(tmp_path, None, SimpleNamespace(size=(3840, 2160)), Seen(before=tmp_path / "0.png", drawn=[tmp_path / "1.png"]))


def test_a_ring_goes_around_one_thing_and_not_around_its_neighbour(tmp_path):
    x, y, w, h = CELL
    ring, = world(tmp_path, lambda d: d.ellipse((x - 20, y - 20, x + w + 20, y + h + 20), outline=ORANGE, width=8)).drawings()
    assert ring.around(x, y, w, h) and not ring.around(x, y + 60, w, h) and not ring.around(x + 160, y, w, h)
    assert ring.middle == pytest.approx((x + w / 2, y + h / 2), abs=4)


def test_a_box_around_everything_goes_around_nothing(tmp_path):
    x, y, w, h = CELL
    box, = world(tmp_path, lambda d: d.rectangle((x - 700, y - 500, x + 900, y + 540), outline=ORANGE, width=8)).drawings()
    assert not box.around(x, y, w, h)


@pytest.mark.parametrize("from_, to", [((800, 600), (1300, 1000)), ((2000, 1500), (1300, 1000)), ((1300, 1500), (1300, 1000))])
def test_an_arrow_points_with_its_head(tmp_path, from_, to):
    def draw(d):
        d.line((*from_, *to), fill=ORANGE, width=8)
        away = [(a > b) - (a < b) for a, b in zip(from_, to)]
        for side in ((40, 12), (12, 40)) if all(away) else ((26, 34), (-26, 34)):
            d.line((*to, *(t + s * (a or 1) for t, s, a in zip(to, side, away))), fill=ORANGE, width=8)
    arrow, = world(tmp_path, draw).drawings()
    assert arrow.tip == pytest.approx(to, abs=30)


def test_the_bar_and_small_marks_are_no_drawings(tmp_path):
    def draw(d):
        d.rectangle((1800, 90, 1990, 140), fill=ORANGE)         # the bar at the top
        d.ellipse((2000, 1500, 2040, 1540), fill=ORANGE)        # the arrowhead beside the mouse
    assert world(tmp_path, draw).drawings() == []
