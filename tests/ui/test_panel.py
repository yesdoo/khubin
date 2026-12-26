"""The settings window: when its page is there, and choosing a shortcut in it."""
import pytest

from khubin.ui.panel import LAST_WORDS, LOOK, ON_THEIR_WAY, Panel

from .pretend import Kit, system


@pytest.fixture
def said() -> list:
    return []


@pytest.fixture
def panel(kit: Kit, said) -> Panel:
    p = Panel(kit, system, lambda name, data: said.append((name, data)), lambda: said.append("fill"))
    p.open("Settings")
    p.page.view.says("ready")
    said.clear()
    return p


def recorded(panel) -> dict:
    return panel.page.view.got("recorded")[-1]


def test_the_window_exists_from_the_start_but_its_page_only_while_it_is_open(kit, said):
    p = Panel(kit, system, lambda name, data: None, lambda: said.append("fill"))
    assert p.host.id and not p.host.visible() and p.host.view is None
    p.send("state", state="idle")                                                       # nobody is there to hear it
    p.open("Settings")
    view = p.host.view
    assert p.host.visible() and p.host.text == "Settings" and view.name == "settings" and view.ink and not view.exact and said == ["fill"]
    p.close()
    assert not p.host.visible() and p.host.view is view and not view.closed
    kit.turn(LAST_WORDS)
    assert p.host.view is None and view.closed and p.page is None


def test_closing_lets_the_page_say_its_last_words(panel, kit, said):
    view = panel.page.view
    panel.host.closed()                                                                 # the x of the window
    assert view.got("closing") == [{}] and ("recording", {"on": False}) in said
    view.says("set", key="instructions", value="typed but not saved yet")
    assert ("set", {"key": "instructions", "value": "typed but not saved yet"}) in said


def test_opened_again_at_once_it_keeps_its_page(panel, kit, said):
    view = panel.page.view
    panel.close()
    kit.turn(LAST_WORDS - 50)
    panel.open("Settings")
    kit.turn(5000)
    assert panel.host.view is view and not view.closed and panel.host.visible() and "fill" not in said


def test_opened_while_it_is_open_it_comes_to_the_front(panel, said):
    panel.host.has_keyboard = False
    panel.open("Settings")
    assert panel.host.active() and "fill" not in said


# ---------------------------------------------------------------- choosing a shortcut


def test_a_good_shortcut_is_taken(panel, kit, said):
    panel.record(True)
    assert panel._keys.on and said == [("recording", {"on": True})]
    panel._keys.press("ctrl", "alt", "k")
    held = [(p["held"], p["done"], p["problem"], p["on"]) for p in panel.page.view.got("recorded")]
    assert held == [(["ctrl"], "", "", True), (["ctrl", "alt"], "", "", True), ([], "ctrl+alt+k", "", False)]
    assert not panel._keys.on and len(said) == 1
    kit.turn(ON_THEIR_WAY)                                                              # the driver has heard these keys too
    assert said[1:] == [("recording", {"on": False})] and kit.waiting() == 0


@pytest.mark.parametrize("keys,problem", [(["j"], "hotkey_alone"), (["shift", "j"], "hotkey_alone"), (["ctrl", "c"], "hotkey_common"), (["super", ""], "hotkey_bad_key"),
                                          (["super", "l"], "hotkey_in_use")])
def test_a_bad_one_is_explained_and_it_goes_on_listening(panel, keys, problem):
    panel.record(True)
    panel._keys.press(*keys)
    assert (recorded(panel)["problem"], recorded(panel)["done"]) == (problem, "") and panel._keys.on
    assert recorded(panel)["held"] == [k for k in keys if k]                            # so that they see what they have pressed
    panel._keys.press("super", "k")
    assert recorded(panel)["done"] == "super+k"


def test_escape_keeps_the_old_one_but_can_be_part_of_a_new_one(panel):
    panel.record(True)
    panel._keys.press("escape")
    assert recorded(panel) == {"held": [], "done": "", "problem": "", "on": False} and not panel._keys.on
    panel.record(True)
    panel._keys.press("ctrl", "escape")
    assert recorded(panel)["done"] == "ctrl+escape"


def test_a_key_that_was_let_go_does_not_count(panel):
    panel.record(True)
    panel._keys._heard("ctrl", True)
    panel._keys._heard("ctrl", False)
    panel._keys.press("super", "k")
    assert recorded(panel)["done"] == "super+k"


def test_where_the_super_key_copies_it_is_common(kit, monkeypatch):
    """On a Mac Super is Cmd: a bar that opens with Cmd+C would take copying away from every program."""
    monkeypatch.setattr(system.Keys, "COMMAND", "super")
    p = Panel(kit, system, lambda name, data: None, lambda: None)
    p.open("Settings")
    p.page.view.says("ready")
    p.record(True)
    for keys, problem in ((["super", "c"], "hotkey_common"), (["super", "shift", "n"], "hotkey_common"), (["ctrl", "c"], "hotkey_common"), (["super", "alt", "c"], "")):
        p._keys.press(*keys)
        assert recorded(p)["problem"] == problem, keys


def test_where_a_key_with_alt_alone_writes_something_it_is_no_shortcut(kit, monkeypatch):
    """On a Mac Option and J write a sign, and no shortcut can be made of that, nor of Shift and F5."""
    monkeypatch.setattr(system.Keys, "HOLD", ("super", "ctrl"))
    p = Panel(kit, system, lambda name, data: None, lambda: None)
    p.open("Settings")
    p.page.view.says("ready")
    for keys, problem in ((["alt", "j"], "hotkey_alone"), (["alt", "shift", "j"], "hotkey_alone"), (["shift", "f5"], "hotkey_alone"), (["ctrl", "alt", "j"], "")):
        p.record(True)
        p._keys.press(*keys)
        assert recorded(p)["problem"] == problem, keys


def test_when_another_program_holds_the_keyboard_it_says_so(panel, kit, said):
    panel._keys.busy = True
    panel.record(True)
    assert recorded(panel) == {"held": [], "done": "", "problem": "hotkey_busy", "on": False}
    assert said == [("recording", {"on": False})] and kit.waiting() == 0


def test_who_goes_to_another_window_gets_the_keyboard_back(panel, kit, said):
    panel.record(True)
    kit.turn(LOOK * 5)
    assert panel._keys.on
    panel.host.has_keyboard = False
    kit.turn(LOOK)
    assert not panel._keys.on and recorded(panel)["on"] is False and said[-1] == ("recording", {"on": False}) and kit.waiting() == 0


@pytest.mark.parametrize("how", ["another section", "closed"])
def test_leaving_ends_it(panel, kit, said, how):
    panel.record(True)
    panel.record(False) if how == "another section" else panel.close()
    assert not panel._keys.on and said[-1] == ("recording", {"on": False})
    kit.turn(1000)
    assert kit.waiting() == 0
