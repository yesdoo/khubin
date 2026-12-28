"""The whole Driver API on the desktop of pretend.py: what the core asks and what it gets, with the driver's threads and its reader."""
import math
import time

import numpy as np
import pytest

from khubin.driver.keys import PACES, parse
from khubin.wire import WireError

from .pretend import ALONE, BLUE, GREY, PAPER, SLOW, Desk, until


@pytest.fixture
def page(desk):
    p = desk.open("Inbox", app="Mail")
    p.add("Send", 40, 60, does=lambda: p.add("Sent", 40, 300))
    p.add("Delete", 300, 60)
    p.add("Hans", 40, 120, paper=PAPER)
    return p


@pytest.fixture
def t(desk, page, talk):
    return talk(desk)


def after(seconds, f):
    time.sleep(seconds)
    return f()


# ------------------------------------------------------------------ hello and nonsense


def test_hello(t):
    assert t.hello == {"wm": "pretend", "layouts": ["us"], "screen": [1600, 1000], "scale": 2.0, "a11y": True, "version": t.hello["version"]}


def test_nonsense_is_refused(t):
    t.look()
    for what in (lambda: t.call("fly"), lambda: t.call("look", colour="blue"), lambda: t.act("teleport"), lambda: t.act("click", x=1, y=1, speed="supersonic"), lambda: t.act("key", text="hyperdrive"),
                 lambda: t.act("scroll", direction="inside"), lambda: t.settle("dancing"), lambda: t.act("click", x=5, y=5, frame=99), lambda: t.call("allow", what="everything")):
        assert t.refusal(what) == "bad"
    for x, y in ((5000, 10), (10, 2000), (-9, 5)):
        assert t.refusal(lambda: t.act("click", x=x, y=y)) == "off_screen"
    t.cast("nobody_knows_this")
    assert t.look()["frame"] == 2, "and it goes on after all that"


# ------------------------------------------------------------------ pictures


def test_a_look(t, desk, page):
    behind = desk.open("Notes", rect=(0, 0, 200, 200), front=False, keys=False)
    hidden = desk.open("Away", keys=False, front=False)
    hidden.change(minimised=True)
    desk.write_down()
    f = t.look(elements=True)
    k = f["k"]
    assert (f["frame"], f["size"]) == (1, [1310, 819]) and k == 1600 / 1310 and f["pointer"] == [round(400 / k), round(300 / k)]
    assert f["active"] == {"title": "Inbox", "app": "Mail", "rect": [round(v / k) for v in (200, 120, 1200, 760)]}
    assert [(w["title"], w["active"]) for w in f["windows"]] == [("Inbox", True), ("Notes", False)] and f["windows"][1]["rect"][2:] == [round(400 / k)] * 2
    send = next(e for e in f["elements"] if e["name"] == "Send")
    assert abs(send["x"] + send["w"] / 2 - page.middle("Send")[0] / k) <= 1 and abs(send["y"] + send["h"] / 2 - page.middle("Send")[1] / k) <= 1
    assert f["where"] == {"id": 0, "x": 0, "y": 0, "w": 1600, "h": 1000, "scale": 2.0} and set(f["ms"]) == {"grab", "under", "shrink", "encode", "elements"}
    assert max(abs(a - b) for a, b in zip(t.picture().getpixel((round(1200 / k), round(800 / k))), (255, 255, 255))) < 6 and behind.visible()


def test_our_bar_is_not_in_the_picture_nor_in_any_list(t, desk, page):
    clean = np.asarray((t.look(), t.picture())[1]).astype(int)
    bar, glass = desk.our_bar((200, 60, 400, 200)), desk.our_glass()
    bar.add("Listening", 40, 10)
    desk.keys_at = bar.id
    t.own(bar, glass=glass, scale=2)
    f = t.look()
    seen = np.asarray(t.picture()).astype(int)
    seen[245:300, 325:380] = clean[245:300, 325:380]                # our arrow beside the mouse stays in it
    assert np.abs(seen - clean).max() < 40 and [w["title"] for w in f["windows"]] == ["Inbox"] and f["active"]["title"] == "Inbox"


