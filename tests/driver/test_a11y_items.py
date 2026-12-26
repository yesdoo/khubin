"""Choosing and naming, without any program."""
import pytest

from khubin.driver import a11y_items as items
from khubin.driver.a11y_items import PROMPT, REVEAL, Item, as_element, called, choose, find_secrets, merge, sounds_secret, tidy, uncovered
from khubin.driver.a11y_roles import R, S


def thing(role, name="", box=(0, 0, 100, 40), st=S.SENSITIVE | S.SHOWING, popup=False, n=[0]):
    n[0] += 1
    return Item((":1.1", f"/x/{n[0]}"), role, st, name, box, popup=popup)


@pytest.mark.parametrize("text,short", [
    ("  Send \n now ", "Send now"), ("x" * 80, "x" * 59 + "…"), (None, ""), ("￼￼", ""), ("a￼b", "a b"), ("Main menu Main menu", "Main menu"), ("ha ha", "ha"), ("ส่งเลย", "ส่งเลย"),
])
def test_tidy(text, short):
    assert tidy(text) == short and len(tidy(text)) <= 60


def test_names_without_decoration():
    assert called(R.ENTRY, "Name: ") == "Name" and called(R.BUTTON, "Name:") == "Name:"
    assert called(R.TAB, "Inbox - Mail - Memory usage - 25.8 MB") == "Inbox - Mail" and called(R.TAB, "ราคา - การใช้หน่วยความจำ - 1.2 GB") == "ราคา" and called(R.TAB, "A - B") == "A - B"


@pytest.mark.parametrize("role,name,secret", [
    (R.PASSWORD, "", True), (R.ENTRY, "Password", True), (R.TEXT, "Passphrase for the key", True), (R.ENTRY, "รหัสผ่าน", True), (R.ENTRY, "PIN", True), (R.ENTRY, "New passcode", True), (R.ENTRY, "CVV", True),
    (R.ENTRY, "Search passwords", False), (R.ENTRY, "ค้นหารหัสผ่าน", False), (R.ENTRY, "Name", False), (R.ENTRY, "รหัสสินค้า", False), (R.ENTRY, "Spinning", False), (R.ENTRY, "Passport number", False), (R.BUTTON, "Password", False),
])
def test_sounds_secret(role, name, secret):
    assert sounds_secret(role, name) is secret


@pytest.mark.parametrize("text,asks", [
    ("$ sudo ls\n[sudo] password for malee: ", True), ("Enter passphrase for key '/home/x/.ssh/id_rsa': ", True), ("Password:", True), ("รหัสผ่าน: ", True), ("Password: \n$ ls\nfile", False),
    ("$ echo password", False), ("the password: is long\n$ ", False), ("", False),
])
def test_a_terminal_that_asks(text, asks):
    assert bool(PROMPT.search(text)) is asks


@pytest.mark.parametrize("name,yes", [("Show Password", True), ("Hide password", True), ("Show Text", True), ("แสดงรหัสผ่าน", True), ("Show", False), ("Show more", False), ("Password", False)])
def test_the_button_that_shows_a_password(name, yes):
    assert bool(REVEAL.search(name)) is yes


def test_a_button_that_shows_the_text_gives_its_field_away():
    field, other = thing(R.TEXT, "Key", (0, 0, 400, 60)), thing(R.TEXT, "City", (0, 100, 400, 60))
    find_secrets([field, other, thing(R.BUTTON, "Show Password", (340, 10, 40, 40))], nested=True)
    assert field.secret and not other.secret and as_element(field)["role"] == "password field"


def test_what_a_nameless_field_of_gtk4_holds_is_not_read():
    nameless, named, elsewhere = (thing(R.TEXT, n, st=S.EDITABLE | S.SENSITIVE) for n in ("", "City", ""))
    find_secrets([nameless, named], nested=True)
    find_secrets([elsewhere], nested=False)
    assert not nameless.st & S.EDITABLE and named.st & S.EDITABLE and elsewhere.st & S.EDITABLE


def test_states():
    say = lambda role, st, text=None: as_element(_with(thing(role, "x", st=st), text))["state"]
    on = S.SENSITIVE
    assert say(R.ENTRY, on | S.FOCUSED | S.EDITABLE, "abc") == 'focused "abc"' and say(R.ENTRY, on, "") == "empty" and say(R.BUTTON, 0) == "disabled"
    assert say(R.CHECK_BOX, on | S.CHECKED) == "checked" and say(R.TOGGLE, on | S.PRESSED) == "pressed" and say(R.TAB, on | S.SELECTED | S.CHECKED) == "selected"
    assert say(R.COMBO_BOX, on | S.EXPANDED, "Bangkok") == 'expanded "Bangkok"' and say(R.ENTRY, S.READ_ONLY, "1") == 'read-only "1"' and say(R.TERMINAL, 0) == ""


def _with(i, text):
    i.text = text
    return i


def test_menus_come_first_and_the_rest_in_reading_order():
    a, b, c, m = thing(R.BUTTON, "a", (500, 0, 50, 20)), thing(R.BUTTON, "b", (0, 4, 50, 20)), thing(R.LINK, "c", (0, 300, 50, 20)), thing(R.MENU_ITEM, "m", (0, 400, 50, 20), popup=True)
    assert [i.name for i in choose([a, b, c, m], 10)] == ["m", "b", "a", "c"]


def test_the_most_useful_are_kept():
    many = [thing(R.LINK, f"link {i}", (0, 40 * i, 90, 30)) for i in range(200)] + [thing(R.BUTTON, "Star", (900, 40 * i, 30, 30)) for i in range(100)]
    field, focused, gone = thing(R.ENTRY, "Search", (0, 7000, 90, 30)), thing(R.LINK, "here", (0, 7100, 90, 30), S.SENSITIVE | S.FOCUSED), thing(R.BUTTON, "Off", (0, 1, 9, 9), 0)
    kept = [i.name for i in choose([*many, field, focused, gone], 20)]
    assert len(kept) == 20 and {"Search", "here", "link 0", "link 5"} <= set(kept) and kept.count("Star") < 5
    assert choose([], 5) == [] and choose(many, 0) == []


def test_what_is_hidden():
    under, beside, entry = thing(R.BUTTON, "under", (10, 10, 20, 20)), thing(R.BUTTON, "beside", (200, 10, 20, 20)), thing(R.MENU_ITEM, "entry", (10, 10, 50, 20), popup=True)
    assert [i.name for i in uncovered([under, beside, entry], [(0, 0, 100, 100)], [])] == ["beside", "entry"]
    assert [i.name for i in uncovered([under, beside, entry], [], [(0, 0, 100, 100)])] == ["beside"]        # another window hides menus too


def test_the_same_thing_twice():
    link, text = thing(R.LINK, "", (0, 0, 100, 20)), thing(R.LIST_ITEM, "", (0, 0, 101, 20), S.SELECTABLE | S.SENSITIVE | S.SELECTED)
    page = merge([text, link])
    assert len(page) == 1 and page[0].role == R.LINK and page[0].st & S.SELECTED
    assert len(merge([link, thing(R.BUTTON, "", (0, 100, 100, 20))])) == 2


def test_boxes():
    assert items.overlap((0, 0, 10, 10), (5, 5, 10, 10)) == (5, 5, 5, 5) and items.overlap((0, 0, 10, 10), (20, 0, 5, 5))[2] == 0
    assert items.inside((0, 0, 10, 10), 9.9, 0) and not items.inside((0, 0, 10, 10), 10, 0)
