"""Several monitors, on the desktop of pretend.py: one is in use, and all that happens between two pictures speaks of that one."""
import pytest

from khubin.driver.own import Own
from khubin.driver.service import Service
from khubin.driver.system import Monitor
from khubin.wire import WireError

from .pretend import BESIDE, BLUE, RETINA, Desk, until

ABOVE = Monitor(13, 100, -300, 400, 300, 1.5, density=1.5)

# A Mac: points, its own screen with two pixels to each, and one beside it on the left, whose places are negative. And a PC, where the
# system counts in pixels whatever the scale is.
MAC = (RETINA, BESIDE)
PC = (Monitor(21, 0, 0, 1600, 1000, 2.0), Monitor(22, 1600, -40, 640, 400, 1.0), Monitor(23, 0, 1000, 900, 600, 1.5))


@pytest.fixture(params=[MAC, PC], ids=["points", "pixels"])
def desk(request):
    d = Desk(*request.param)
    d.main = d.open("Main", rect=(60, 40, 500, 340))
    d.side = d.open("Side", rect=(30, 20, 400, 300), monitor=1, front=False, keys=False)
    for w in (d.main, d.side):
        w.add("Send", 40, 60, does=lambda w=w: w.add("Sent", 40, 160))
    return d


@pytest.fixture
def t(desk, talk):
    return talk(desk)


def told(t, i):
    m = t.desk.monitors[i]
    return {"id": m.id, "x": m.x, "y": m.y, "w": m.w, "h": m.h, "scale": m.scale}


def test_the_ai_sees_the_monitor_with_the_program_in_front(t, desk):
    f = t.look()
    assert t.hello["screen"] == [1600, 1000] and f["where"] == told(t, 0) and [w["title"] for w in f["windows"]] == ["Main"] and f["active"]["title"] == "Main"
    desk.bring_forward(desk.side)
    f = t.look()
    assert f["where"] == told(t, 1) and f["size"] == [640, 400] and f["k"] == 1 and [w["title"] for w in f["windows"]] == ["Side"]
    assert f["active"] == {"title": "Side", "app": "Side", "rect": [30, 20, 400, 300]} and t.picture().getpixel((420, 300)) == pytest.approx((255, 255, 255), abs=6)
    assert t.service.scale == t.service.settler.scale == t.service.person.scale == 1.0


@pytest.mark.parametrize("front", ["nothing", "the icons on the desktop", "a minimised window"])
def test_or_else_the_one_with_the_mouse(t, desk, front):
    if front == "a minimised window":
        desk.main.change(minimised=True)
    else:
        desk.keys_at = desk.open("Desktop", kind="desktop", front=False).id if front != "nothing" else 0
    desk.person.goes(100, 100, monitor=1)
    assert t.look()["where"] == told(t, 1)
    desk.person.goes(100, 100, monitor=0)
    assert t.look()["where"] == told(t, 0)


def test_while_our_bar_has_the_keyboard_the_program_behind_it_counts(t, desk):
    """The bar still stands on the other monitor."""
    desk.bring_forward(desk.side)
    until(lambda: t.service.own.last_front == desk.side.id)
    bar = desk.our_bar()
    t.own(bar)
    desk.keys_at = bar.id
    f = t.look()
    assert f["where"]["id"] == desk.monitors[1].id and f["active"]["title"] == "Side"


def test_a_window_that_lies_on_two_belongs_to_the_one_with_most_of_it():
    desk = Desk(Monitor(1, 0, 0, 1000, 500, 1.0), Monitor(2, 1000, 0, 1000, 500, 1.0))
    screen, service = desk.system.Screen(), object.__new__(Service)
    service.own = Own()
    for x, id_ in ((600, 1), (900, 2)):
        desk.open("Wide", rect=(x, 50, 600, 300))
        for used in desk.monitors:
            screen.use(used)
            assert service._where_they_are(screen).id == id_


@pytest.mark.parametrize("i", [0, 1])
def test_clicks_land_on_the_monitor_of_the_picture(t, desk, i):
    w = (desk.main, desk.side)[i]
    desk.bring_forward(w)
    t.look()
    at = t.at(w.middle("Send"))
    r = t.act("click", **at)
    assert w.clicks == [("Send", "left", 1)] and r["at"] == list(at.values())
    assert t.settle()["changed"]
    mouse = t.look()["pointer"]
    assert abs(mouse[0] - at["x"]) <= 1 and abs(mouse[1] - at["y"]) <= 1
    to = {"x2": at["x"] + 100, "y2": at["y"] + 80}
    t.act("drag", check=False, **at, **to)
    t.act("scroll", **at, direction="down", n=2)
    t.act("scroll", direction="up", n=1)
    assert w.wheel == ["down", "down", "up"] and not desk.down


def test_an_action_for_a_picture_of_another_monitor_is_stale(t, desk):
    first = t.look()["frame"]
    desk.bring_forward(desk.side)
    t.look()
    for verb in ("click", "aim", "move", "drag", "scroll"):
        assert t.refusal(lambda: t.act(verb, frame=first, check=False, x=100, y=100, x2=200, y2=200, direction="down")) == "stale", verb
    assert t.refusal(lambda: t.call("remember", frame=first, x=100, y=100)) == t.refusal(lambda: t.call("zoom", frame=first, rect=[10, 10, 90, 90])) == "stale"
    assert desk.main.clicks == desk.side.clicks == [] and desk.hand_did == []
    t.act("type", text="words need no picture")
    assert desk.side.typed == "words need no picture"