def test_enlarging_a_part_and_clicking_in_it(t, desk, page):
    bar, glass = desk.our_bar((100, 100, 400, 200)), desk.our_glass()
    t.own(bar, glass=glass)
    desk.go(*[v + 4 for v in page.middle("Send")])
    f = t.look()
    x, y = page.middle("Send")
    z = t.call("zoom", frame=f["frame"], rect=[round((x - 60) / f["k"]), round((y - 30) / f["k"]), 100, 50], max=[1280, 800])
    t.frame = z
    assert z["k"] == 1.0 and abs(z["origin"][0] * f["k"] - x + 60) < 3 and t.picture().size == tuple(z["size"])
    pixels = np.asarray(t.picture()).astype(int)
    assert not ((pixels[..., 0] > 220) & (pixels[..., 1] < 170) & (pixels[..., 2] < 90)).any(), "our own arrow lies on the button that is to be read"
    assert np.abs(pixels - np.array([0xE8, 0xEA, 0xED])).max(axis=2).min() < 8, "it shows our bar and not the button below"
    t.act("click", x=round(60 / z["k"]), y=round(30 / z["k"]), check=False)
    assert page.clicks == [("Send", "left", 1)]


def test_the_live_picture_comes_only_when_something_has_changed(t, desk, page):
    t.call("stream", on=True, fps=20, max=[800, 500], q=60)
    t.until(lambda: any(e == "frame" for e, _ in t.events))
    time.sleep(0.4)
    quiet = len(t.of("frame"))
    page.add("New", 40, 200)
    t.until(lambda: len([1 for e, _ in t.events if e == "frame"]) > quiet)
    t.call("stream", on=False)
    time.sleep(0.2)
    n = len(t.of("frame"))
    page.add("Newer", 40, 240)
    time.sleep(0.3)
    assert quiet == 1 and len(t.of("frame")) == n and t.of("frame")[0]["size"] == [800, 500] and t.of("frame")[0]["data"][:2] == b"\xff\xd8"


def test_large_changes_are_told_when_asked_for(t, page):
    t.cast("watch", clicks=False, changes=True)
    time.sleep(0.6)
    page.add("small", 40, 200)
    time.sleep(0.6)
    assert not t.of("changed")
    page.change(paper=BLUE)
    assert t.until(lambda: next((p for e, p in t.events if e == "changed"), None))["share"] > 0.3


def test_while_the_monitor_sleeps_there_is_no_picture_and_later_there_is(t, desk):
    desk.asleep = True
    assert t.refusal(t.look) == "error"
    desk.asleep = False
    assert t.look()["frame"]


# ------------------------------------------------------------------ clicks


def test_a_click_and_what_it_does(t, page):
    t.look()
    r = t.act("click", **t.at(page.middle("Send")))
    assert page.clicks == [("Send", "left", 1)] and r["at"] == list(t.at(page.middle("Send")).values()) and r["ms"] < 1500
    s = t.settle()
    assert s["settled"] and s["changed"] and page.part("Sent")


def test_kinds_of_clicks(t, page):
    t.look()
    for verb in ("double", "triple", "right", "middle"):
        t.act(verb, **t.at(page.middle("Hans")))
    assert page.clicks == [("Hans", "left", 1), ("Hans", "left", 2), ("Hans", "left", 1), ("Hans", "left", 2), ("Hans", "left", 3), ("Hans", "right", 1), ("Hans", "middle", 1)]


def test_something_else_is_there_now(t, page):
    t.look()
    page.alter("Send", name="Pay!")
    with pytest.raises(WireError) as e:
        t.act("click", **t.at(page.middle("Pay!")))
    assert e.value.code == "stale" and e.value.details == {"empty": False} and page.clicks == []
    t.act("click", check=False, **t.at(page.middle("Pay!")))
    assert page.clicks == [("Pay!", "left", 1)]


def test_it_is_told_when_nothing_was_there_in_the_picture(t, page):
    t.look()
    page.add("Confirm", 200, 200, 160, 60, paper=BLUE)
    with pytest.raises(WireError) as e:
        t.act("aim", **t.at(page.middle("Confirm")))
    assert e.value.details == {"empty": True}


def test_a_button_may_light_up_below_the_mouse_when_it_was_aimed_at(t, page):
    page.add("Big", 200, 200, 200, 80, lights_up=0xFF222222)
    t.look()
    here = t.at(page.middle("Big"))
    t.act("aim", **here)
    assert t.refusal(lambda: t.act("aim", x=here["x"] + 9, y=here["y"])) == "stale", "this place was not looked at before it lit up"
    t.act("move", x=5, y=5)
    t.act("aim", **here)
    t.act("click", aimed=True, **here)
    assert page.clicks == [("Big", "left", 1)]
    assert t.refusal(lambda: t.act("click", aimed=True, **here)) == "stale", "once"


def test_an_aim_is_not_believed_for_ever(t, page):
    page.add("Big", 200, 200, 200, 80, lights_up=0xFF222222)
    t.look()
    here = t.at(page.middle("Big"))
    t.act("aim", **here)
    assert after(1.0, lambda: t.refusal(lambda: t.act("click", aimed=True, **here))) == "stale" and page.clicks == []


