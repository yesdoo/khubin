"""What the core says and what the pages say, and who hears of it."""
import pytest

from khubin import __version__
from khubin.core.settings import DEFAULTS
from khubin.ui.app import ASIDE, FROM_BAR, App
from khubin.ui.system import Pointer
from khubin.ui.words import words

from .pretend import Core, system

CAPSULE = {"x": 142, "y": 10, "w": 300, "h": 44, "r": 22}
LEFT = {"id": 1, "x": 0, "y": 0, "w": 3840, "h": 2160, "scale": 2.0}
RIGHT = {"id": 7, "x": 3840, "y": 300, "w": 1920, "h": 1200, "scale": 1.0}
RING = {"op": "circle", "x": 960, "y": 130, "r": 20, "label": ""}


@pytest.fixture
def bar(app):
    """What the page of the bar hears and says."""
    return app.bar.page.view


# ---------------------------------------------------------------- beginning


def test_the_core_is_told_the_windows_and_the_scale(app, core, bar):
    app.from_core({"id": 7, "m": "hello", "p": {}})
    ids = core.answers[7]
    assert ids["ready"] is True and ids["scale"] == 2.0 and ids["version"] == __version__
    assert [ids[n] for n in ("bar", "overlay", "settings")] == [app.bar.host.id, app.glass.host.id, app.panel.host.id]
    assert ids["others"] == app.kit.others and len({*ids["others"], ids["bar"], ids["overlay"], ids["settings"]}) == 4
    assert core.got("ready")[-1] == {k: v for k, v in ids.items() if k != "ready"}


def test_a_question_nobody_understands_gets_an_answer_too(app, core):
    app.from_core({"id": 8, "m": "alive"})                                              # how the core feels our pulse
    assert core.refused == {8: "bad"}


def test_nonsense_from_the_core_does_no_harm(app, core, tell, capfd):
    for event, p in (("mark", {}), ("state", {}), ("pointer", {"x": "a"}), ("settings", {}), ("warp", {}), ("history", {}), ("aside", {}), ("screen", {})):
        tell(event, **p)
    log = capfd.readouterr().err
    assert log.count("unexpected") >= 6 and "'warp', which the ui does not know" in log
    tell("say", text="still here")
    assert app.bar.page.view.got("say") == [{"text": "still here"}]


# ---------------------------------------------------------------- opening and closing


def test_the_shortcut_opens_it_ready_to_type(app, bar, tell, kit):
    tell("show", focus=True)
    assert app.bar.host.visible() and bar.got("open")[-1] == {"focus": True, "age": 0, "opening": 1} and kit.overviews_left == 1
    bar.says("want_focus", age=0)                                                       # the page decides whether it wants to write
    assert app.bar.host.focused and app.bar.host.wishes == [0] and bar.got("focused")[-1] == {"on": True, "back": False}
    assert app.conn.got("keyboard") == [{"on": True}]                                   # on a Mac the driver cannot see that


def test_who_has_just_started_us_may_have_gone_on_with_something_else(app, bar, tell, kit):
    tell("show", focus=True, age=1.5)
    assert kit.overviews_left == 0
    app.bar.host.generous = False                                                       # the system knows that they have, and refuses
    bar.says("want_focus", age=1.5)
    assert app.bar.host.wishes == [1.5] and not app.bar.host.focused and bar.got("focused") == [{"on": False}]
    kit.turn(2000)
    assert bar.got("focused")[1:] == [{"on": False, "back": False}]                     # the page must not wait for letters for ever


def test_it_goes_when_the_page_has_faded_out(app, bar, tell):
    tell("show", focus=False)
    tell("hide")
    assert bar.got("shut") and app.bar.host.visible()
    bar.says("gone", opening=1)
    assert not app.bar.host.visible()


def test_an_old_goodbye_does_not_close_what_was_opened_again(app, bar, tell):
    tell("show", focus=False)
    tell("hide")
    tell("show", focus=False)
    bar.says("gone", opening=1)
    assert app.bar.host.visible()
    bar.says("gone", opening=2)
    assert not app.bar.host.visible()


