"""A yes for an entry of a menu, on the desktop of pretend.py. The click with which the person gives it closes the menu, so it has to be opened
again. It may never reach another entry, another row, or something that has changed since the question."""
import pytest

from .pretend import PAPER

MARKED, LIT = 0xFF9DC3F5, 0xFFB7D9FF


class List:
    """A window with rows, each with a menu, as in a file manager."""

    def __init__(self, desk):
        self.desk, self.window = desk, desk.open("Invoices", app="Files")
        self.rows, self.entries, self.marked, self.menus = ["1041 Suan Mali", "1042 Baan Rim Nam", "1043 Khao Hom"], ["Open", "Rename", "Delete"], [], []
        self.did, self.opened, self.lit = [], 0, False
        self.window.asked_for_menu = self.menu_of
        self.draw()

    def draw(self):
        self.window.remove()
        for i, row in enumerate(self.rows):
            self.window.add(row, 10, 50 + 40 * i, w=500, h=40, paper=(LIT if self.lit else MARKED) if row in self.marked else PAPER)
        self.window.add("Actions", 10, 250, does=lambda: self.open(self.entries, "all", 60, 300))
        self.window.add("New", 200, 250, does=self.new)

    def new(self):
        self.rows.append(f"10{44 + len(self.rows)} New")
        self.draw()
        self.open(self.entries, "new", 260, 300)

    def menu_of(self, part):
        if part and part.name in self.rows:
            self.marked = [part.name]
            self.draw()
            _, x, y = self.desk.on(*self.desk.pointer)
            self.open(self.entries, part.name, x, y)

    def open(self, entries, of, x, y):
        self.opened += 1
        menu = self.desk.open("menu", app="Files", rect=(x, y, 220, 30 * len(entries)), kind="menu")
        for i, entry in enumerate(entries):
            menu.add(entry, 0, 30 * i, w=220, h=30, lights_up=MARKED, does=lambda entry=entry: self.choose(entry, of, menu))
        self.menus.append(menu)

    def choose(self, entry, of, menu):
        if entry == "More":
            return self.open(["Copy", "Delete for good"], of, menu.x + 220, menu.y + 20)
        self.did.append((entry, of))
        self.close()

    def close(self):
        for menu in self.menus:
            menu.close()
        self.menus.clear()


@pytest.fixture
def files(desk):
    return List(desk)


@pytest.fixture
def t(desk, files, talk):
    return talk(desk)


def step(t, verb, window, name):
    """The AI looks, goes there and clicks."""
    t.look()
    here = t.at(window.middle(name))
    t.act("aim", **here)
    t.act(verb, aimed=True, **here)
    return here


def asks(t, files, entry="Delete"):
    """The AI looks and goes to an entry; the person is asked, and their yes closes the menu. Returns the click that is to follow."""
    t.look()
    here = t.at(files.menus[-1].middle(entry))
    t.act("aim", **here)
    t.call("remember", frame=t.frame["frame"], **here)
    return here


def test_a_yes_that_has_closed_the_menu_counts_once(t, desk, files):
    step(t, "right", files.window, "1042 Baan Rim Nam")
    here = asks(t, files)
    files.close()
    desk.person.goes(1200, 80)
    t.act("click", **here)
    assert files.did == [("Delete", "1042 Baan Rim Nam")] and files.opened == 2 and not files.menus
    t.refusal(lambda: t.act("click", **here))
    assert len(files.did) == 1 and files.opened == 2, "it has been used"


def test_a_menu_that_is_still_open_is_not_opened_again(t, files):
    """They have said it, or on their phone."""
    step(t, "right", files.window, "1042 Baan Rim Nam")
    t.act("click", **asks(t, files))
    assert files.did == [("Delete", "1042 Baan Rim Nam")] and files.opened == 1


def test_a_menu_that_is_only_fading_away_is_not_clicked(t, desk, files):
    """On a Mac it may still be seen 0.4 s after their click on our card. A click on it then would choose nothing, or go through it to the row below."""
    step(t, "right", files.window, "1042 Baan Rim Nam")
    here = asks(t, files)
    for part in files.menus[-1].parts:
        part.does = None
    desk.later(0.3, files.close)
    t.act("click", **here)
    assert files.did == [("Delete", "1042 Baan Rim Nam")] and files.opened == 2


def swapped(files, desk):
    files.rows[0], files.rows[1] = files.rows[1], files.rows[0]


def one_more(files, desk):
    files.rows.insert(0, "1040 Rai Cha")


def one_letter(files, desk):
    files.rows[2] = "1043 Khao Hon"