ROWS = ("Suk Jai Ice Factory", "Suk San Ice Factory", "Phu Pha Tea Estate")


def table(page, rows):
    """As in web applications: the name of a row stands at its left, and at its right the same button in every row."""
    page.remove()
    for i, row in enumerate(rows):
        page.add(row, 10, 40 + 40 * i, paper=PAPER)
        page.add("Take", 500, 40 + 40 * i, does=lambda row=row: page.clicks.append((row, "", 0)))


def test_a_row_is_known_by_its_name_far_away_from_the_button(t, page):
    table(page, ROWS)
    t.look()
    here = t.at(page.middle("Take"))
    table(page, ("School of Huai Sai", *ROWS))
    assert t.refusal(lambda: t.act("aim", **here)) == t.refusal(lambda: t.act("click", **here)) == "stale" and page.clicks == []
    t.look()
    t.act("click", **here)
    assert ("School of Huai Sai", "", 0) in page.clicks


def test_nobody_is_asked_about_a_row_that_the_ai_has_not_seen_and_a_yes_is_for_that_row_only(t, page):
    table(page, ROWS)
    t.look()
    here, frame = t.at(page.middle("Take")), t.frame["frame"]
    t.act("aim", **here)
    t.call("remember", frame=frame, **here)
    table(page, ROWS[1:])
    assert t.refusal(lambda: t.call("remember", frame=frame, **here)) == "stale"
    assert t.refusal(lambda: t.act("click", **here)) == "stale"
    table(page, ROWS)
    t.look()
    t.act("aim", **here)
    t.call("remember", frame=t.frame["frame"], **here)
    t.act("click", **here)
    assert page.clicks == [("Take", "left", 1), (ROWS[0], "", 0)] or page.clicks == [(ROWS[0], "", 0), ("Take", "left", 1)]


def test_what_the_last_click_does_late_is_waited_for(t, page):
    """The AI saw a box that was still empty, and would click it empty again."""
    page.add("  ", 200, 200, 24, 24, paper=GREY)
    page.add("Dark roast", 232, 200, paper=PAPER)
    t.look()
    box = t.at(page.middle("  "))
    t.act("click", **box)
    t.look()
    page.alter("  ", paper=0xFF000000)
    assert t.refusal(lambda: t.act("click", check=True, x=box["x"] + 40, y=box["y"])) == "stale" and len(page.clicks) == 1


def test_what_moves_all_the_time_is_clicked_where_it_is_by_then(t, desk, page):
    page.remove()
    page.add("*#", 0, 0, 70, 60, paper=0xFFF2A51E, moves=lambda now: (260 + 60 * math.sin(now), 150 + 40 * math.cos(now)))
    t.act("move", x=5, y=5, frame=t.look()["frame"])
    ways = []
    for _ in range(6):
        t.settle()
        t.look()
        x, y = page.middle("*#")
        time.sleep(0.8)
        try:
            at = t.act("aim", **t.at((x, y)))["at"]
        except WireError as e:
            assert e.code == "stale"
            continue
        ways.append(math.hypot(at[0] * t.frame["k"] - x, at[1] * t.frame["k"] - y))
        mouse = t.call("look", elements=False)["pointer"]
        assert abs(mouse[0] - at[0]) <= 1 and abs(mouse[1] - at[1]) <= 1
    assert len(ways) >= 3 and max(ways) > 15, ways


def test_a_place_known_from_before_the_window_was_covered(t, desk, page):
    """The AI brings a window forward and clicks where it remembers a button, all in one answer."""
    t.look()
    above = desk.open("In front")
    above.change(paper=BLUE)
    t.look()
    above.close()
    t.act("click", **t.at(page.middle("Send")))
    assert page.clicks == [("Send", "left", 1)]


def test_a_very_old_picture_is_still_good_for_its_places(t, page):
    first = t.look()["frame"]
    for _ in range(5):
        t.look()
    page.alter("Send", name="Else")
    t.act("click", frame=first, **t.at(page.middle("Else")))
    assert page.clicks == [("Else", "left", 1)]


def test_the_ai_can_press_nothing_in_our_settings(t, desk, page):
    settings = desk.open("Settings of Khubin", "Khubin", (300, 200, 200, 100))
    settings.add("Never ask again", 5, 40)
    t.own(settings=settings)
    t.look()
    assert t.refusal(lambda: t.act("click", check=False, x=600, y=400)) == "own_window" and settings.clicks == []
    settings.framed = True
    assert t.refusal(lambda: t.act("scroll", check=False, x=600, y=400, direction="down")) == "own_window"


