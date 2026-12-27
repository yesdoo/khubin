"""Pictures made smaller, and the last few of them."""
import io

import numpy as np
import pytest
from PIL import Image

from khubin.driver.pictures import KEEP, Album, Shot, jpeg, shrunk, window_at
from khubin.driver.system import Monitor

HERE, THERE = Monitor(1, 0, 0, 100, 100, 2.0), Monitor(2, 100, 0, 100, 100, 1.0)


@pytest.mark.parametrize("w,h,most,size", [(3840, 2160, (1456, 819), (1456, 819)), (1600, 1000, (1456, 819), (1310, 819)), (640, 400, (1456, 819), (640, 400)), (3024, 1964, (1456, 819), (1261, 819)),
                                           (300, 7, (100, 100), (100, 2)), (1001, 801, (500, 500), (500, 400))])
def test_it_fits_and_keeps_its_colours(w, h, most, size):
    pixels = np.full((h, w), 0x11AA5522, np.uint32)                 # what stands in the upper byte means nothing
    small, half = shrunk(pixels, most)
    assert small.size == size and small.mode == "RGB" and small.getpixel((size[0] // 2, size[1] // 2)) == (0xAA, 0x55, 0x22)
    assert half.shape[:2] == ((h + 1) // 2, (w + 1) // 2) and tuple(half[0, 0, :3]) == (0x22, 0x55, 0xAA)
    assert Image.open(io.BytesIO(jpeg(small, 80))).size == size


def test_nothing_is_lost_where_the_strips_meet():
    """It is made of four pieces at the same time."""
    pixels = np.zeros((400, 300), np.uint32)
    pixels[::2] = 0xFFFFFF
    small, _ = shrunk(pixels, (150, 200))
    assert np.asarray(small).std() < 1.5


def test_a_part_of_the_screen_that_is_no_piece_in_memory():
    pixels = np.arange(200 * 300, dtype=np.uint32).reshape(200, 300)[10:110, 20:220]
    small, _ = shrunk(pixels, (500, 500))
    r, g, b = small.getpixel((7, 5))
    assert r << 16 | g << 8 | b == pixels[5, 7]


def test_places():
    shot = Shot(1, 2.5, (400, 300), origin=(100, 50))
    assert shot.screen(0, 0) == (101, 51) and shot.screen(37, 80) == (194, 251) and shot.picture(100, 50) == (0, 0) and shot.picture(200, 250) == (40, 80)
    assert window_at([(5, (0, 0, 10, 10)), (6, (0, 0, 20, 20))], 9, 9) == 5 and window_at([(5, (0, 0, 10, 10))], 10, 0) == 0


def test_only_the_last_few_can_be_compared_with_but_the_places_of_all_are_known():
    album = Album()
    for i in range(7):
        album.add(k=2.0, size=(10, 10), half=np.zeros((5, 5, 4), np.uint8), where=HERE)
    crop = album.add(k=1.0, size=(3, 3), origin=(4, 4), where=HERE)
    assert album.last.n == 7 and crop.n == 8 and album.get(99) is None
    assert [album.get(n).half is not None for n in range(1, 9)] == [False] * (7 - KEEP) + [True] * KEEP + [False]
    assert [s.n for s in album.before(album.get(7))] == [6, 5, 4]
    for i in range(300):
        album.add(k=1.0, size=(3, 3))
    assert album.get(8) is None and album.get(308) is not None


def test_a_place_on_another_monitor_is_another_place():
    album = Album()
    for where in (HERE, THERE, HERE, HERE):
        album.add(k=2.0, size=(10, 10), half=np.zeros((5, 5, 4), np.uint8), where=where)
    assert [s.n for s in album.before(album.get(4))] == [3, 1] and album.before(album.get(2)) == []


@pytest.mark.parametrize("m,place,px", [(Monitor(1, 0, 0, 1512, 982, 2.0, 2.0), (100.5, 20), (201, 40)), (Monitor(2, -1920, -200, 1920, 1080, 1.0), (-1900, 0), (20, 200)),
                                        (Monitor(3, 3840, 0, 2560, 1440, 1.5), (3850, 7), (10, 7)), (Monitor(4, -1000, 0, 1000, 500, 2.0, 2.0), (100, 10), (2200, 20))])
def test_from_desktop_places_and_back(m, place, px):
    assert m.px(*place) == px and m.desktop(*px) == place
