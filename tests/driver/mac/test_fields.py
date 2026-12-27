"""Text that has not arrived in the field which was clicked never passes for written. The pages here show what Chrome and Safari showed on a real Mac."""
import threading
import time
from types import SimpleNamespace

import pytest

from khubin.driver.stop import Refused

from . import standin
from .test_hands import Rig

ROLE, WHO = "AXRole", "AXFocusedUIElement"


@pytest.fixture(scope="module")
def m():
    with standin.macos() as modules:
        yield modules


class Element:
    def __init__(self, page, role, box=(400, 300, 300, 40), shows=lambda text: text, up=None):
        self.page, self.role, self.box, self.shows, self.up, self.text, self.caret, self.marked = page, role, box, shows, up, "", 0, 0


class Page:
    """A program with fields. The mouse is at 500, 400 or where it has been put; `late`: seconds until a click counts, `then`: what
    has the keyboard as soon as something was typed."""

    def __init__(self, m, s, monkeypatch):
        self.s, self.body, self.has_keys, self.below, self.late, self.then, self.asked, self.busy, self.forgets = s, Element(self, "AXWebArea"), None, None, 0.0, None, 0, 0, False
        api = m.fields.ax
        for name in ("get", "several", "letters", "at", "settable"):
            monkeypatch.setattr(api, name, getattr(self, name), raising=False)
        monkeypatch.setattr(m.fields, "WAKES", 0.3)
        monkeypatch.setattr(m.fields, "ARRIVES", 0.2)
        m.fields._silent.clear()
        self.NoAnswer = api.NoAnswer

    def field(self, **about):
        self.below = Element(self, about.pop("role", "AXTextField"), **about)
        self.s.pointer = 500.0, 320.0
        if self.late:
            self.has_keys = self.body
            threading.Timer(self.late, lambda: setattr(self, "has_keys", self.below)).start()
        else:
            self.has_keys = self.below
        return self.below

    def reads(self, el):
        """What the page makes of the keys so far."""
        typed = self.s.text().split("\t")[0]
        return el.shows(typed) if typed else ""

    def several(self, el, names):
        self.asked += 1
        if self.busy:
            self.busy -= 1
            raise self.NoAnswer
        n = len(self.now(el).encode("utf-16-le")) // 2
        if "AXSelectedTextRange" not in names:
            return {"AXPosition": el.box[:2], "AXSize": el.box[2:]}
        return {k: v for k, v in {ROLE: el.role, "AXSubrole": None, "AXSelectedTextRange": (n - el.marked if not self.s.posted else n, el.marked if not self.s.posted else 0),
                                  "AXNumberOfCharacters": n, "AXPosition": el.box[:2], "AXSize": el.box[2:]}.items() if v is not None}

    def now(self, el):
        if el is not self.has_keys and el is not self.below:
            return el.text
        new = self.reads(el)
        return "" + new if new and self.forgets else (el.text[:len(el.text) - el.marked] if new else el.text) + new

    def get(self, el, name):
        return {WHO: self.s.posted and self.then or self.has_keys}.get(name) if not isinstance(el, Element) else {ROLE: el.role, "AXParent": el.up}.get(name)

    def letters(self, el, start, length):
        return self.now(el).encode("utf-16-le")[2 * start:2 * (start + max(0, length))].decode("utf-16-le")

    def at(self, within, x, y): return self.below
    def settable(self, el, name): return True


@pytest.fixture
def page(m, monkeypatch):
    standin.S.__init__()
    return Page(m, standin.S, monkeypatch)


class Clicks(Rig):
    """The text goes into the field that was clicked just before."""
    def types(self, text, click=True, pid=10):
        if click:
            x, y = standin.S.pointer
            at = round(x * 2), round(y * 2)
            for pressed in (True, False):
                self.hand.button("left", pressed, at)
            standin.S.posted.clear()
            self._hands.clicked = self._hands.clicked[0], pid
        super().types(text)


@pytest.fixture
def rig(m, page):
    return Clicks(m)


def refused(rig, text):
    with pytest.raises(Refused) as e:
        rig.types(text)
    assert e.value.code == "garbled"
    return str(e.value)


@pytest.mark.parametrize("shows", [lambda t: t, lambda t: f"{t[:3]}-{t[3:]}", lambda t: t.replace('"', "“") + " and what the program proposes"])
@pytest.mark.parametrize("text", ["0812345678", 'น้ำผึ้ง "hello" 👍🏽', "%"])
def test_text_that_has_arrived_costs_no_time(rig, page, text, shows):
    page.field(shows=shows)
    begun = time.monotonic()
    rig.types(text)
    assert time.monotonic() - begun < 0.1 and page.asked == 2, "asked once before and once after"


def test_text_that_got_lost_is_said(rig, page):
    """Chrome at its very first start: the form was saved empty, and Khubin said that it was done."""
    page.field(shows=lambda t: "")
    assert "not stand in the field" in refused(rig, "0812345678")


def test_what_the_program_has_made_of_it_is_said(rig, page):
    page.field(shows=lambda t: t[:5])
    assert "'abcde' stands there instead of 'abcdefgh'" in refused(rig, "abcdefgh")


