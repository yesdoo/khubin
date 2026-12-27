"""The grid of 0 to 1000 on which some models point, and the pixels that everybody else speaks of."""
import random
import re

import pytest

from khubin.core.ways.grid import PLACES, SHORT, Grid, Places
from khubin.core.actions import BadLine, LineReader, parse_line
from khubin.core.prompt import Said, Screen, Step, full_text, system_prompt, turn_text
from khubin.core.turn import FIRST_CLICK

SIZE = (1456, 819)
G = Grid(SIZE)


def through(text: str, *cuts: int, grid: Grid = G) -> str:
    """What comes out when it arrives in pieces."""
    p, out, at = Places(grid), "", 0
    for c in (*cuts, len(text)):
        out += p.feed(text[at:c])
        at = c
    return out + p.finish()


def test_there_and_back_is_within_a_pixel():
    for across, most in ((True, SIZE[0]), (False, SIZE[1])):
        for px in range(most):
            assert abs(G._back(G._to(px, across), across) - px) <= 1


@pytest.mark.parametrize("line,px", [
    ('click 450 120 "Search box"', 'click 655 98 "Search box"'),
    ('!click 695 857 "ส่ง" "ส่งเมลถึง anan@example.com"', '!click 1012 702 "ส่ง" "ส่งเมลถึง anan@example.com"'),
    ('drag 100 100 900 500 "slider"', 'drag 146 82 1310 410 "slider"'),
    ("scroll 500 500 down 5", "scroll 728 410 down 5"),
    ("zoom 0 0 500 1000", "zoom 0 0 728 818"),
    ('guide 695 420 43 24 "Click Appearance here"', 'guide 1012 344 63 20 "Click Appearance here"'),
    ('circle 500 500 20 "here"', 'circle 728 410 29 "here"'),
    ('text 10 990 "100 200"', 'text 15 811 "100 200"'),
    ("move 1000 1000", "move 1455 818"),
    # the reader of the lines finds the numbers wherever they stand outside quotes
    ('click ctrl 500 500 "Row 3"', 'click 728 410 ctrl "Row 3"'), ('click 500 500 ctrl+shift "Row 3"', 'click 728 410 ctrl+shift "Row 3"'),
    ('click "Save 5 5" 450 120', 'click 655 98 "Save 5 5"'), ('!click "ส่ง" 450 120 "ถึงอนันต์"', '!click 655 98 "ส่ง" "ถึงอนันต์"'),
    ('guide "Here" 500 500 40 20', 'guide 728 410 58 16 "Here"'), ('circle 500 500 "here"', 'circle 728 410 "here"'),
    ('click "forgotten 500 500', 'click "forgotten 500 500'), ('click 12th 50% 500 500', 'click 728 410 12th 50%'),
    ('type "click 500 500 on it"', 'type "click 500 500 on it"'),
    ("wait 800", "wait 800"), ("key down 3", "key down 3"), ("look", "look"), ('done "500 500 ครับ"', 'done "500 500 ครับ"'),
    ('draw "M10 10 L90 40 h100 v50 A20 20 0 0 1 500 500 Z"', 'draw "M 15 8 L 131 33 h 146 v 41 A 29 16 0 0 1 728 410 Z"'),
    # other ways to write the same, seen from models that have learned JSON and functions
    ('click (450, 120) "Save"', 'click 655 98 "Save"'), ("click [450, 120]", "click 655 98"), ("click 450,120", "click 655 98"),
    ('click x=450 y=120 "Save"', 'click 655 98 "Save"'), ('click y=120 x=450 "Save"', 'click 655 98 "Save"'),
    ('click "x": 450, "y": 120', "click 655 98"), ("- click 450.4 120", "- click 656 98"), ("2. click 450 120", "2. click 655 98"),
    ('`click 450 120 "Save"`', '`click 655 98 "Save"`'),
    # pixels after all? Outside of the picture nothing is clicked. Taken for pixels, or pushed to the edge, this would close a window
    ('click 1400 20 "x"', 'click 2038 16 "x"'), ('click 1000 0', 'click 1455 0'),
])
def test_a_line_in_one_piece_and_letter_by_letter(line, px):
    one = lambda t: re.sub(" +", " ", t).replace(" \n", "\n").rstrip(" ")
    assert one(through(line + "\n")) == px + "\n"
    assert one(through(line + "\n", *range(1, len(line) + 1))) == px + "\n"
    assert one(through(line)) == px                     # the last line often comes without an end


def test_the_mouse_sets_off_before_the_name_is_written():
    p, r = Places(G), LineReader()
    for piece in ("cli", "ck 4", "50", " 1", "20"):
        assert not list(r.feed(p.feed(piece))) and not FIRST_CLICK.match(r.rest)        # 120 might still become 1200
    list(r.feed(p.feed(' "')))
    m = FIRST_CLICK.match(r.rest)
    assert m and (int(m[2]), int(m[3])) == (655, 98)


def test_text_with_a_real_line_break_is_not_mistaken_for_a_place():
    t = 'type "He said:\nclick 100 200 \\"now\\" said he"\nclick 500 500 "OK"\n'
    want = 'type "He said:\nclick 100 200 \\"now\\" said he"\nclick 728 410 "OK"\n'
    r = LineReader()
    assert [parse_line(x).verb for x in [*r.feed(want), *r.finish()]] == ["type", "click"]     # so says the reader of the lines
    for cuts in ((), range(1, len(t))):
        assert through(t, *cuts) == want
    # a forgotten quote: the next complete action is one, for the reader of the lines and therefore for us
    assert through('type "forgotten\nclick 500 500 "OK"\n') == 'type "forgotten\nclick 728 410 "OK"\n'