def test_drag_and_scroll(t, desk, page):
    t.look()
    a, b = t.at((400, 700)), t.at((900, 800))
    t.act("drag", x=a["x"], y=a["y"], x2=b["x"], y2=b["y"])
    downs = [d for d in desk.hand_did if d[0] in ("down", "up")]
    assert [d[0] for d in downs] == ["down", "up"] and max(abs(desk.pointer[0] - 900), abs(desk.pointer[1] - 800)) <= 1
    t.act("scroll", **t.at((800, 600)), direction="down", n=4)
    other = desk.open("In front", rect=(500, 300, 200, 100))
    desk.person.goes(20, 20)                                        # somewhere else: then in the middle of the window in front
    t.act("scroll", direction="up", n=2)
    assert page.wheel == ["down"] * 4 and other.wheel == ["up"] * 2


# ------------------------------------------------------------------ keys


def test_words_and_keys_go_to_the_window_in_front(t, desk, page):
    t.look()
    t.act("type", text="Dear Hans,\r\nสวัสดี 🙂\x07")
    t.act("key", text="ctrl+shift+t")
    t.act("key", text="tab", n=3)
    t.act("key", text="ctrl+k ctrl+s")
    start = time.monotonic()
    t.act("hold", text="shift", n=300)
    assert page.typed == "Dear Hans,\nสวัสดี 🙂" and page.strokes == ["Control_L+Shift_L+t", "Tab", "Tab", "Tab", "Control_L+k", "Control_L+s", "Shift_L"]
    assert time.monotonic() - start > 0.28 and desk.held == []


def test_a_window_that_closes_with_its_key_is_waited_for(t, desk, page):
    other = desk.open("Other")
    other.closes = 0.5
    t.look()
    t.act("key", text="alt+f4")
    t.settle("key", final=False)
    assert [w.title for w in desk.wins] == ["Inbox"]


@pytest.mark.parametrize("who", ["another window", "our bar"])
def test_nothing_is_typed_into_a_window_that_has_come_meanwhile(t, desk, page, who):
    bar = desk.our_bar()
    t.own(bar)
    t.look()
    text = "a long text " * 40
    typing = t.acting("type", text=text, speed="slow")
    until(lambda: page.typed)
    if who == "our bar":
        desk.keys_at, desk.says_active = bar.id, page.id            # the system says so only later
    else:
        bar = desk.open("Another")
    assert t.refusal(typing) == "stale" and 0 < len(page.typed) < len(text) and text.startswith(page.typed)
    assert len(bar.typed) == 0


def test_with_only_our_own_window_in_front_nothing_is_typed(t, desk, page):
    settings = desk.open("Settings of Khubin", "Khubin")
    page.change(minimised=True)
    t.own(settings=settings)
    t.look()
    assert [t.refusal(lambda: t.act(verb, text=text)) for verb, text in (("type", "hello"), ("key", "tab"), ("hold", "enter"))] == ["own_window"] * 3
    assert settings.typed == "" and settings.strokes == [] and t.refusal(lambda: t.act("key", text="super+d")) == ""       # that one is for the system


def test_the_program_gets_the_keyboard_back_from_our_bar_before_it_is_typed_into(t, desk, page):
    bar = desk.our_bar()
    t.own(bar)
    t.quiet()
    desk.keys_at = bar.id
    t.look()
    t.act("type", text="hello")
    assert page.typed == "hello" and bar.typed == ""
    desk.keys_at = bar.id
    assert t.call("give_back") == {"title": "Inbox", "app": "Mail"} and desk.keys_at == page.id


def test_keys_for_a_program_that_has_not_come_go_nowhere(t, desk, page):
    desk.install("slow", "Slowpoke")
    t.look()
    t.act("open", text="Slowpoke")
    assert t.refusal(lambda: t.act("type", text="for the slow program")) == "no_window" and page.typed == ""
    t.look()
    t.act("type", text="now it is meant")
    assert page.typed == "now it is meant"


# ------------------------------------------------------------------ programs


def test_opening_programs_and_addresses(t, desk, page):
    desk.install("org.calculator", "Calculator", "เครื่องคิดเลข")
    desk.install("browser", "Browser", categories="WebBrowser")
    desk.starts = lambda p, addresses: desk.later(0.3, lambda: desk.open("New", app=p.name))
    t.look()
    t.act("open", text="เครื่องคิดเลข")
    assert t.settle("open")["changed"] and t.look()["active"]["app"] == "Calculator"
    t.act("url", text="example.com")
    t.settle("url")
    t.look()
    t.act("focus", text="calculator")
    assert t.look()["active"]["app"] == "Calculator" and [s[:2] for s in desk.started] == [("org.calculator", ()), ("browser", ("https://example.com",))]
    with pytest.raises(WireError) as e:
        t.act("open", text="calc")
    assert e.value.code == "no_app" and e.value.details == {"suggestions": ["Calculator"]}
    assert t.refusal(lambda: t.act("url", text="javascript:alert(1)")) == "bad"
    assert t.call("apps", query="calculator", limit=1) == {"apps": [{"name": "Calculator", "id": "org.calculator", "exec": ""}]}


