"""Is it still the same place? Drawn with the letters of Ubuntu (elsewhere with those of our own pages), in the sizes of real pages, without any screen."""
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from khubin.driver import same
from khubin.driver.pictures import Shot
from khubin.driver.same import FLIGHT, LINES, NEAR, NUDGE, Patch, differs, has_something, covered, moved_on, where_now

UBUNTU, OURS = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path(__file__).parents[1] / "khubin/ui/web/fonts/IBMPlexSansThai-Regular.woff2"
FONT = ImageFont.truetype(str(UBUNTU if UBUNTU.exists() else OURS), 28)                 # 14 css px at twice the size
REACH = LINES[-1][0]
WHITE, BLACK, GREY, BLUE = (255, 255, 255), (32, 33, 36), (232, 234, 237), (26, 95, 180)


def place(*texts, paper=WHITE, ink=BLACK, shade=1.0, button=None, row=None, caret=False):
    """The line around a point at twice the size of css px. texts: (x from the point in css px, words)"""
    w, h = 4 * REACH, 4 * (NEAR[1] + NUDGE[1])
    im = Image.new("RGB", (w, h), paper)
    d = ImageDraw.Draw(im)
    if row:
        d.rectangle((0, 0, w, h), fill=row)
    if button:
        d.rounded_rectangle((w / 2 - 110, 2, w / 2 + 110, h - 3), 12, fill=button)
    for x, words in texts:
        d.text((w / 2 + 2 * x, h / 2), words, fill=ink, font=FONT, anchor="mm")
    if caret:
        d.rectangle((w / 2 - 40, 14, w / 2 - 38, h - 14), fill=BLACK)
    pixels = (np.asarray(im.reduce(2)) * shade).astype(np.uint8)
    return Patch((REACH, NEAR[1] + NUDGE[1]), pixels, np.zeros(pixels.shape[:2], bool))


ROW = ((-160, "Anna Berg"), (-20, "Invoice 114"), (150, "12:30"))
WIDE = ((-420, "Anna Berg"), (-300, "Invoice 114"), (0, "x"))           # the button stands far away from the words


@pytest.mark.parametrize("before,after", [
    (place((0, "Save"), button=GREY, shade=0.45), place((0, "Save"), button=GREY)),                 # a dialog had darkened the page
    (place(*ROW), place(*ROW, row=(211, 227, 253))),                                                # its row is marked now
    (place(*ROW), place(*ROW, row=BLUE, ink=WHITE)),                                                # the same in older programs
    (place((0, "Save"), button=GREY), place((0, "Save"), button=(218, 220, 224))),                  # the mouse is on it
    (place((0, "Name")), place((0, "Name"), caret=True)),
    (place(), place()),
    (place((0, "Amount"), (90, "State")), place((-5, "Amount"), (85, "State"))),                    # its column has become a little narrower
    (place((-120, "Anna Berg  accounts")), place()),                                                # an empty place below a list that has closed
])
def test_the_same_in_another_light(before, after):
    assert not differs(before, after, 2.0)


@pytest.mark.parametrize("before,after", [
    (place(*ROW), place((-160, "Tom Hill"), (-20, "Lunch on Friday?"), (150, "11:02"))),            # the list has moved up by one row
    (place((-160, "Anna Berg"), (0, "x"), (150, "12:30")), place((-160, "Tom Hill"), (0, "x"), (150, "11:02"))),         # and each row has the same button
    (place(*WIDE), place((-420, "Tom Hill"), (-300, "Lunch on Friday?"), (0, "x"))),
    (place((0, "Save"), button=GREY), place((0, "Save"), button=GREY, shade=0.45)),                 # a dialog has come in front of it
    (place((0, "Cancel")), place((0, "Delete"))),
    (place((0, "Save"), button=GREY), place()),
    (place(), place((0, "Pay now"), button=BLUE, ink=WHITE)),
    (place(paper=WHITE), place(paper=(40, 40, 60))),
])
def test_something_else_is_there(before, after):
    assert differs(before, after, 2.0)


def test_what_we_have_written_beside_it_ourselves_does_not_matter():
    before, after = place((-120, "First name"), (0, "Save"), button=GREY), place((-120, "Somchai J."), (0, "Save"), button=GREY)
    assert differs(before, after, 2.0) and not differs(before, after, 2.0, line=False)


