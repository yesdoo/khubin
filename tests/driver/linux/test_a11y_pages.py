"""Searching web pages, with a stand-in for the browser: big pages, late answers, and browsers that cannot search."""
from types import SimpleNamespace

import pytest

from khubin.driver.a11y_items import Item
from khubin.driver.a11y_roles import R, S
from khubin.driver.linux import a11y_pages as pages
from khubin.driver.linux import a11y_tree as tree
from khubin.driver.linux.a11y_bus import Patient, Pause
from khubin.driver.linux.a11y_pages import MOST, SOME, Pages, Thing, sort_out

READY = S.SHOWING | S.SENSITIVE


class Browser:
    """A page of `count` links below each other, 20 px each, in a window that is 1000 px high."""

    def __init__(self, count, seconds=0.0, able=True):
        self.count, self.seconds, self.able = count, seconds, able          # `seconds`: how long it takes to go through them all
        self.searched, self.now, self.late = [], 0.0, []
        self.job = SimpleNamespace(late=False, left=lambda: 0.14 - self.now)

    def answer(self, call):
        _, path, interface, method, _, args = call
        n = int(path.rsplit("/", 1)[1]) if path[-1].isdigit() else -1
        if method == "GetMatches":
            most = int(args[2])
            self.searched.append(most)
            return [(":1", f"/{i}") for i in range(min(most, self.count))] if self.able else None
        return {"GetRole": R.LINK, "GetState": [READY, 0], "GetExtents": (10, 20 * n, 100, 20), "Get": f"link {n}"}[method]

    def run(self, work):
        """Drive one look to its end, as Job does. A search that takes longer than it is waited for is answered afterwards."""
        self.now = 0.0
        answers = None
        while True:
            try:
                batch = work.send(answers)
            except StopIteration as end:
                for keep, found in self.late:
                    keep(0, found)
                self.late.clear()
                return end.value
            answers = [None] * len(batch)
            if self.job.late or not batch or isinstance(batch, Pause):
                continue
            answers = [self.answer(c) for c in batch]
            if isinstance(batch, Patient):
                took = self.seconds if len(answers[0] or ()) < int(batch[0][5][2]) else 0.001     # it has found enough: it stops
                if took > batch.seconds:
                    self.late.append((batch.keep, answers[0]))
                    self.now += batch.seconds
                    answers = [None]
                else:
                    self.now += took
                    batch.keep(0, answers[0])


@pytest.fixture
def clock(monkeypatch):
    """Time that only passes when the stand-in says so."""
    c = SimpleNamespace(base=100.0, browser=None)
    monkeypatch.setattr(pages.time, "monotonic", lambda: c.base + (c.browser.now if c.browser else 0.0))
    return c


def page():
    top = tree.Surface((":1", "/w"), 0, 0, 1.0, (0, 0, 1000, 1000))
    window = tree.Node((":1", "/w"), None, top)
    window.raw, window.box = (0, 0, 1000, 1000), (0, 0, 1000, 1000)
    n = tree.Node((":1", "/page"), window, top)
    n.role, n.raw, n.box, n.st = R.WEB, (0, 0, 1000, 1000), (0, 0, 1000, 1000), READY
    return n


class Reader:
    def __init__(self, *found):
        self.tree, self.popups, self.walked = tree.Tree([], list(found), []), [], []

    def read_below(self, nodes):
        self.walked += nodes
        yield []


def look(known, browser, reader, clock):
    clock.base += 1
    clock.browser = browser

    def work():
        items = yield from known.items(browser.job, reader)
        yield from known.search_on(browser.job)
        return [i.name for i in items]
    return browser.run(work())


def test_a_small_page_is_searched_once(clock):
    known, browser, reader = Pages(), Browser(20, 0.002), Reader(page())
    assert look(known, browser, reader, clock) == [f"link {n}" for n in range(20)] and browser.searched == [SOME]
    browser.count = 25
    assert len(look(known, browser, reader, clock)) == 25 and browser.searched == [SOME, MOST]


def test_a_middling_page_is_there_at_the_first_look(clock):
    """50 of its links are in sight, but the search for some does not end before the 60th."""
    known, browser, reader = Pages(), Browser(400, 0.02), Reader(page())
    assert len(look(known, browser, reader, clock)) == 50 and browser.searched == [SOME, MOST]
    look(known, browser, reader, clock)
    assert browser.searched == [SOME, MOST, MOST]                          # known to be cheap: straight to all of it


def test_a_giant_page_shows_some_things_at_once_and_all_a_look_later(clock):
    known, browser, reader = Pages(), Browser(450, 0.5), Reader(page())
    top = reader.tree.pages[0]
    top.box = top.raw = top.up.box = top.up.raw = (0, 0, 1000, 20_000)
    top.up.clip = top.box
    assert len(look(known, browser, reader, clock)) == SOME                 # the other search came too late
    assert len(look(known, browser, reader, clock)) == 450
    before = list(browser.searched)
    assert before.count(MOST) == 1                                          # half a second of work: not again so soon
    clock.base += 10
    assert len(look(known, browser, reader, clock)) == 450 and browser.searched.count(MOST) == 2