def test_a_program_that_comes_late_does_not_take_the_keyboard_back(t, desk, page):
    """A page was opened, and the AI went back to the calculator at once. 0.4 s after its window had come the browser was brought forward all the same,
    because the program in front was the one from before."""
    desk.install("org.calculator", "Calculator")
    desk.install("browser", "Browser", categories="WebBrowser")
    desk.open("1 + 1", app="Calculator")
    desk.starts = lambda p, addresses: desk.later(0.1, lambda: desk.open("New", app=p.name))
    t.look()
    t.act("url", text="example.com")
    until(lambda: any(w["app"] == "Browser" for w in t.look()["windows"]))
    t.act("focus", text="calculator")
    time.sleep(1)
    assert t.look()["active"]["app"] == "Calculator"


def test_a_click_on_the_dock_and_a_double_click_on_a_file_may_start_a_program(t, desk, page):
    desk.dock = (0, 0, 50, 500)
    files = desk.open("Documents", app="Files")
    files.add("report", 100, 100, does=lambda: files.clicks[-1][2] == 2 and desk.later(1.2, lambda: desk.open("Report")))
    t.look()
    t.act("double", **t.at(files.middle("report")))
    t.settle()
    assert t.look()["active"]["title"] == "Report"
    desk.later(1.2, lambda: desk.open("From the dock"))
    t.act("click", **t.at((40, 600)))
    t.settle()
    assert t.look()["active"]["title"] == "From the dock"


# ------------------------------------------------------------------ what is where


def test_what_is_at_a_point_and_what_has_the_keyboard(t, desk, page):
    t.look()
    x = t.at(page.middle("Send"))
    assert t.call("point", frame=t.frame["frame"], **x) == {"role": "button", "name": "Send", "app": "Mail", "window": "Inbox", "password": False, "editable": False}
    assert t.call("point", frame=t.frame["frame"], x=3, y=3) == {}
    now = t.call("focused")
    assert (now["app"], now["window"], now["xid"], now["typed"], now["role"]) == ("Mail", "Inbox", page.id, 0, "field") and "runs" not in now
    desk.overview = True
    assert t.call("focused") == {"app": "", "window": "", "xid": 0, "typed": 0}


def test_what_runs_in_a_terminal_and_how_much_they_have_typed_there(t, desk, page):
    terminal = desk.open("~", app="Terminal")
    assert t.call("focused")["runs"] == ""
    terminal.add("nano", 10, 10)
    for c in "ls":
        desk.person.presses(c)
    t.quiet()
    now = t.call("focused")
    assert now["runs"] == "nano" and now["typed"] == 2 and terminal.typed == "ls"
    t.look()
    t.act("type", text="ours")
    t.quiet()
    assert t.call("focused")["typed"] == 2


# ------------------------------------------------------------------ the person


@pytest.mark.parametrize("does,kind", [(lambda p: p.moves(60), "move"), (lambda p: p.clicks(), "button"), (lambda p: p.presses("a"), "key"), (lambda p: p.turns_the_wheel(), "scroll")])
def test_the_person_wins(t, desk, page, does, kind):
    t.look()
    t.cast("arm", on=True)
    typing = t.acting("type", text="a long text " * 60, speed="slow")
    until(lambda: page.typed)
    start = time.monotonic()
    does(desk.person)
    assert t.refusal(typing) == "person" and time.monotonic() - start < 0.3 * SLOW and t.of("takeover") == [{"kind": kind}]
    assert t.refusal(lambda: t.act("move", x=5, y=5)) == "person"
    t.new_gen()
    t.act("move", x=5, y=5)
    assert desk.held == [] and not desk.down


def test_our_own_hands_are_never_taken_for_the_person(t, desk, page):
    t.look()
    t.cast("arm", on=True)
    for _ in range(3):
        t.act("move", x=5, y=5, speed="slow")
        t.act("click", **t.at(page.middle("Hans")))
        t.act("type", text="words " * 5)
        t.act("key", text="escape", n=3)
        t.act("scroll", **t.at((800, 600)), direction="down")
    t.quiet()
    assert not t.of("takeover") and not t.of("esc2")