def test_the_keyboard_is_given_back(app, bar, tell):
    tell("show", focus=True)
    bar.says("want_focus")
    app.bar.host.loses_keyboard(back=True)                                              # the system borrows it
    assert bar.got("focused")[-1] == {"on": False, "back": True}
    app.bar.host._grant()
    bar.says("drop_focus")
    assert not app.bar.host.focused and bar.got("focused")[-1] == {"on": False, "back": False}


def test_what_the_person_does_reaches_the_core_unchanged(app, core, bar):
    for name in sorted(FROM_BAR):
        bar.says(name, a=1)
        assert core.got(name) == [{"a": 1}]
    bar.says("copy", text="claude auth login")
    assert app.kit.copied == ["claude auth login"] and not core.got("copy")


# ---------------------------------------------------------------- a page that breaks down


def test_the_bar_comes_back_as_it_was(app, bar, tell):
    tell("settings", values={"language": "en", "hotkey": "super+j", "position": "left"}, options={}, open=False)
    tell("state", state="confirm", text="x", sub="3")
    tell("confirm", id="c", title="Send it?")
    tell("ask", id="a", text="Who?")
    tell("close_card", id="a")
    tell("mic", on=True, available=True, **{"from": "phone"})
    tell("usage", used=0.5)
    tell("theme", accent="#112233")
    tell("show", focus=True)
    bar.dies()
    bar.says("ready")
    told = dict(bar.told)
    assert told["words"]["language"] == "en" and told["words"]["words"] == words("en") and told["hotkey"] == {"text": "super+j"}
    assert told["state"]["text"] == "x" and told["confirm"]["id"] == "c" and "ask" not in told
    assert told["mic"] == {"on": True, "available": True, "from": "phone"} and told["usage"] == {"used": 0.5}
    assert told["colours"] == {"accent": "#112233"} and told["open"]["focus"] is False and told["anchor"] == {"at": 0.0}


def test_the_bar_knows_that_it_asks_something(app, tell):
    """A menu of another program would swallow the click on our button."""
    tell("confirm", id="c", title="Delete it?")
    assert app.bar.host.asking
    tell("close_card", id="older")
    assert app.bar.host.asking
    tell("close_card", id="c")
    assert not app.bar.host.asking


@pytest.mark.parametrize("on,rest", [(True, "listening"), (False, "idle")])
def test_when_the_window_of_the_start_takes_a_problem_over_the_bar_still_shows_an_open_microphone(app, bar, tell, on, rest):
    tell("mic", on=on, available=True, **{"from": ""})
    tell("state", state="error", text="Khubin is not connected to an AI yet")
    tell("welcome_window", open=True, aside=False)
    assert bar.got("state")[-1] == {"state": rest, "text": "", "sub": ""}


# ---------------------------------------------------------------- drawings


def test_the_sentence_opens_where_it_hides_nothing(app, bar, tell, kit):
    tell("show", focus=False)
    bar.says("shape", rects=[CAPSULE])
    assert app.glass.page.view.got("avoid")[-1]["rects"] == [{**CAPSULE, "x": 810, "y": 42}]        # notes keep clear of it
    tell("mark", ops=[RING])
    kit.turn(1000)
    (room,) = app.glass.page.view.got("avoid")[-1]["rects"]
    assert app.bar.host.at[0] != 668 and not room["x"] < 960 < room["x"] + room["w"]
    bar.says("shape", rects=[{**CAPSULE, "w": 460}])
    assert app.glass.page.view.got("avoid")[-1]["rects"] == [room]                      # it may still grow so far
    tell("unmark")
    kit.turn(5000)
    assert app.bar.host.at[0] == 668 and app.glass.page.view.got("unmark")


def test_the_last_small_x_brings_the_bar_back_too(app, tell, kit):
    tell("show", focus=False)
    tell("mark", ops=[RING])
    page = app.glass.page.view
    page.says("empty", on=False)
    kit.turn(1000)
    page.says("empty", on=True)
    kit.turn(5000)
    assert app.bar.host.at[0] == 668 and not app.glass.host.visible()


