"""Starting programs and bringing them to the front, on the desktop of pretend.py."""
import threading

import pytest

from khubin.driver import apps as module
from khubin.driver.apps import Apps, NoApp

from .pretend import until


@pytest.fixture
def notes(desk):
    """A program that takes a moment to show its window."""
    desk.install("notes", "My notes")
    desk.starts = lambda p, addresses: desk.later(0.3, lambda: desk.open("A page", app="My notes"))
    return Apps(desk.system)


def shown(desk):
    with desk.now():
        return [w.title for w in desk.wins]


def test_started_and_the_next_time_only_shown(desk, notes):
    assert notes.launch("my notes") == {"name": "My notes", "id": "notes", "already_running": False, "window_comes": True}
    until(lambda: "A page" in shown(desk))
    desk.open("Something else")
    assert notes.launch("my notes") == {"name": "My notes", "id": "notes", "already_running": True, "window_comes": False}
    assert shown(desk) == ["A page", "Something else"] and desk.started == [("notes", (), False)] and desk.keys_at == desk.wins[0].id


def test_asked_twice_while_it_is_still_starting(desk, notes):
    desk.starts = lambda p, addresses: None                     # it takes for ever
    first, second = notes.launch("my notes"), notes.launch("my notes")
    assert len(desk.started) == 1 and first == second and first["window_comes"]
    notes._begun["notes"] -= module.ON_ITS_WAY                  # nothing has come for a while: try again
    notes.launch("my notes")
    assert len(desk.started) == 2


def test_closed_and_asked_for_again(desk, notes):
    notes.launch("my notes")
    until(lambda: "A page" in shown(desk))
    until(lambda: "notes" not in notes._begun)
    desk.wins[0].close()
    assert notes.launch("my notes")["window_comes"] and len(desk.started) == 2


def test_one_more_window(desk, notes):
    desk.open("A page", app="My notes")
    assert notes.launch("new my notes") == {"name": "My notes", "id": "notes", "already_running": True, "window_comes": True}
    assert desk.started == [("notes", (), True)]


@pytest.mark.parametrize("trouble", ["gone", "ends at once"])
def test_one_that_does_not_start_is_not_on_its_way(desk, trouble):
    desk.install("notes", "My notes", exec=trouble)
    apps = Apps(desk.system)
    for n in (1, 2):
        if trouble == "gone":
            with pytest.raises(NoApp):
                apps.launch("my notes")
        else:
            apps.launch("my notes")
            until(lambda: "notes" not in apps._begun)
            assert len(desk.started) == n


@pytest.mark.parametrize("meanwhile", ["nothing", "they type", "they turn to something else"])
def test_a_window_that_comes_without_the_keyboard_is_given_it(desk, notes, meanwhile):
    """The person has asked for this program and would write into the one behind it; but not when they are busy there."""
    desk.open("Behind")
    others = set(threading.enumerate())
    desk.starts = lambda p, addresses: desk.later(0.3, lambda: desk.open("Shy", app="My notes", keys=False))
    typed = []
    notes.launch("my notes", lambda screen: (screen.active(), len(typed)))
    if meanwhile == "they type":
        typed.append("a")
    elif meanwhile == "they turn to something else":
        desk.open("Another")
    until(lambda: "Shy" in shown(desk))
    until(lambda: not any(t.name == "app comes" for t in set(threading.enumerate()) - others), 5)           # nobody waits for it any more
    assert (desk.win(desk.keys_at).title == "Shy") is (meanwhile == "nothing")


def test_one_that_has_the_keyboard_but_lies_below_another_comes_up(desk, notes):
    """Chrome, over a window of Files: the keyboard was Chrome's, but Files went on covering the page, for us as well."""
    desk.open("Files")
    desk.our_bar()
    others = set(threading.enumerate())
    desk.starts = lambda p, addresses: desk.later(0.3, lambda: desk.open("A page", app="My notes", front=False))
    notes.launch("my notes", lambda screen: screen.active())
    until(lambda: "A page" in shown(desk) and not any(t.name == "app comes" for t in set(threading.enumerate()) - others), 5)
    assert shown(desk) == ["bar", "A page", "Files"]


def test_of_several_the_one_they_have_chosen_then_the_open_one_then_the_first(desk):
    for id_ in ("first", "second", "third"):
        desk.install(id_, f"{id_} browser", categories="WebBrowser")
    apps = Apps(desk.system)
    assert apps.launch("browser")["id"] == "first"
    desk.open("A page", app="third browser")
    assert apps.launch("browser") == {"name": "third browser", "id": "third", "already_running": True, "window_comes": False}
    desk.chosen["https"] = "second"
    assert apps.find("browser", 1)[0]["id"] == apps.launch("browser")["id"] == "second"


def test_the_overview_is_closed_first(desk, notes):
    desk.overview = True
    notes.launch("my notes")
    assert not desk.overview


def test_an_address_opens_in_the_window_of_the_browser(desk):
    desk.install("browser", "Browser", categories="WebBrowser")
    apps = Apps(desk.system)
    assert apps.open_url("example.com")["window_comes"]
    desk.open("A page", app="Browser")
    desk.open("In front")
    assert apps.open_url("example.com/ก") == {"name": "Browser", "id": "browser", "already_running": True, "window_comes": False}
    assert desk.started == [("browser", ("https://example.com",), False), ("browser", ("https://example.com/%E0%B8%81",), False)] and desk.wins[0].title == "A page"


def test_no_browser_no_address(desk):
    with pytest.raises(NoApp):
        Apps(desk.system).open_url("example.com")


def test_what_is_installed_later_is_found(desk, notes):
    with pytest.raises(NoApp) as e:
        notes.launch("other thing")
    desk.install("other", "Other thing", "Etwas anderes")
    assert notes.launch("etwas anderes")["id"] == "other" and e.value.suggestions == []


def test_every_screen_is_closed_again(desk, notes):
    notes.find("notes")
    notes.launch("my notes")
    until(lambda: "A page" in shown(desk))
    until(lambda: not desk.screens)