def test_esc_twice_and_our_shortcut(t, desk):
    assert t.refusal(lambda: t.call("hotkey", open="j")) == t.refusal(lambda: t.call("hotkey", open="super+nothing")) == t.refusal(lambda: t.call("hotkey", open="ctrl+a ctrl+b")) == "bad"
    desk.taken.add(parse("super+a")[0])
    assert t.refusal(lambda: t.call("hotkey", open="super+a")) == "taken"
    assert t.call("hotkey", open="super+j") == {}
    t.cast("arm", on=True)
    desk.person.presses("Super_L", "j")
    t.quiet()
    assert t.of("hotkey") == [{"name": "open"}] and not t.of("takeover")
    t.look()
    typing = t.acting("type", text="a long text " * 60, speed="slow")
    until(lambda: desk.win(desk.keys_at).typed)
    desk.person.presses("Escape")
    desk.person.presses("Escape")
    assert t.refusal(typing) == "person"
    t.quiet()
    assert t.of("esc2") == [{}]


def test_clicks_are_told_when_somebody_teaches_in_pixels_of_the_picture(t, desk, page):
    t.look()
    t.cast("watch", clicks=True, changes=False)
    until(lambda: t.service.person.clicks)
    desk.person.goes(300, 200)
    desk.person.clicks()
    t.quiet()
    assert t.of("person_click") == [{**t.at((600, 400)), "button": 1}]


def test_a_newer_generation_ends_everything_older(t, desk, page):
    t.look()
    for verb, a in (("type", {"text": "a long text " * 90, "speed": "slow"}), ("hold", {"text": "shift", "n": 4000}), ("drag", {"x": 300, "y": 500, "x2": 900, "y2": 700, "speed": "slow"})):
        doing = t.acting(verb, **a)
        until(lambda: {"type": page.typed, "hold": desk.held, "drag": desk.down}[verb])
        start = time.monotonic()
        t.new_gen()
        assert t.refusal(doing) == "cancelled" and time.monotonic() - start < 0.3 * SLOW and desk.held == [] and not desk.down
    assert t.refusal(lambda: t.act("click", gen=1, x=5, y=5)) == "cancelled"


def test_the_screen_is_kept_awake(t, desk):
    t.cast("awake", on=True)
    t.cast("awake", on=False)
    until(lambda: len(desk.awake) == 2)
    assert sorted(desk.awake) == [False, True]


# ------------------------------------------------------------------ not allowed, out of reach, locked


@pytest.mark.parametrize("by", ["lock", "uac"])
def test_while_the_screen_is_locked(t, desk, page, by):
    t.look()
    desk.locked = by
    for what in (t.look, lambda: t.act("type", text="into the field for the password"), lambda: t.act("click", x=5, y=5)):
        with pytest.raises(WireError) as e:
            what()
        assert e.value.code == "locked" and e.value.details == {"by": by}
    desk.locked = ""
    t.act("type", text="hi")
    assert page.typed == "hi"


def test_whether_the_screen_is_locked_is_told_at_once_whatever_else_goes_on(t, desk):
    """Asked every few seconds while the microphone is open."""
    step = t.acting("hold", text="shift", n=60_000)
    until(lambda: desk.held)
    for by in ("", "lock", "uac", ""):
        desk.locked = by
        assert t.call("locked", timeout=1) == {"by": by}
    t.new_gen()
    assert t.refusal(step) == "cancelled", "it was at work on that all the time"


def test_what_the_system_has_not_been_told_yet(t, desk, page):
    assert t.call("allowed") == {"screen": True, "control": True}
    desk.allowed = {"screen": False, "control": True}
    with pytest.raises(WireError) as e:
        t.look()
    assert e.value.code == "not_allowed" and e.value.details == {"what": "screen"}
    assert t.call("allow", what="screen") == {} and desk.asked_for == ["screen"]
    desk.allowed = {"screen": True, "control": False}
    t.look()
    with pytest.raises(WireError) as e:
        t.act("click", **t.at(page.middle("Send")))
    assert e.value.code == "not_allowed" and e.value.details == {"what": "control"} and page.clicks == [] and t.call("allowed") == desk.allowed


def test_a_program_with_more_rights_than_we_have(t, desk, page):
    t.look()
    page.elevated = True
    a, b = t.at((300, 700)), t.at((40, 40))
    for what in (lambda: t.act("click", check=False, x=600, y=400), lambda: t.act("drag", check=False, x=b["x"], y=b["y"], x2=a["x"], y2=a["y"]), lambda: t.act("type", text="hello"),
                 lambda: t.act("key", text="enter"), lambda: t.act("scroll", direction="down")):
        assert t.refusal(what) == "out_of_reach"
    assert page.clicks == [] and page.typed == "" and page.strokes == [] and page.wheel == [] and not desk.down
    t.act("click", check=False, **b)                                # beside it everything is as ever
    desk.allowed = {"screen": False, "control": True, "why": {"screen": "asking"}}
    assert t.refusal(lambda: t.act("type", text="hello")) == "not_allowed", "it is macOS, which asks again whether we may see the screen"