def test_the_card_does_not_run_away_from_the_hand_that_wants_to_press_it(app, tell, kit):
    """The arrowhead goes when the question comes. The page says "nothing is drawn" just before it hears of the ring: 3 s later the bar went home over the ring."""
    tell("show", focus=False)
    page = app.glass.page.view
    page.says("empty", on=False, marks=0)
    tell("state", state="confirm")
    tell("mark", ops=[RING])
    page.says("empty", on=True, marks=0)
    page.says("empty", on=False, marks=1)
    kit.turn(1000)
    there = app.bar.host.at
    kit.turn(9000)
    assert app.bar.host.at == there != (668, there[1]) and app.glass.host.visible()
    page.says("empty", on=True, marks=1)
    kit.turn(5000)
    assert app.bar.host.at[0] == 668 and not app.glass.host.visible()


@pytest.mark.parametrize("state,moving,removable", [
    ("idle", False, True), ("thinking", True, False), ("acting", True, False), ("confirm", False, False), ("paused", False, True)])
def test_the_ai_never_finds_a_small_x(app, tell, state, moving, removable):
    tell("state", state=state)
    assert app.glass.page.view.got("mode")[-1] == {"moving": moving, "removable": removable}


def test_the_pointer_of_the_ai(app, tell):
    tell("pointer", x=5, y=6, kind="click", label="Send")
    assert app.glass.page.view.got("pointer") == [{"x": 5, "y": 6, "kind": "click", "label": "Send"}] and app.glass.host.visible()


# ---------------------------------------------------------------- settings


def test_the_settings_window_is_told_everything_when_it_opens(app, tell):
    tell("usage", used=0.5)
    tell("remote", on=True)
    tell("settings", values={"language": "en", "position": "center"}, options={"mics": []}, open=True)
    page = app.panel.page.view
    page.says("ready")
    told = dict(page.told)
    assert {"words", "settings", "usage", "remote"} <= set(told) and app.panel.host.text == words("en")["settings"]
    assert told["settings"]["values"]["language"] == "en"
    assert told["settings"]["options"]["version"] == __version__ and told["settings"]["options"]["log"].endswith("khubin.log")
    assert told["settings"]["options"]["usual"] == DEFAULTS, "the way back to the usual values has them from the one place where they stand"


def test_who_turns_speech_into_words_goes_both_ways(app, core, tell):
    tell("hearing", chosen="own", trouble="")                                           # before the window is there
    tell("settings", values={"language": "en"}, options={}, open=True)
    page = app.panel.page.view
    page.says("ready")
    assert page.got("hearing")[-1] == {"chosen": "own", "trouble": ""}
    tell("hearing", chosen="openrouter", trouble="It does not answer")
    assert page.got("hearing")[-1]["chosen"] == "openrouter"
    page.says("hearing", press="way", value="own")
    assert core.got("hearing") == [{"press": "way", "value": "own"}]


def test_a_changed_setting_counts_at_once(app, core, bar, tell):
    tell("settings", values={"language": "en", "position": "center"}, options={}, open=True)
    page = app.panel.page.view
    page.says("ready")
    page.says("set", key="position", value="left")
    page.says("set", key="hotkey", value="super+k")
    assert app.bar.host.at[0] == 66 and bar.got("hotkey")[-1] == {"text": "super+k"}
    assert core.got("set") == [{"key": "position", "value": "left"}, {"key": "hotkey", "value": "super+k"}]
    page.says("close")
    assert not app.panel.host.visible()


def test_the_list_of_programs_may_take_its_time(app, tell, kit):
    tell("settings", values={"language": "en"}, options={}, open=True)
    page = app.panel.page.view
    page.says("ready")
    page.says("programs")
    assert not page.got("programs")
    kit.turn(1000)
    assert [p["items"][0]["id"] for p in page.got("programs")] == ["org.example.Files"]
    page.says("programs")
    page.says("close")
    kit.turn(1000)                                                                      # nobody is there any more to hear it
    assert page.closed and len(page.got("programs")) == 1