def test_a_look_that_is_late_does_not_blind_the_next(clock):
    known, browser, reader = Pages(), Browser(20), Reader(page())
    browser.job.late = True
    assert look(known, browser, reader, clock) == [] and not browser.searched
    browser.job.late = False
    assert len(look(known, browser, reader, clock)) == 20


def test_a_browser_that_cannot_search_is_walked(clock):
    known, browser, reader = Pages(), Browser(20, able=False), Reader(page())
    assert look(known, browser, reader, clock) == [] and reader.walked == reader.tree.pages
    look(known, browser, reader, clock)
    assert browser.searched == [SOME]


def test_pages_of_a_program_that_has_ended_are_forgotten(clock):
    known, browser, reader = Pages(), Browser(5), Reader(page())
    look(known, browser, reader, clock)
    known.forget(":1")
    assert not known._known


def thing(role, name, box, st=READY, n=[0]):
    n[0] += 1
    return Thing((":1", f"/t{n[0]}"), role, st, name, box)


def test_a_dialog_hides_what_comes_before_it():
    under, beside, dialog, inside = thing(R.BUTTON, "under", (100, 100, 50, 20)), thing(R.BUTTON, "beside", (900, 0, 50, 20)), thing(R.DIALOG, "", (50, 50, 400, 300)), thing(R.BUTTON, "OK", (60, 60, 50, 20))
    found = sort_out(page(), [under, beside, dialog, inside], [])
    assert [(i.name, i.popup) for i in found] == [("beside", False), ("OK", True)]


def test_only_an_open_list_shows_its_entries():
    closed, chosen = thing(R.COMBO_BOX, "Theme", (600, 300, 100, 40)), thing(R.MENU_ITEM, "Auto", (400, 270, 100, 11), READY | S.SELECTED)      # Chrome's idea of its place is an old one
    menu = thing(R.MENU_ITEM, "Copy", (10, 10, 100, 20))
    assert [i.name for i in sort_out(page(), [closed, chosen, menu], [])] == ["Theme", "Copy"]
    assert [i.name for i in sort_out(page(), [closed, chosen, menu], [(400, 260, 100, 300)])] == ["Theme", "Auto", "Copy"]


def test_a_part_of_a_table_is_only_listed_when_it_can_be_chosen():
    cell, head, row = thing(R.CELL, "A1", (0, 0, 50, 20)), thing(R.COLUMN_HEADER, "Name", (0, 30, 50, 20)), thing(R.ROW, "Row", (0, 60, 50, 20), READY | S.SELECTABLE)
    sortable = thing(R.COLUMN_HEADER, "Date", (0, 90, 50, 20), READY | S.FOCUSABLE)
    assert [i.name for i in sort_out(page(), [cell, head, row, sortable], [])] == ["Row", "Date"]


class Points(Browser):
    """The same page, asked what lies at a point: `over` says what is there instead of the link."""

    def __init__(self, over, page_until=0, **more):
        super().__init__(10, 0.001, **more)
        self.over, self.page_until, self.asked = over, page_until, 0

    def answer(self, call):
        _, path, _, method, _, args = call
        if method == "GetAccessibleAtPoint":
            self.asked += 1
            n = int(args[1]) // 20
            return (":1", "/page") if self.asked <= self.page_until else (":1", f"/{self.over.get(n, n)}")
        if path == "/page" and method == "GetExtents":
            return (0, 0, 1000, 1000)
        if method == "GetExtents" and path == "/99":
            return (0, 40, 1000, 20)
        if method == "GetMatches" and int(args[2]) > MOST:
            return [(":1", f"/{i}") for i in range(100)]
        return super().answer(call)


def reachable(browser, clock):
    clock.browser = browser
    known, top = Pages(), page()
    known._known[top.ref] = k = pages.Known()
    k.all.took = 0.001
    items = [Item((":1", f"/{n}"), R.LINK, READY, f"link {n}", (10, 20 * n, 100, 20), page=top) for n in range(5)]
    return [i.name for i in browser.run(known.reachable(browser.job, items))]


def test_what_lies_under_a_banner_is_left_out(clock):
    assert reachable(Points({2: 99}), clock) == ["link 0", "link 1", "link 3", "link 4"]


def test_what_chrome_remembers_is_not_mistaken_for_a_cover(clock):
    """At first it names the whole page wherever it is asked; that hides nothing, and the banner is found all the same."""
    assert reachable(Points({2: 99}, page_until=6), clock) == ["link 0", "link 1", "link 3", "link 4"]
    assert reachable(Points({}, page_until=1000), clock) == [f"link {n}" for n in range(5)]