# ------------------------------------------------------------------ below our own bar


@pytest.mark.parametrize("asks_ui", [False, True], ids=["we do it", "our ui does it"])
@pytest.mark.parametrize("verb", ["click", "drag", "scroll"])
def test_below_our_bar_the_program_gets_it(talk, asks_ui, verb):
    desk = Desk(asks_ui=asks_ui, sees_us=not asks_ui)
    page, bar = desk.open("Page"), desk.our_bar((200, 80, 400, 200))
    page.add("Under", 120, 30)
    t = talk(desk)
    t.own(bar)
    t.look()
    at, to = t.at(page.middle("Under")), t.at((800, 700))
    t.act(verb, **at, **({"x2": to["x"], "y2": to["y"]} if verb == "drag" else {}), direction="down")
    assert bar.clicks == [] and bar.wheel == [] and not bar.passes and (page.wheel if verb == "scroll" else page.clicks == [("Under", "left", 1)])
    assert set(desk.passing) == ({True, False} if asks_ui else set()) and not (asks_ui and desk.passing[-1])       # asked for it, and for the end of it


def test_when_our_ui_does_not_move_aside_nothing_is_pressed(talk):
    desk = Desk(asks_ui=True, sees_us=False)
    page, bar = desk.open("Page"), desk.our_bar((200, 80, 400, 200))
    page.add("Under", 120, 30)
    t = talk(desk)
    t.own(bar)
    t.look()
    t.ui_answers = False
    assert t.refusal(lambda: t.act("click", **t.at(page.middle("Under")))) == "own_window" and page.clicks == bar.clicks == [] and not desk.down
    assert [p["on"] for p in t.of("aside")] == [True, False]


def test_the_person_takes_over_while_our_ui_is_still_asked(talk):
    desk = Desk(asks_ui=True, sees_us=False)
    page, bar = desk.open("Page"), desk.our_bar((200, 80, 400, 200))
    page.add("Under", 120, 30)
    t = talk(desk)
    t.own(bar)
    t.look()
    t.ui_answers = False
    t.cast("arm", on=True)
    click = t.acting("click", **t.at(page.middle("Under")))
    asked = t.until(lambda: [p for e, p in t.events if e == "aside"])[0]
    desk.person.presses("x")
    t.until(lambda: any(e == "takeover" for e, _ in t.events))
    t.ui_does(**asked)
    assert t.refusal(click) == "person" and page.clicks == [] and not desk.down


# ------------------------------------------------------------------ all the same without us in the pictures


def test_on_a_system_that_leaves_us_out_of_the_pictures(talk):
    desk = Desk(sees_us=False)
    page, bar, glass = desk.open("Page"), desk.our_bar((200, 60, 400, 200)), desk.our_glass()
    page.add("Send", 120, 60, does=lambda: page.add("Sent", 120, 200))
    t = talk(desk)
    t.own(bar, glass=glass)
    t.look()
    assert max(abs(a - b) for a, b in zip(t.picture().getpixel((round(1100 / t.frame["k"]), round(150 / t.frame["k"]))), (255, 255, 255))) < 6
    t.act("click", **t.at(page.middle("Send")))
    assert t.settle()["changed"] and page.clicks == [("Send", "left", 1)]
    assert t.refusal(lambda: t.act("click", **t.at(page.middle("Sent")))) == "stale"
    t.call("stream", on=True, fps=10, max=[800, 500], q=90)         # on the phone they want to see what Khubin draws
    t.until(lambda: any(e == "frame" for e, _ in t.events))
    t.frame = type(t.frame)()
    t.frame.data = t.of("frame")[0]["data"]
    assert sum(t.picture().getpixel((520, 70))) < 200


def test_text_goes_out_at_the_pace_that_the_core_reckons_with(t, page):
    t.look()
    start = time.monotonic()
    t.act("type", text="x" * 60)
    pace = PACES["normal"]
    assert time.monotonic() - start > (60 / pace.batch - 1) * pace.pause and page.typed == "x" * 60


def test_it_ends_with_the_core_and_lets_go_of_everything(desk, page, talk):
    t = talk(desk)
    t.look()
    t.acting("hold", text="shift", n=60_000)
    until(lambda: desk.held == ["Shift_L"])
    keyboard = t.service.keyboard
    t._out.close()
    t._runs.join(10)
    assert not t._runs.is_alive() and desk.held == [] and keyboard.closed