def test_a_place_chosen_by_hand_is_a_setting(app, core, bar, tell, kit):
    tell("settings", values={"language": "en", "position": "center"}, options={}, open=False)
    kit.mouse = Pointer(830, 64, True)
    bar.says("drag", grip=20, width=300)
    kit.mouse = Pointer(1700, 64, False)
    kit.turn(20)
    assert core.got("set") == [{"key": "position", "value": "right"}]
    kit.mouse = Pointer(1690, 64, False)
    bar.says("drag", grip=20, width=300)
    kit.turn(20)
    assert len(core.got("set")) == 1                                                    # still the same


def test_a_shortcut_that_is_taken_is_also_said_where_it_was_chosen(app, bar, tell):
    tell("settings", values={"language": "en"}, options={}, open=True)
    app.panel.page.view.says("ready")
    tell("say", text=words("en")["hotkey_taken"])
    assert app.panel.page.view.got("refused") == [{"key": "hotkey"}] and bar.got("say")


def test_another_language_everywhere_at_once(app, bar, tell, kit):
    thai = dict(kit.menu)
    tell("language", code="en")
    assert bar.got("words")[-1]["language"] == app.glass.page.view.got("words")[-1]["language"] == "en" and app.panel.host.text == "Settings"
    assert set(kit.menu) == {"open", "open_settings", "quit"} and all(kit.menu[k] != thai[k] for k in thai)
    before = len(bar.got("words"))
    tell("language", code="en")
    assert len(bar.got("words")) == before


def test_the_icon_opens_the_bar_as_the_shortcut_does(app, core, kit):
    for name in kit.menu:
        kit.act(name)
    assert [e for e, _ in core.events if e != "ready"] == ["wanted", "open_settings", "quit"]


def test_the_keys_have_the_names_of_this_computer(core, kit, monkeypatch):
    monkeypatch.setattr(system.Keys, "NAMES", {"super": "Cmd"})
    app = App(Core(), kit, system)
    app.bar.page.view.says("ready")
    assert app.bar.page.view.got("words")[-1]["keys"] == {"super": "Cmd"}


# ---------------------------------------------------------------- the screen


def test_the_core_hears_of_another_scale(app, core, kit):
    kit.change(scale=1.0)
    kit.change(scale=1.0)
    assert core.got("scale") == [{"scale": 1.0}]