def other_entries(files, desk):
    files.entries = ["Open", "Delete", "Delete all"]


def other_entry_above(files, desk):
    files.entries[0] = "Opem"


def another_window(files, desk):
    desk.open("Payments", rect=(80, 40, 640, 420))


def moved(files, desk):
    files.window.change(y=files.window.y + 40)


@pytest.mark.parametrize("change", [swapped, one_more, one_letter, other_entries, other_entry_above, another_window, moved])
def test_the_yes_is_only_for_what_they_saw(t, desk, files, change):
    step(t, "right", files.window, "1042 Baan Rim Nam")
    here = asks(t, files)
    files.close()
    change(files, desk)
    files.draw()
    assert t.refusal(lambda: t.act("click", **here)) == "menu_gone"
    assert files.did == [] and not any(w.kind == "menu" and w.clicks for w in desk.wins)


def test_the_row_itself_may_have_another_light(t, files):
    """Files shows the row whose menu is open a little lighter when that is opened once more."""
    step(t, "right", files.window, "1042 Baan Rim Nam")
    here = asks(t, files)
    files.close()
    files.lit = True
    t.act("click", **here)
    assert files.did == [("Delete", "1042 Baan Rim Nam")]


@pytest.mark.parametrize("lit", [False, True])
def test_what_is_marked_behind_the_menu_counts_too(t, files, lit):
    """"Delete" means all rows that are marked, and a menu says nothing of how many these are."""
    step(t, "right", files.window, "1042 Baan Rim Nam")
    here, menu_of = asks(t, files), files.menu_of

    def with_another(part):
        menu_of(part)
        files.marked.append("1043 Khao Hom")
        files.draw()
    files.window.asked_for_menu, files.lit = with_another, lit
    files.close()
    assert t.refusal(lambda: t.act("click", **here)) == "menu_gone" and files.did == []


def test_what_cannot_be_seen_in_our_pictures_is_not_taken_for_the_same(t, files):
    """On a Mac every window of a Python is missing in them, on Windows those of some programs are black."""
    step(t, "right", files.window, "1042 Baan Rim Nam")
    files.menus[-1].change(drawn=False)
    t.look()
    here = t.at(files.menus[-1].middle("Delete"))
    t.act("aim", **here)
    t.call("remember", frame=t.frame["frame"], **here)
    files.close()
    assert t.refusal(lambda: t.act("click", **here)) == "menu_gone" and files.did == []


def test_the_last_of_two_menus_is_the_one(t, files):
    step(t, "right", files.window, "1041 Suan Mali")
    files.close()
    step(t, "right", files.window, "1043 Khao Hom")
    here = asks(t, files)
    files.close()
    t.act("click", **here)
    assert files.did == [("Delete", "1043 Khao Hom")] and files.opened == 3


def test_a_menu_beside_a_menu(t, files):
    files.entries[2] = "More"
    step(t, "right", files.window, "1041 Suan Mali")
    step(t, "click", files.menus[-1], "More")
    here = asks(t, files, "Delete for good")
    files.close()
    t.act("click", **here)
    assert files.did == [("Delete for good", "1041 Suan Mali")] and files.opened == 4


def test_a_button_that_only_opens_a_menu(t, files):
    step(t, "click", files.window, "Actions")
    here = asks(t, files)
    files.close()
    t.act("click", **here)
    assert files.did == [("Delete", "all")] and files.opened == 2


def test_a_button_that_does_more_is_not_pressed_twice(t, files):
    step(t, "click", files.window, "New")
    here, rows = asks(t, files), list(files.rows)
    files.close()
    assert t.refusal(lambda: t.act("click", **here)) == "menu_gone" and files.rows == rows and files.did == []


@pytest.mark.parametrize("between", ["a key", "a newer request"])
def test_a_menu_that_nobody_knows_how_to_open(t, files, between):
    """It may be theirs, or the AI came to it with the keyboard. What the AI has clicked before has nothing to do with it."""
    step(t, "click", files.window, "Actions")
    if between == "a key":
        t.act("key", text="down")
    else:
        t.new_gen()
    here = asks(t, files)
    files.close()
    assert t.refusal(lambda: t.act("click", **here)) == "menu_gone" and files.opened == 1 and files.did == []


def test_a_stop_ends_it_half_way(t, files):
    step(t, "right", files.window, "1042 Baan Rim Nam")
    here = asks(t, files)
    files.close()
    files.window.asked_for_menu = lambda part: None             # the program does not answer
    answer = t.acting("click", **here)
    t.new_gen()
    assert t.refusal(answer) == "cancelled" and files.did == []