def test_only_a_part_of_the_line_was_in_the_shade():
    """The dock beside the page stays as bright as it was."""
    before, after = place(*ROW, shade=0.45), place(*ROW)
    for p in (before, after):
        for x in range(0, 330, 46):
            p.pixels[4:34, x:x + 30] = (40 + x // 2, 200 - x // 3, 90)
    assert not differs(before, after, 2.0)


def test_an_empty_place_is_told_from_a_button():
    assert has_something(place((0, "Save")), 2.0) and not has_something(place((-120, "Save")), 2.0)


def test_a_box_that_was_ticked_meanwhile_is_not_ticked_back():
    empty, ticked = place((40, "Dark roast")), place((40, "Dark roast"))
    x, y = empty.at
    for p, inside in ((empty, 255), (ticked, 90)):
        p.pixels[y - 8:y + 8, x - 8:x + 8] = 120
        p.pixels[y - 7:y + 7, x - 7:x + 7] = inside
    assert differs(empty, ticked, 2.0)


def test_moved_a_little_is_the_same_but_not_when_it_was_ticked_as_well():
    def box(dx, inside):
        p = place((40 + dx, "Drip bags"))
        x, y = p.at
        p.pixels[y - 8:y + 8, x - 8 + dx:x + 8 + dx] = 120
        p.pixels[y - 7:y + 7, x - 7 + dx:x + 7 + dx] = inside
        return p
    assert not differs(box(0, 255), box(-7, 255), 2.0)
    assert differs(box(0, 255), box(-7, 90), 2.0)


def test_a_list_of_suggestions_that_closes_beside_a_field_does_not_matter():
    assert not differs(place((0, "Subject"), (120, "Somchai Jaidee, technician")), place((0, "Subject")), 2.0)


def test_what_our_own_arrow_covers_is_left_out():
    before, after = place((0, "+"), button=GREY), place((0, "+"), button=GREY)
    x, y = after.at
    after.pixels[y - 6:y + 14, x - 4:x + 16] = (255, 122, 26)
    assert differs(before, after, 2.0)
    after.hidden[y - 9:y + 17, x - 7:x + 19] = True
    assert not differs(before, after, 2.0)


def test_on_a_page_that_never_rests_only_great_changes_count():
    before, after = place((0, "Cancel")), place((0, "Delete"))
    assert not differs(before, after, 2.0, restless=True)
    assert differs(before, place(paper=(20, 60, 160)), 2.0, restless=True)


# ------------------------------------------------------------------ lists: the name stands at the left, the same buttons in every row at the right

JOBS = [("Suk Jai Ice Factory", "New", "1,200"), ("Suk San Ice Factory", "New", "1,450"), ("Phu Pha Tea Estate", "New", "980"), ("Rim Khong Fish Farm", "New", "1,200")]
PITCH, FIRST = 44, 80


def jobs(rows, marked=None, said="", light=1.0):
    """A list in a window that is 1500 css px wide. marked: (row, from x, to x, colour, colour of the letters on it)"""
    im = Image.new("RGB", (3000, 1200), WHITE)
    d = ImageDraw.Draw(im)
    for i, row in enumerate(rows):
        y = 2 * (FIRST + i * PITCH)
        lit = marked and marked[0] == i
        if lit:
            d.rectangle((2 * marked[1], y - 40, 2 * marked[2], y + 40), fill=marked[3])
        for x, words in zip((30, 420, 700, 1140, 1300), (*row, "Details", "Take job")):
            d.text((2 * x, y), words, fill=marked[4] if lit and marked[1] <= x < marked[2] else BLACK, font=FONT, anchor="lm")
        d.line((0, y + PITCH, 3000, y + PITCH), fill=GREY, width=2)
    d.text((1700, 2 * FIRST), said, fill=BLACK, font=FONT, anchor="lm")
    return (np.asarray(im.reduce(2)) * light).astype(np.uint8)


def has_moved(before, after, row=1, x=1330, worked=False):
    y, high = FIRST + row * PITCH, NEAR[1] + NUDGE[1]
    a, b = (Patch((x, high), p[y - high:y + high], np.zeros((2 * high, p.shape[1]), bool)) for p in (before, after))
    assert not differs(a, b, 2.0) and not covered(a, b, 2.0)                        # right at the button everything looks the same
    return moved_on(a, b, lambda: (before, after, y), 2.0, worked)


@pytest.mark.parametrize("after", [
    [("School of Huai Sai", "New", "560"), *JOBS],                                  # a new one has come at the top
    JOBS[1:],                                                                       # somebody else has taken the first one
    [JOBS[0], *JOBS[2:]],                                                           # or just this one, and the next has moved up
    JOBS[::-1],                                                                     # sorted the other way round
])
@pytest.mark.parametrize("light", [1.0, 0.8])
def test_another_row_stands_there_though_its_buttons_are_the_same(after, light):
    assert has_moved(jobs(JOBS), jobs(after, light=light))


@pytest.mark.parametrize("after", [
    jobs(JOBS),
    jobs(JOBS, marked=(1, 0, 1500, (253, 236, 235), BLACK)),
    jobs(JOBS, marked=(1, 0, 1500, BLUE, WHITE)),
    jobs(JOBS, marked=(1, 405, 1000, (233, 84, 32), WHITE)),                        # lit up below the mouse, but only a part of it
    jobs([JOBS[0], ("Suk San Ice Factory", "Taken", "1,450"), *JOBS[2:]]),
    jobs([JOBS[0], ("Suk San Ice Factory", "New", "1,975"), *JOBS[2:]]),            # a price that goes up all the time
    jobs([JOBS[0], ("Suk San Ice Factory", "On the way", "1,975"), *JOBS[2:]]),     # two of its words
    jobs([JOBS[0], ("Suk Jin Ice and Water", "Paused", "12,000"), *JOBS[2:]]),      # what we have just chosen for it ourselves
], ids=["nothing", "marked", "marked in blue", "a part is lit up", "another state", "another price", "both", "all of its words"])
@pytest.mark.parametrize("light", [1.0, 0.45])                                      # a dialog had darkened the page
def test_it_is_still_the_same_row(after, light):
    assert not has_moved(jobs(JOBS, light=light), after)


def test_a_dialog_has_come_in_front_but_not_when_only_the_place_below_the_mouse_is_different():
    def look(p, y=FIRST + PITCH, x=1330):
        high = NEAR[1] + NUDGE[1]
        return Patch((x, high), p[y - high:y + high].copy(), np.zeros((2 * high, p.shape[1]), bool))
    before, button = look(jobs(JOBS)), look(jobs(JOBS))
    button.pixels[:, 1270:1390] = look(jobs([("Quick view", "", "")] * 4), x=60).pixels[:, 0:120]          # a card that shows a button below the mouse
    assert differs(before, button, 2.0) and not covered(before, button, 2.0)
    dialog = look(jobs(JOBS, light=0.5))                                                                    # the page lies in the shade now
    dialog.pixels[:, 1270:1390] = button.pixels[:, 1270:1390]
    assert covered(before, dialog, 2.0)


def test_an_empty_row_that_has_come_below_the_one_we_are_filling_in_is_not_that_one():
    """Real: the item was chosen, and then "+" for the quantity was refused, because the next empty row looked as this one did."""
    empty, chosen = ("Choose an item", "1", "0"), ("Sensor PX-30", "1", "890")
    assert not has_moved(jobs([empty]), jobs([chosen, empty]), row=0, worked=True)
    assert has_moved(jobs(JOBS), jobs(JOBS[1:]), worked=True)                       # but when we have archived the first one, all others move up


def test_another_row_that_looks_the_same_has_always_been_there():
    same = ("Sensor PX-30", "1", "890")
    assert not has_moved(jobs([same, JOBS[0], same]), jobs([("Sensor PX-30", "12", "10,680"), JOBS[0], same]), row=0)


def test_words_that_have_only_come_beside_it_make_no_other_row():
    """There are many empty lines on a page, and each looks like the one that was here."""
    assert not has_moved(jobs(JOBS), jobs(JOBS, said="Saved"), row=0)
    assert not has_moved(jobs([("", "", "")] * 3), jobs([("", "", "")] * 3, said="Saved"), row=0)
    assert not has_moved(jobs(JOBS, said="Saving"), jobs(JOBS), row=0)


# ------------------------------------------------------------------ what moves all the time


class Sky:
    """A screen with lanterns on it, and nothing of our own in front of them."""

    def __init__(self, *lanterns, words="*", light=1.0, size=(1600, 900)):
        im = Image.new("RGB", size)
        d = ImageDraw.Draw(im)
        for y in range(0, size[1], 4):                                  # the sky is not the same everywhere
            d.rectangle((0, y, size[0], y + 4), fill=(16, 40 + y // 30, 60 + y // 20))
        for x, y in lanterns:
            for r, c in ((90, (242, 165, 30)), (60, (250, 196, 80)), (30, (255, 224, 138))):
                d.ellipse((x - r, y - r, x + r, y + r), fill=c)
            d.text((x, y), words, fill=(58, 35, 0), font=FONT, anchor="mm")
        self.pixels = (np.asarray(im) * light).astype(np.uint32)

    def size(self):
        return self.pixels.shape[1], self.pixels.shape[0]

    def part(self, rect):
        x, y, w, h = rect
        p = self.pixels[y:y + h, x:x + w]
        return (p[..., 0] << 16 | p[..., 1] << 8 | p[..., 2]).copy()

    def programs(self, _own, rect):
        return self.part(rect)

    def shot(self):
        p = self.pixels.astype(np.float32)
        half = (p[::2, ::2] + p[1::2, ::2] + p[::2, 1::2] + p[1::2, 1::2]) / 4
        return Shot(1, 2.0, (800, 450), half=half[..., ::-1].astype(np.uint8))


def followed(before, after, x, y):
    return where_now(after, None, before.shot(), x, y, 2.0)


@pytest.mark.parametrize("dx,dy", [(0, 0), (30, -14), (-90, 44), (2 * FLIGHT - 20, 0), (-60, 200)])
def test_a_thing_that_drifts_is_found_where_it_is_now(dx, dy):
    x, y = followed(Sky((700, 420)), Sky((700 + dx, 420 + dy)), 700, 420)
    assert abs(x - 700 - dx) <= 4 and abs(y - 420 - dy) <= 4


def test_of_two_that_look_the_same_the_nearer_one_is_meant():
    x, y = followed(Sky((700, 420), (980, 420)), Sky((740, 440), (1010, 400)), 700, 420)
    assert abs(x - 740) <= 4 and abs(y - 440) <= 4


def test_it_is_found_at_the_edge_and_when_it_was_not_hit_in_the_middle():
    x, y = followed(Sky((60, 60)), Sky((100, 90)), 40, 30)
    assert abs(x - 80) <= 4 and abs(y - 60) <= 4
    x, y = followed(Sky((1540, 840)), Sky((1500, 800)), 1560, 850)
    assert abs(x - 1520) <= 4 and abs(y - 810) <= 4


def test_what_has_gone_or_become_something_else_is_not_found():
    assert followed(Sky((700, 420)), Sky(), 700, 420) is None                               # caught, or it has gone out
    assert followed(Sky((700, 420)), Sky((1400, 420)), 700, 420) is None                    # another one, far away
    assert followed(Sky((700, 420), words="GO"), Sky((720, 430), words="BUY"), 700, 420) is None
    assert followed(Sky(), Sky(), 700, 420) is None                                         # nothing was there by which one could know it


def test_it_is_known_in_another_light():
    x, y = followed(Sky((700, 420)), Sky((760, 420), light=0.7), 700, 420)
    assert abs(x - 760) <= 4 and abs(y - 420) <= 4


# ------------------------------------------------------------------ after a yes: the menu once more, and all that lies behind it


def _place(words, ink, paper=(255, 255, 255), size=13):
    im = Image.new("RGB", (400, 60), paper)
    ImageDraw.Draw(im).text((20, 20), words, font=ImageFont.load_default(size), fill=ink)
    pixels = np.asarray(im.reduce(2))
    return same.Row((0, 0, 400, 60), pixels, np.zeros(pixels.shape[:2], bool))


def _unchanged(a, b):
    return same.unchanged(a, b, 1, [], np.zeros((0, 0), bool), 60)


@pytest.mark.parametrize("paper, inks", [((255, 255, 255), ((30, 30, 30), (90, 90, 90), (160, 160, 160))), ((30, 30, 30), ((250, 250, 250), (150, 150, 150)))])
@pytest.mark.parametrize("size", [11, 13, 16])
def test_the_same_words_may_be_paler_but_one_digit_less_is_another_thing(paper, inks, size):
    """Finder wakes its buttons when a file is marked, and "8 selected" is not "3 selected", however pale."""
    places = {(n, ink): _place(f"{n} selected", ink, paper, size) for n in (*range(10), 11, "Mali", "Mall") for ink in inks}
    for (n, was), before in places.items():
        for (m, is_), now in places.items():
            assert _unchanged(before, now) == (n == m), (n, was, m, is_)


def test_a_marked_row_is_no_paler_row():
    assert not _unchanged(_place("1043 Khao Hom", (30, 30, 30)), _place("1043 Khao Hom", (30, 30, 30), (205, 228, 250)))
    assert not _unchanged(_place("", (0, 0, 0)), _place("·", (90, 90, 90)))