def test_bar_and_drawings_go_to_the_monitor_in_use(app, core, tell, kit):
    tell("screen", **LEFT)
    assert app.bar.host.at == (668, 32) and app.glass.host.size == (1920, 1080)         # where they were
    app.bar.take_input([CAPSULE])
    tell("screen", **RIGHT)
    assert app.bar.host.at == (668, 32) and app.glass.host.size == (1920, 1200)         # always counted from the corner of the one in use
    assert app.glass.page.view.got("size")[-1] == {"w": 1920, "h": 1200} and app.bar.host.rects == [CAPSULE]
    assert kit.monitor == RIGHT and core.got("scale") == [{"scale": 1.0}]
    tell("screen", **{**RIGHT, "id": 8, "w": 1280, "h": 800})
    assert app.bar.host.at == ((1280 - 584) // 2, 32)


def test_the_same_monitor_again_changes_nothing(app, tell):
    tell("screen", **RIGHT)
    app.bar.host.moves.clear()
    before = len(app.glass.page.view.told)
    tell("screen", **RIGHT)
    assert not app.bar.host.moves and len(app.glass.page.view.told) == before


def test_the_clicks_of_the_ai_go_through_everything_of_ours(app, core, bar, tell, kit):
    tell("show", focus=False)
    bar.says("shape", rects=[CAPSULE])
    tell("mark", ops=[RING])
    app.glass.page.view.says("spots", rects=[{"x": 1, "y": 1, "w": 26, "h": 26}])
    x, y = app.bar.host.at[0] + 200, 60
    assert app.bar.host.takes(x, y)
    tell("aside", n=1, on=True)
    assert not app.bar.host.takes(x, y) and app.glass.host.rects == [] and core.got("aside_done") == [{"n": 1}]
    bar.says("shape", rects=[{**CAPSULE, "w": 400}])                                    # it changes in the middle of the click
    assert not app.bar.host.takes(x, y)
    tell("aside", n=2, on=False)
    assert app.bar.host.takes(x, y) and len(app.glass.host.rects) == 1 and core.got("aside_done") == [{"n": 1}, {"n": 2}]


def test_the_ai_never_writes_into_the_bar(app, core, bar, tell, kit):
    """On a Mac nobody else can take the keyboard from it: the answer comes when it has gone."""
    host = app.bar.host
    tell("show", focus=True)
    bar.says("want_focus")
    tell("aside", n=1, on=True)
    assert not host.focused and core.got("aside_done") == [{"n": 1}] and core.got("keyboard") == [{"on": True}, {"on": False}]
    host.lingers = 60
    bar.says("want_focus")
    tell("aside", n=2, on=True)
    kit.turn(50)
    assert host.focused and len(core.got("aside_done")) == 1
    kit.turn(10)
    assert not host.focused and core.got("aside_done")[1:] == [{"n": 2}] and bar.got("focused")[-1] == {"on": False, "back": False}
    bar.says("want_focus")
    host.loses_keyboard()                                                               # nobody has asked for that
    assert len(core.got("aside_done")) == 2


def test_who_does_not_wait_any_longer_gets_one_answer(app, core, bar, tell, kit):
    tell("show", focus=True)
    bar.says("want_focus")
    app.bar.host.lingers = 900
    tell("aside", n=1, on=True)
    tell("aside", n=2, on=False)
    assert not app.bar.host.through and core.got("aside_done") == []                   # the bar still has the keyboard: writing now would be too early
    kit.turn(1000)
    assert core.got("aside_done") == [{"n": 2}] and not app.bar.host.focused
    tell("aside", n=3, on=False)
    assert core.got("aside_done")[1:] == [{"n": 3}]


def test_the_end_of_a_wish_does_not_wait_for_a_person_who_writes(app, core, bar, tell):
    tell("show", focus=True)
    bar.says("want_focus")
    tell("aside", n=1, on=False)
    assert core.got("aside_done") == [{"n": 1}] and app.bar.host.focused


def test_a_driver_that_dies_in_a_click_does_not_leave_a_dead_bar(app, bar, tell, kit):
    tell("show", focus=False)
    bar.says("shape", rects=[CAPSULE])
    tell("aside", n=1, on=True)
    kit.turn(ASIDE / 2)
    tell("aside", n=2, on=True)                                                         # another click: the time begins anew
    kit.turn(ASIDE - 1)
    assert not app.bar.host.takes(860, 60)
    kit.turn(1)
    assert app.bar.host.takes(860, 60)


def test_everything_comes_to_rest(app, bar, tell, kit):
    """A program that is open all day must do nothing when nothing happens."""
    tell("show", focus=True)
    tell("state", state="acting")
    tell("mark", ops=[RING])
    tell("pointer", x=5, y=6, kind="click", label="")
    tell("state", state="done")
    tell("unmark")
    tell("aside", n=1, on=True)
    tell("aside", n=2, on=False)
    tell("hide")
    kit.turn(60_000)
    assert kit.waiting() == 0


def test_a_shortcut_that_belongs_to_the_ui(app, core, bar, kit, tell):
    """On a Mac. The core says all settings again whenever one of them has changed: the system is asked only for a new shortcut."""
    tell("settings", values={"language": "en", "hotkey": "ctrl+super+j"}, options={}, open=True)
    assert kit.shortcut == "ctrl+super+j" and not core.got("hotkey")
    kit.press_it()
    assert core.got("hotkey") == [{}]
    kit.foreign = {"super+space"}
    app.panel.page.view.says("ready")
    app.panel.page.view.says("set", key="hotkey", value="super+space")
    assert kit.shortcut == "ctrl+super+j" and bar.got("say") == [{"text": words("en")["hotkey_taken"]}] and app.panel.page.view.got("refused") == [{"key": "hotkey"}]
    tell("settings", values={"language": "en", "hotkey": "super+space"}, options={}, open=False)
    assert len(bar.got("say")) == 1
    kit.foreign = set()                                 # they have closed that program, and choose the same one again
    app.panel.page.view.says("set", key="hotkey", value="super+space")
    assert kit.shortcut == "super+space"
    app.panel.page.view.says("set", key="hotkey", value="super+alt+k")
    assert kit.shortcut == "super+alt+k" and len(bar.got("say")) == 1