def test_what_the_reader_finds_is_told_in_pixels_of_the_picture(t, desk):
    for w in (desk.main, desk.side):
        desk.bring_forward(w)
        desk.write_down()
        f = t.look(elements=True)
        e, = f["elements"]
        x, y = t.at(w.middle("Send")).values()
        assert e["name"] == "Send" and abs(e["x"] + e["w"] / 2 - x) <= 1 and abs(e["y"] + e["h"] / 2 - y) <= 1
        assert t.call("point", frame=f["frame"], x=x, y=y)["window"] == w.title


def test_a_point_in_an_older_picture_is_a_point_on_its_monitor(t, desk):
    desk.write_down()
    first = t.look()["frame"]
    at = t.at(desk.main.middle("Send"))
    desk.bring_forward(desk.side)
    t.look()
    assert t.call("point", frame=first, **at)["window"] == "Main"


def test_things_of_the_window_in_front_that_lie_on_the_other_monitor_are_left_out(t, desk):
    desk.main.add("Far", 1000, 20)                                  # the window reaches out of its monitor
    desk.write_down()
    assert [e["name"] for e in t.look(elements=True)["elements"]] == ["Send"]


def test_our_bar_asks_where_it_should_open(t, desk):
    assert t.call("where") == told(t, 0)
    desk.bring_forward(desk.side)
    assert t.call("where") == told(t, 1)
    t.cast("arm", on=True)                                          # the AI is at work: everything stays where it is
    desk.bring_forward(desk.main)
    assert t.call("where") == told(t, 1)
    t.cast("arm", on=False)
    assert t.call("where") == told(t, 0)


def test_a_program_that_opens_on_the_other_monitor_is_waited_for_there(t, desk):
    desk.install("pad", "Scratch pad")

    def opens():
        w = desk.open("Pad", monitor=1)
        for i in range(6):
            desk.later(0.5 + 0.15 * i, lambda i=i: w.add(f"line {i}", 20, 20 + 30 * i))
    desk.starts = lambda p, addresses: desk.later(0.3, opens)
    t.look()
    t.act("open", text="scratch pad")
    assert t.settle("open")["settled"]
    f = t.look()
    assert f["where"]["id"] == desk.monitors[1].id and f["active"]["title"] == "Pad" and len(desk.wins[0].parts) >= 4
    t.act("click", **t.at(desk.wins[0].middle("line 1")))
    assert desk.wins[0].clicks == [("line 1", "left", 1)]


def test_the_live_picture_follows(t, desk):
    desk.side.change(paper=BLUE)
    t.look()
    t.call("stream", on=True, fps=20, max=[1920, 1080], q=80)
    t.until(lambda: any(e == "frame" and p["size"] == [1600, 1000] for e, p in t.events))
    desk.bring_forward(desk.side)
    t.look()
    t.until(lambda: any(e == "frame" and p["size"] == [640, 400] for e, p in t.events))


def test_the_hand_of_the_person_on_the_other_monitor(t, desk):
    desk.person.goes(100, 100, monitor=1)
    t.look()
    t.cast("arm", on=True)
    until(lambda: t.service.person.armed)
    desk.person.moves(60)
    t.quiet()
    assert t.of("takeover") == [{"kind": "move"}]


def test_a_monitor_is_plugged_in_and_out_again(t, desk):
    """What was the only one is one of two now, so a picture of it is out of date: the windows may have moved."""
    both = list(desk.monitors)
    desk.wins.remove(desk.side)
    desk.plug(both[0]._replace(id=0))
    t.look()
    assert t.frame["where"]["id"] == 0
    desk.plug(*both)
    desk.open("New", monitor=1)
    assert t.look()["where"]["id"] == both[1].id
    desk.wins[0].monitor = 0
    desk.plug(both[0]._replace(id=0))
    with pytest.raises(WireError) as e:
        t.act("click", x=100, y=100)
    assert e.value.code == "stale"
    assert t.look()["active"]["title"] == "New" and t.frame["where"]["id"] == 0


def test_nobody_goes_to_another_monitor_below_a_hand_that_is_pressing(t, desk):
    t.look()
    a, b = t.at((300, 300)), t.at((900, 700))
    dragging = t.acting("drag", check=False, speed="slow", x=a["x"], y=a["y"], x2=b["x"], y2=b["y"])
    until(lambda: desk.down)
    desk.bring_forward(desk.side)
    looking = t.begin("look", elements=False)
    dragging()
    assert abs(desk.pointer[0] * desk.monitors[0].density - 900) <= 1 and abs(desk.pointer[1] * desk.monitors[0].density - 700) <= 1
    assert looking()["where"]["id"] in (desk.monitors[0].id, desk.monitors[1].id) and t.look()["where"]["id"] == desk.monitors[1].id


def test_a_place_above_the_main_monitor(talk):
    desk = Desk(RETINA, ABOVE)
    w = desk.open("Up there", rect=(10, 10, 300, 200), monitor=1)
    w.add("Go", 50, 50)
    t = talk(desk)
    assert t.look()["where"]["y"] == -300 and t.frame["size"] == [600, 450]
    t.act("click", **t.at(w.middle("Go")))
    assert w.clicks == [("Go", "left", 1)] and desk.pointer[1] < 0