def test_a_long_text_may_take_its_time(rig, page):
    begun = time.monotonic()
    page.field(shows=lambda t: t[:int(200 * (time.monotonic() - begun))])
    rig.types("x" * 80)
    assert time.monotonic() - begun > 0.35


def test_only_the_new_text_is_looked_at_and_handed_on(rig, page):
    f = page.field(shows=lambda t: t[:2])
    f.text, f.marked = "their own letter, old", 3
    said = refused(rig, "new words")
    assert "'ne' stands" in said and "letter" not in said


def test_a_field_that_is_clicked_late_gets_all_of_it(rig, page):
    """The page is still busy: it would give the first letters to whatever had the keyboard before."""
    page.late = 0.1
    f = page.field()
    begun = time.monotonic()
    rig.types("hello")
    assert time.monotonic() - begun >= 0.09 and page.now(f) == "hello"


@pytest.mark.parametrize("instead, box", [("AXWebArea", (0, 0, 1000, 800)), ("AXButton", (400, 100, 300, 40)), ("AXTextField", (400, 250, 300, 40))])
def test_a_click_that_never_counts_types_nothing(rig, page, instead, box):
    """A list of suggestions lay over the field in Chrome, and the phone number went into the field for the name."""
    page.field()
    page.has_keys = Element(page, instead, box)
    assert "nothing was typed" in refused(rig, "0812345678") and not page.s.posted
    for how in ("tab", "another program"):
        if how == "tab":
            rig.presses("Tab")
        page.s.posted.clear()
        begun = time.monotonic()
        rig.types("hello", click=how != "tab", pid=11)
        assert time.monotonic() - begun < 0.2 and page.s.text() == "hello", f"after {how} the keyboard may be elsewhere on purpose"


def test_what_changes_a_field_waits_for_it_too(rig, page):
    page.late = 0.1
    page.field()
    rig.hand.button("left", True, (1000, 640))
    rig.hand.button("left", False, (1000, 640))
    rig.presses("cmd+a")
    assert page.has_keys is page.below
    page.below.shows = lambda t: ""
    page.s.posted.clear()
    with pytest.raises(Refused):
        rig.types("lost", click=False)
    page.has_keys = page.body
    rig.hand.button("left", True, (1000, 640))
    rig.hand.button("left", False, (1000, 640))
    page.s.posted.clear()
    with pytest.raises(Refused):
        rig.presses("BackSpace")
    assert not page.s.posted
    rig.presses("Escape")
    assert page.s.posted, "that may be for what is in the way"


def test_a_field_within_the_clicked_one_is_the_right_one(rig, page):
    page.field(role="AXComboBox")
    page.has_keys = Element(page, "AXTextField", (400, 305, 60, 30))
    begun = time.monotonic()
    rig.types("hello")
    assert time.monotonic() - begun < 0.2 and page.s.text() == "hello"


def test_what_is_written_over_need_not_be_marked_yet_for_accessibility(rig, page):
    """Chrome told of the cmd+a only after the next text had come."""
    f = page.field()
    f.text = "0812345678"
    page.forgets = True
    rig.types("0812345679")


def test_a_busy_program_is_waited_for(rig, page):
    page.field()
    page.busy = 3
    rig.types("hello")
    assert page.s.text() == "hello"
    page.busy = 10**6
    page.s.posted.clear()
    begun = time.monotonic()
    rig.types("hello", pid=11)
    assert time.monotonic() - begun < 0.1, "nothing was clicked there: a browser that is starting gets its address at once"


def test_with_a_tab_the_field_that_was_left_is_looked_at(rig, page):
    page.field(shows=lambda t: t[:2])
    page.then = Element(page, "AXTextField", (400, 400, 300, 40))
    assert "'on' stands there instead of 'one'" in refused(rig, "one\ttwo\t")


def test_what_accessibility_cannot_tell_is_no_mistake(rig, page):
    """The hidden field of an editor that draws its text itself; a line that was sent; a code with a field for every digit; nothing at all."""
    page.field(shows=lambda t: "")
    page.has_keys = Element(page, "AXTextArea", (500, 319, 1, 16), lambda t: "")
    rig.types("let x = 1")
    page.has_keys = page.below
    page.s.posted.clear()
    rig.types("hello\n")
    page.s.posted.clear()
    page.s.pointer = 500.0, 321.0
    page.then = Element(page, "AXTextField", (440, 300, 30, 40))
    rig.types("123456")
    page.then = page.has_keys = None                    # a program that does not say what has the keyboard
    page.s.posted.clear()
    rig.types("hello")


def test_a_field_that_never_says_anything_is_not_believed_twice(rig, page):
    f = page.field(shows=lambda t: "")
    refused(rig, "one")
    begun = time.monotonic()
    rig.types("two")
    assert time.monotonic() - begun < 0.15
    f.shows = lambda t: t
    rig.types("three")
    f.shows = lambda t: ""
    refused(rig, "four")


def test_a_terminal_and_another_computer_are_not_asked(m, page):
    page.field(shows=lambda t: "")
    rig = Rig(m)
    rig.names = ("com.apple.Terminal",)
    rig.types("ls")
    assert not page.asked