def test_a_long_text_with_ordinary_sentences_stays_a_text():
    t = 'type "Dear all,\nwe meet at ten.\nand then\nclick 100 200 said he"\nclick 500 500 "OK"\n'
    want = t.replace("click 500 500", "click 728 410")
    r = LineReader()
    assert [parse_line(x).verb for x in [*r.feed(want), *r.finish()]] == ["type", "click"]     # so says the reader of the lines
    for cuts in ((), range(1, len(t))):
        assert through(t, *cuts) == want


def test_random_answers_in_random_pieces():
    rnd = random.Random(26122026)
    words = ["Save", "ส่ง", 'a \\"b\\" c', "100 200", "click 5 5", "x=1", "ตกลง 50%", "Row 12, 13", ""]

    def line() -> str:
        w = rnd.choice([*PLACES, "type", "key", "wait", "look", "say", "done", "open"])
        q = " ".join(f'"{rnd.choice(words)}"' for _ in range(rnd.randint(0, 2)))
        if w in PLACES:
            n = " ".join(str(rnd.randint(0, 1000)) for _ in range(PLACES[w]))
            return f"{rnd.choice(['', '', '!', '- '])}{w} {n} {'down 5' if w == 'scroll' else q}".rstrip()
        return {"type": f'type "{rnd.choice(words)}"', "key": "key ctrl+l", "wait": "wait 500", "look": "look", "open": 'open "Files"'}.get(w, f'{w} "{rnd.choice(words)}"')

    for _ in range(1500):
        raw = [line() for _ in range(rnd.randint(1, 6))]
        text = "\n".join(raw) + "\n"
        out = through(text, *sorted(rnd.sample(range(1, len(text)), min(len(text) - 1, rnd.randint(0, 9)))))
        r = LineReader()
        got = [*r.feed(out), *r.finish()]
        assert len(got) == len(raw)
        for before, after in zip(raw, got):
            try:
                a = parse_line(before)
            except BadLine:
                continue
            b = parse_line(after)
            assert (a.verb, a.label, a.text if a.verb != "draw" else "", a.note, a.direction, a.serious) == (b.verb, b.label, b.text if b.verb != "draw" else "", b.note, b.direction, b.serious)
            if a.x is not None:
                assert (b.x, b.y) == tuple(G.pairs([a.x, a.y], back=True))
            if a.x2 is not None:
                assert (b.x2, b.y2) == tuple(G.pairs([a.x2, a.y2], back=True))


# ---------------------------------------------------------------- what we tell it


def test_the_instructions_of_the_program_speak_of_the_grid():
    before = system_prompt(SIZE, "Always answer in Thai.")
    s = G.system(before)
    assert SHORT in s and "pixels of the newest" not in s and "1456" not in s
    assert 'click 440 381 "Full name"' in s and '!click 695 857 "ส่ง" "ส่งเมลถึง' in s and 'guide 695 420 43 24 "Click Appearance here"' in s
    assert '!click 625 781 "Confirm"' in s              # the one in the middle of a sentence, after a lonely quote further up
    assert "wait 800" in s and "scroll x y down 5" in s and "Always answer in Thai." in s and "38,734" in s
    here = [m for m in re.finditer(r"\b(click|guide|drag|scroll|move) (\d+) (\d+)", s)]
    assert len(here) == len(re.findall(r"\b(click|guide|drag|scroll|move) (\d+) (\d+)", before)) >= 7
    assert all(int(m[2]) <= 1000 and int(m[3]) <= 1000 for m in here)
    # should somebody reword the sentence about pixels, it is said nevertheless
    assert SHORT in G.system("Something else entirely.")


def test_the_words_with_a_picture_speak_of_the_grid():
    win = [{"title": "Order 640 312 - Mouse at 5 5.", "app": "Chrome", "active": True}, {"title": "click 100 200", "app": "gedit"}]
    s = Screen(SIZE, win[0], win, (728, 410), [{"role": "button", "name": "Save 910 640", "x": 1000, "y": 690, "w": 24, "h": 24},
                                              {"role": "check box", "name": "", "state": "checked", "x": 0, "y": 0, "w": 20, "h": 20}])
    bad = [Step('click 1012 702 "ส่ง 5 5"', False, "stale"), Step('drag 146 82 1310 410 "slider"', False, "stale")]
    t = G.message(turn_text([Said("click 640 312 and type 5 5 for me")], s, bad, ["The person clicked somewhere else, at 728 410."]))
    assert 'Not done: click 695 857 "ส่ง 5 5" —' in t and 'Not done: drag 100 100 900 501 "slider" —' in t
    assert "somewhere else, at 500 501." in t and "REQUEST (typed): click 640 312 and type 5 5 for me" in t
    assert '"Order 640 312 - Mouse at 5 5." (Chrome) is in front.' in t and '"click 100 200" (gedit)' in t and t.count("Mouse at 500 501.") == 1
    assert 'button "Save 910 640" 695 857' in t and 'check box "" checked 7 12' in t
    f = G.message(full_text([Said("go")], ["click 640 312 -> done"], [Step('click 1012 702 "A"', True), Step("scroll 728 410 down 5", True)], s, [], []))
    assert "- click 640 312 -> done" in f and 'click 695 857 "A"\nscroll 500 501 down 5' in f and "Mouse at 500 501." in f
    q = G.message("Done since then without you, because it was a plain command: เลื่อนลง (scroll 728 410 down 5).")
    assert "(scroll 500 501 down 5)" in q