def test_the_scale_that_our_ui_tells_counts_everywhere(t, desk):
    t.own(scale=1.5)
    assert t.call("hello")["scale"] == 1.5 and t.look()["where"]["scale"] == 1.5 and t.service.person.scale == t.service.settler.scale == t.service.monitor.scale == 1.5


def test_another_resolution_between_the_picture_and_the_click(t, desk, page):
    t.look()
    desk.plug(ALONE._replace(w=1280, h=800))
    assert t.refusal(lambda: t.act("click", x=300, y=300)) == "stale"
    assert t.look()["size"] == [1280, 800] and t.frame["where"]["w"] == 1280
    t.act("click", **t.at(page.middle("Send")))
    assert page.clicks == [("Send", "left", 1)]


# ------------------------------------------------------------------ what macOS and Windows need besides


def test_our_bar_has_the_keyboard_and_only_our_ui_can_see_it_or_give_it_back(talk):
    """A Mac: the bar takes the keys from a program that stays in front."""
    desk = Desk(asks_ui=True, sees_us=False)
    page, bar = desk.open("Inbox", app="Mail"), desk.our_bar()
    t = talk(desk)
    t.own(bar)
    desk.keys_at = bar.id
    t.cast("keyboard", on=True)
    assert t.call("give_back")["title"] == "Inbox"
    assert desk.keys_at == page.id and desk.passing == [True, False]
    t.act("type", text="hello")
    assert page.typed == "hello" and bar.typed == "" and desk.passing == [True, False], "it is asked only when it has the keyboard"


def test_the_window_behind_our_bar_is_the_one_in_front_now(talk, monkeypatch):
    """macOS says when another program comes to the front, and one that has just started has no window by then. Nobody says when that comes."""
    desk = Desk(asks_ui=True, sees_us=False)
    finder, bar = desk.open("Downloads", app="Finder"), desk.our_bar()
    t = talk(desk)
    t.own(bar)
    t.service.person.turned_to(finder.id)
    monkeypatch.setattr(t.service.person, "turned_to", lambda window: None)
    desk.open("letter.rtf", app="TextEdit")
    desk.keys_at = bar.id
    t.cast("keyboard", on=True)
    assert t.look()["active"]["title"] == "letter.rtf"


def test_the_ai_sees_its_drawings_also_where_we_are_not_in_the_pictures(talk):
    desk = Desk(sees_us=False)
    page, glass = desk.open("Inbox", app="Mail"), desk.our_glass()
    page.add("Send", 40, 60)
    t = talk(desk)
    t.own(glass=glass)
    x, y = desk.system.Screen().pointer()

    def beside_the_mouse():
        k = t.look()["k"]
        return t.picture().getpixel((round((x + 26) / k), round((y + 26) / k)))
    plain = beside_the_mouse()
    glass.add("a circle around Send", 0, 0)
    assert abs(plain[2] - beside_the_mouse()[2]) > 60, "our orange arrow stands for all that is drawn"
    assert t.refusal(lambda: t.act("click", **t.at(page.middle("Send")))) == "" and page.clicks == [("Send", "left", 1)]


def test_nothing_is_pressed_while_nobody_would_notice_the_person(t, desk, page):
    t.look()
    desk.deaf = True
    assert t.refusal(lambda: t.act("click", **t.at(page.middle("Send")))) == "blind" and page.clicks == []
    desk.deaf = False
    assert t.refusal(lambda: t.act("click", **t.at(page.middle("Send")))) == ""


def test_the_watch_may_rest_when_nobody_has_used_us_for_a_while(t, desk, monkeypatch):
    monkeypatch.setattr("khubin.driver.service.IN_USE", 0.2)
    t.cast("awake", on=True)
    t.cast("arm", on=True)
    t.cast("awake", on=False)
    t.call("hello")
    time.sleep(0.4)
    assert True not in desk.rests, "it is still armed"
    t.cast("arm", on=False)
    until(lambda: desk.rests[-1] is True)
    t.cast("watch", clicks=True)
    until(lambda: desk.rests[-1] is False)


def test_a_reader_that_does_not_know_what_we_call_a_program(t, desk, page, monkeypatch):
    t.look()
    monkeypatch.setattr(t.service.a11y, "at", lambda *a: {"role": "button", "name": "Send"})
    assert t.call("point", frame=t.frame["frame"], **t.at(page.middle("Send"))) == {"role": "button", "name": "Send", "app": "Mail", "window": "Inbox"}
    monkeypatch.setattr(t.service.a11y, "at", lambda *a: {})
    assert t.call("point", frame=t.frame["frame"], x=5, y=5) == {}
