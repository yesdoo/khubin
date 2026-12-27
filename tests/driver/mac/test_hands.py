"""How mouse, keys and the watch over the person work on a Mac, on the stand-in of standin.py."""
import time
import unicodedata
from types import SimpleNamespace

import pytest

from khubin.driver.keys import NAMES, PACES, Combo, parse
from khubin.driver.own import Own
from khubin.driver.person import Person
from khubin.driver.stop import Refused, Stop
from khubin.driver.system import Monitor

from . import standin

CMD, SHIFT, ALT, CTRL, REAL = 1 << 20, 1 << 17, 1 << 19, 1 << 18, 0x1E0000
FN, PAD = 1 << 23, 1 << 21
THAI = {"plain": {0x00: "ฟ", 0x08: "แ", 0x2C: "ฝ"}, "shift": {0x00: "ฤ"}, "command": {0x00: "a", 0x08: "c", 0x2C: "/", 0x26: "j"}, "control": {}}
FRENCH = {"plain": {0x0C: "a", 0x00: "q", 0x12: "&"}, "shift": {0x12: "1"}, "command": {0x0C: "a", 0x00: "q", 0x12: "&"}, "control": {}}
SAMPLES = ["\nafter a new line\tand a tab", "สวัสดีครับ น้ำผึ้ง ๑๒๓", "Grüße – “quoted” … 日本語 한국어", "👨‍👩‍👧‍👦👍🏽🇹🇭🇯🇵 éậ", "one\ntwo\tthree\r\nfour", "x" * 95 + "😀" * 30, "\n\t", "", "ก" * 41]


@pytest.fixture(scope="module")
def m():
    with standin.macos() as modules:
        yield modules


@pytest.fixture
def s(m):
    standin.S.__init__()
    return standin.S


class Rig:
    def __init__(self, m, layout=None):
        self.monitor, self.names = Monitor(0, 0, 0, 1000, 800, 2.0, 2.0), ()
        self.stop, self._hands = Stop(), m.quartz.Hands()
        self.stop.newer(1)
        self.hand, self.keyboard = m.hand.Hand(self), m.keyboard.Keyboard(self, self.stop, lambda: float("-inf"))
        self.keyboard._layout = m.keymap.Layout(lambda: layout)

    def hands(self): return self._hands
    def where(self): return self.monitor
    def top_at(self, x, y): return 7
    def active(self): return 7
    def describe(self, id): return SimpleNamespace(names=self.names, pid=10)

    def types(self, text, speed="fast", same_place=lambda: None):
        self.keyboard.type(text, speed, 1, 7, same_place)

    def presses(self, text):
        for combo in parse(text, "super"):
            self.keyboard.press(combo, 1)


@pytest.fixture
def rig(m, s):
    return Rig(m)


def strokes(s):
    """(key code, flags) of all that went down, and what came up again."""
    return [(e["kCGKeyboardEventKeycode"], e.flags & (REAL | FN | PAD)) for e in s.posted if e.kind == 10]


# ------------------------------------------------------------------ text


@pytest.mark.parametrize("speed", PACES)
@pytest.mark.parametrize("text", SAMPLES)
def test_text_arrives_as_written(rig, s, text, speed):
    rig.types(text, speed)
    assert s.text() == text.replace("\r\n", "\n")
    assert all(e.flags & REAL == 0 for e in s.posted) and sum(e.kind == 10 for e in s.posted) == sum(e.kind == 11 for e in s.posted)


@pytest.mark.parametrize("most", [1, 6, 48])
def test_no_character_is_cut_in_two(m, most):
    for text in SAMPLES:
        for piece in m.keyboard.strokes(text.replace("\r\n", "\n"), most):
            if isinstance(piece, str):
                assert 0 < m.keyboard.units(piece) <= 16 and not unicodedata.category(piece[0]).startswith("M") and piece[0] not in "ำ\u200d"
    zalgo = "a" + "\u0301" * 50
    assert "".join(m.keyboard.strokes(zalgo, most)) == zalgo
    assert list(m.keyboard.clusters("🇹🇭🇯🇵น้ำผึ้ง")) == ["🇹🇭", "🇯🇵", "น้ำ", "ผึ้", "ง"]


def test_each_stroke_is_one_character(rig, s):
    """Safari puts longer pieces down in another order when they come quickly."""
    rig.types("abc น้ำ")
    assert [e.text for e in s.posted if e.kind == 10] == ["a", "b", "c", " ", "น้ำ"]
    s.posted.clear()
    rig.names = ("com.google.Chrome",)
    rig.types("x" * 40, "fast")
    assert [e.text for e in s.posted if e.kind == 10] == ["x" * 16, "x" * 16, "x" * 8]


def test_it_does_not_run_away_from_the_program(m, rig, s, monkeypatch):
    asked = []
    monkeypatch.setattr(m.ax, "get", lambda app, name: asked.append(sum(e.kind == 10 for e in s.posted)))
    rig.types("x" * 200)
    assert asked == [48, 96, 144, 192]


def test_typing_ends_when_the_keyboard_has_gone_elsewhere(rig, s):
    left = iter([None, None, None])

    def same_place():
        if next(left, "gone"):
            raise Refused("stale")
    with pytest.raises(Refused):
        rig.types("x" * 60, "normal", same_place)
    assert s.text() == "x" * 18


def test_nothing_is_typed_while_the_keyboard_is_hidden(rig, s):
    s.secure = True
    for press in (lambda: rig.types("secret"), lambda: rig.presses("cmd+a")):
        with pytest.raises(Refused) as e:
            press()
        assert e.value.code == "blind"
    assert not s.posted


def test_another_computer_in_a_window_gets_keys(m, s):
    rig = Rig(m, {"plain": {0x00: "a", 0x0B: "b"}, "shift": {0x00: "A"}, "command": {}, "control": {}})
    rig.names = ("com.apple.ScreenSharing",)
    rig.types("abA\n")
    assert strokes(s) == [(0x00, 0), (0x0B, 0), (0x00, SHIFT), (0x24, 0)] and all(e.text is None for e in s.posted)
    with pytest.raises(Refused):
        rig.types("aก")
    assert len(strokes(s)) == 4, "nothing at all of a text that would arrive changed"


# ------------------------------------------------------------------ combinations


@pytest.mark.parametrize("text, code, flags", [("cmd+c", 0x08, CMD), ("cmd+shift+t", 0x11, CMD | SHIFT), ("ctrl+a", 0x00, CTRL), ("Return", 0x24, 0), ("?", 0x2C, SHIFT),
                                               ("ctrl+up", 0x7E, CTRL | FN | PAD), ("f5", 0x60, FN), ("alt+left", 0x7B, ALT | FN | PAD), ("cmd+space", 0x31, CMD)])
def test_shortcuts(m, s, text, code, flags):
    rig = Rig(m, {"plain": {c: k for k, c in m.keymap.US.items()}, "shift": {c: k for k, c in m.keymap.US_SHIFTED.items()}, "command": {}, "control": {}})
    rig.presses(text)
    assert strokes(s) == [(code, flags)]
    assert s.posted[-1].flags & (REAL | FN) == 0 and rig._hands.flags == 0
    downs = sum(bool(e.flags & REAL) for e in s.posted if e.kind == 12)
    assert downs == max(0, 2 * bin(flags & REAL).count("1") - 1), "each of them goes down by itself and comes up again"


def test_the_key_of_a_shortcut_depends_on_the_keyboard(m, s):
    Rig(m, THAI).presses("cmd+a")
    Rig(m, FRENCH).presses("cmd+a")
    Rig(m, FRENCH).presses("cmd+q")
    assert [c for c, _ in strokes(s)] == [0x00, 0x0C, 0x00]


def test_a_character_that_no_key_types_is_written(m, s):
    Rig(m, THAI).presses("é")
    assert s.text() == "é"


def test_every_name_is_a_key_or_refused(rig, s):
    refused = set()
    for name in sorted(NAMES):
        try:
            rig.keyboard.press(Combo((), name), 1)
        except Refused as e:
            assert e.code == "bad"
            refused.add(name)
        except (ImportError, AttributeError):
            assert name.startswith("XF86")      # louder and the like need AppKit
        assert rig._hands.flags == 0
    assert {"Print", "Pause", "Scroll_Lock"} < refused and not refused & {"Return", "Insert", "Menu", "KP_5", "Alt_L", "Super_L"}


def test_a_held_key_repeats_until_somebody_stops_it(m, rig, s, monkeypatch):
    monkeypatch.setattr(m.keyboard, "REPEAT_AFTER", 0.02)
    monkeypatch.setattr(m.keyboard, "REPEAT", 0.005)
    with pytest.raises(Refused), rig.keyboard.hold(Combo((), "Right"), 1):
        rig.stop.wait(0.1, 1)
        rig.stop.person()
        n = len(s.posted)
        rig.stop.wait(0.1, 1)
    again = [e["kCGKeyboardEventAutorepeat"] for e in s.posted if e.kind == 10]
    assert again[0] == 0 and sum(again) == len(again) - 1 > 3
    assert len(s.posted) <= n + 2 and s.posted[-1].kind == 11


# ------------------------------------------------------------------ the mouse


def test_a_double_click(rig, s):
    for nth in (1, 2):
        rig.hand.button("left", True, (200, 100), nth)
        rig.hand.button("left", False, (200, 100), nth)
    e = [e for e in s.posted if e.kind in (1, 2)]
    assert [x.at for x in e] == [(100, 50)] * 4, "points, not px"
    assert [x["kCGMouseEventClickState"] for x in e] == [1, 1, 2, 2]
    n = [x["kCGMouseEventNumber"] for x in e]
    assert n[0] == n[1] != n[2] == n[3] and 0 not in n


def test_a_drag_is_one_gesture(rig, s):
    rig.hand.button("left", True, (201, 101))
    for i in range(1, 8):
        rig.hand.to(201 + 33 * i, 101 + 7 * i)
    rig.hand.button("left", False)
    e = [e for e in s.posted if e.kind in (1, 2, 6)]
    assert len({x["kCGMouseEventNumber"] for x in e}) == 1 and [x.kind for x in e] == [1, *[6] * 7, 2]
    start, end = e[0].at, e[-1].at
    assert abs(sum(x["kCGMouseEventDeltaX"] for x in e if x.kind == 6) - (end[0] - start[0])) <= 1


def test_what_is_held_stands_on_the_mouse_too(rig, s):
    with rig.keyboard.modifiers(["Super_L"], 1):
        rig.hand.button("left", True, (200, 100))
        rig.hand.button("left", False, (200, 100))
    rig.hand.wheel("down", 2)
    assert all(e.flags & CMD for e in s.posted if e.kind in (1, 2)) and all(not e.flags for e in s.posted if e.kind == 22)
    assert [e["kCGScrollWheelEventPointDeltaAxis1"] for e in s.posted if e.kind == 22] == [-50, -50]


@pytest.mark.parametrize("px, place", [((1998, 1599), (995, 799)), ((0, 0), (4, 0)), ((5000, 400), (999, 200))])
def test_not_into_the_corners_and_not_beside_the_screen(rig, s, px, place):
    rig.hand.to(*px)
    assert s.pointer == place


# ------------------------------------------------------------------ the person


class Heard:
    """In the place of Person: what it is told."""

    def __init__(self):
        self.told, self.driver, self.armed, self.gaps = [], standin.ME, True, 0
        self.screen = None

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a: self.told.append((name, *a))


class HotKeys:
    def __init__(self): self.mine, self.n = {}, 0

    def add(self, code, mods, came):
        self.n += 1
        self.mine[self.n] = (code, mods, came)
        return self.n

    def remove(self, n): del self.mine[n]


@pytest.fixture
def watch(m, s, monkeypatch):
    monkeypatch.setattr(m.watch.rights, "allowed", lambda: {"screen": True, "control": s.control})
    m.screen.Screen().use(Monitor(0, 0, 0, 1000, 800, 2.0, 2.0))
    w = m.watch.Watch(Heard(), Own(), lambda: None)
    w._hot, w._layout = HotKeys(), m.keymap.Layout(lambda: THAI)
    assert not w.sees()
    w.rest(False)
    assert w.sees()
    return w


def told(w):
    out, w._person.told = w._person.told, []
    return out


def test_our_own_work_is_not_the_person(rig, s, watch):
    rig.hand.to(300, 300)
    rig.hand.button("left", True, (200, 100))
    rig.hand.button("left", False, (200, 100))
    rig.hand.wheel("down", 3)
    rig.types("abc\n")
    rig.presses("cmd+c")
    assert s.posted and told(watch) == []


def test_the_person(s, watch):
    s.person(5, (503, 404), kCGMouseEventDeltaX=3, kCGMouseEventDeltaY=4)
    assert told(watch) == [("moved", 10.0)], "px, not points"
    s.person(3, (100, 50), kCGMouseEventButtonNumber=1)
    assert told(watch) == [("button", 3, 200, 100)]
    s.person(22, kCGScrollWheelEventPointDeltaAxis1=-3)
    assert told(watch) == [("wheel",)]
    s.person_key(0x35)
    s.person_key(0x04)
    assert told(watch) == [("key", 0x35, True, "escape"), ("key", 0x35, False, "escape"), ("key", 4, True, ""), ("key", 4, False, "")]
    s.person(12, flags=CMD | 0x08, kCGKeyboardEventKeycode=0x37)
    s.person(12, flags=CMD | 0x18, kCGKeyboardEventKeycode=0x36)
    s.person(12, flags=CMD | 0x10, kCGKeyboardEventKeycode=0x37)
    s.person(12, kCGKeyboardEventKeycode=0x36)
    assert told(watch) == [("key", 0x37, True, "modifier"), ("key", 0x36, True, "modifier"), ("key", 0x37, False, "modifier"), ("key", 0x36, False, "modifier")]


def test_what_nobody_has_done(s, watch):
    s.person(22, kCGScrollWheelEventPointDeltaAxis1=-3, kCGScrollWheelEventMomentumPhase=2)            # the page rolls on after a push
    s.person(22)                                        # fingers that only rest there
    s.person(12, flags=CMD, kCGKeyboardEventKeycode=0)  # the window server, when another program gets the keyboard
    assert told(watch) == []


def test_somebody_on_a_remote_desktop(rig, s, watch):
    s.person(5, (600, 400), pid=standin.SOMEBODY)
    s.person(5, (600, 410), pid=standin.SOMEBODY)
    s.person_key(4, pid=standin.SOMEBODY)
    assert told(watch)[1:] == [("moved", 20.0), ("key", 4, True, ""), ("key", 4, False, "")]
    rig.hand.wheel("down", 1)
    s.person(22, pid=standin.SOMEBODY, kCGScrollWheelEventPointDeltaAxis1=-3)                          # a tool that makes our own smoother
    assert told(watch) == []


def test_our_shortcut(s, watch):
    for _ in range(2):
        assert watch.set_hotkey(parse("ctrl+cmd+j", "super")[0]) == ""
    assert not watch._hot.mine, "the ui has it; a second one would be refused, and then the bar would say that it is taken"
    s.person_key(0x26, CMD | CTRL)
    assert told(watch) == [], "the ui tells about it"
    s.person_key(0x26, CMD)
    assert len(told(watch)) == 2


def test_esc_stops_the_ai_before_we_may_listen(s, watch):
    s.control = False
    s.taps[0]["on"] = False
    watch._look_after()
    assert not watch.sees()
    (code, mods, came), = watch._hot.mine.values()
    assert (code, mods) == (0x35, 0)
    came(True)
    assert told(watch) == [("key", 0x35, True, "escape")]
    watch._person.armed = False
    watch._look_after()
    assert watch._hot.mine, "the second one may still come"
    watch._esc_at -= 2
    watch._look_after()
    assert not watch._hot.mine, "it belongs to the person again"
    s.control = True
    watch._look_after()
    assert watch.sees() and watch._person.gaps == 1


def test_hidden_keys(s, watch):
    s.secure = True
    watch._look_after()
    assert [c for c, _, _ in watch._hot.mine.values()] == [0x35]
    s.person_key(4)
    for _ in range(2):
        assert told(watch) == []
        watch._look_after()
    assert told(watch) == [("key", -1, True), ("key", -1, False)]
    (_, _, esc), = watch._hot.mine.values()
    for early in (True, False):                         # we hear of it before the counter is looked at, or after
        s.person_key(0x35)
        if not early:
            watch._look_after()
        esc(True)
        for _ in range(3):
            watch._look_after()
        assert told(watch) == [("key", 0x35, True, "escape")], "Esc is no other key as well: that would end Esc Esc"


def test_a_tap_that_macos_has_switched_off_comes_back(s, watch):
    s.taps[0]["on"] = False
    watch._look_after()
    assert watch.sees() and len(s.taps) == 1 and watch._person.gaps == 1
    watch.rest(True)
    assert not watch.sees() and not s.taps


# ------------------------------------------------------------------ windows


def window(number, pid, title="", rect=(0, 0, 400, 300), layer=0, alpha=1.0, shown=True):
    return {"kCGWindowNumber": number, "kCGWindowOwnerPID": pid, "kCGWindowLayer": layer, "kCGWindowName": title, "kCGWindowAlpha": alpha, "shown": shown,
            "kCGWindowBounds": dict(zip(("X", "Y", "Width", "Height"), rect))}


@pytest.fixture
def screen(m, s, monkeypatch):
    monkeypatch.setattr(m.windows, "AS_IT_IS", 0)
    scr = m.screen.Screen()
    scr.use(Monitor(0, 0, 0, 1000, 800, 2.0, 2.0))
    s.front = 10
    s.windows = [window(1, 1, "Dock", (0, 0, 1000, 800), 20), window(2, 10, "", (100, 100, 200, 100)), window(3, 10, "Inbox", (50, 50, 400, 300)),
                 window(4, 10, "tiny", (0, 0, 20, 20)), window(5, 11, "Notes", (300, 60, 400, 300)), window(6, 11, "Old", shown=False)]
    return scr


def test_which_windows_there_are(screen):
    assert screen.clients() == [2, 3, 5]
    assert screen.describe(3) == (3, "Inbox", "Mail", 10, (100, 100, 800, 600), ("mail", "/mail.app"))
    assert screen.describe(6).title == "Old" and not screen.is_shown(6) and screen.describe(77) is None


def test_a_sheet_belongs_to_its_window(m, s, screen):
    assert screen.active() == 3 and screen.describe(2).title == "Inbox"
    assert m.windows.is_front(2) and m.windows.is_front(3) and not m.windows.is_front(5)
    s.front = 2
    assert screen.active() == 0, "the Finder without a window: the desktop"


def test_what_is_at_a_place(screen, m):
    assert screen.top_at(300, 250) == 2 and screen.top_at(300, 250, {2}) == 3 and screen.top_at(990, 700) == 5
    assert screen.closed_by(110, 110, 2.0) == 3 and screen.closed_by(1000, 110, 2.0) == 0, "the button is at the upper left"
    with pytest.MonkeyPatch.context() as p:
        p.setattr(m.skylight, "window_at", lambda x, y, below=0: (999, 2))
        assert screen.top_at(300, 250) == 0, "the desktop and its icons are not in the list"


def test_our_bar_has_the_keyboard(m, screen):
    asked = []
    m.screen.Ours.aside, m.screen.Ours.has_keyboard = asked.append, 40
    try:
        assert screen.active() == 40 and screen.gets_keys({40}) and not screen.gets_keys({3})
        assert screen.activate(3) and asked == [True, False]
        with screen.let_through((2,)):
            assert screen.top_at(300, 250) == 3
        assert screen.top_at(300, 250) == 2 and asked == [True, False] * 2
    finally:
        m.screen.Ours.aside, m.screen.Ours.has_keyboard = (lambda on: None), 0


def test_our_bar_has_to_let_the_click_through(m, screen, monkeypatch):
    """Its process has said that it does, but the window server still gives the click to it."""
    asked = []
    monkeypatch.setattr(m.screen.Ours, "aside", asked.append)
    monkeypatch.setattr(m.screen, "STEPS_ASIDE", 0.02)
    monkeypatch.setattr(m.skylight, "window_at", lambda x, y, below=0: (40, 90))
    with pytest.raises(Refused) as e, screen.let_through((40,)):
        raise AssertionError("it would press our own button")
    assert e.value.code == "own_window" and asked == [True, False]


def test_the_hands_stop_without_asking_the_window_server(m, s, screen, monkeypatch):
    """It may have so much to do that an answer takes 90 ms."""
    own, stop, asked = Own(), Stop(), []
    own.set([5], [5], 60)
    s.windows.insert(0, window(60, 90, "glass", (0, 0, 1000, 800), 25))
    w = m.watch.Watch(Person(None, stop, own, 2.0, lambda what, **about: asked.append(what)), own, lambda: None)
    w._screen.look()
    monkeypatch.setattr(m.skylight, "window_at", lambda *a: asked.append("the window server") or (5, 90))
    monkeypatch.setattr(m.quartz, "pointer", lambda: asked.append("the window server"))
    monkeypatch.setattr(m.windows, "look", lambda: asked.append("the window server") or [])
    w._person.arm(True)
    w._take(5, standin.Event(5, (100, 200), kCGMouseEventDeltaX=20))
    assert stop.ended_by_person and asked == ["takeover"]
    stop.newer(1)
    asked.clear()
    w._person.arm(True)
    w._take(5, standin.Event(5, (500, 200), kCGMouseEventDeltaX=20))
    assert not stop.ended_by_person and "takeover" not in asked, "over our own bar they may do what they like"
    w._person.arm(True)
    w._take(10, standin.Event(10, (100, 200), kCGKeyboardEventKeycode=4))
    assert stop.ended_by_person and w._person.typed == {3: 1}


@pytest.mark.parametrize("unit", [1e-9, 125 / 3 * 1e-9])
def test_the_time_on_an_event_counts_and_not_when_we_hear_of_it(m, s, screen, unit):
    """In nanoseconds or in ticks of the processor: which of them is never said."""
    own, stop, told = Own(), Stop(), []
    w = m.watch.Watch(Person(None, stop, own, 2.0, lambda what, **about: told.append(what)), own, lambda: None)
    enter = standin.Event(10, (100, 200), kCGKeyboardEventKeycode=0x24)
    enter.stamp = round((time.monotonic() - 0.05) / unit)
    w._person.arm(True)
    w._came(None, 10, enter, None)
    assert told == [] and w._person.at == float("inf")
    enter.stamp = round(time.monotonic() / unit) + 1
    w._came(None, 10, enter, None)
    assert told == ["takeover"]


def test_what_macos_asks_is_for_the_person(s, screen):
    s.windows.insert(0, window(9, 12, "", (300, 300, 300, 200), 8))
    assert not screen.reachable(9) and screen.reachable(3)
    s.keys = 12                                         # it takes the keys, and the program behind it stays the one in front
    assert screen.active() == 9


# ------------------------------------------------------------------ Safari's address bar


@pytest.fixture
def safari(m, rig, monkeypatch):
    """What accessibility says of the field that has the keyboard."""
    rig.names = ("com.apple.Safari",)
    field = {"AXIdentifier": "WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD", "AXSelectedTextRange": (12, 5), "AXNumberOfCharacters": 17}
    monkeypatch.setattr(m.fields.ax, "get", lambda el, name: "field")
    monkeypatch.setattr(m.fields.ax, "several", lambda el, names: field, raising=False)
    return field


def test_enter_opens_the_address_that_was_written(rig, s, safari):
    """Safari opened 127.0.0.1/save although 127.0.0.1/send stood in the field: it still had the proposal for 127.0.0.1/s."""
    rig.types("example.com/")
    rig.presses("enter")
    assert [code for code, _ in strokes(s)][-2:] == [0x75, 0x24]
    s.posted.clear()
    rig.types("example.com/\n")
    assert [code for code, _ in strokes(s)][-3:] == [0, 0x75, 0x24]


def test_enter_is_only_enter_everywhere_else(rig, s, safari):
    def keys(*presses):
        s.posted.clear()
        rig.types("one\ntwo")
        for p in presses:
            rig.presses(p)
        return [code for code, _ in strokes(s) if code]
    assert keys("Down", "enter") == [0x75, 0x24, 0x7D, 0x24], "they have chosen a proposal"
    assert keys("tab") == [0x75, 0x24, 0x30]
    safari["AXSelectedTextRange"] = 3, 0
    assert keys("enter") == [0x24, 0x24], "it would delete what stands behind the caret"
    safari.update(AXIdentifier="name", AXSelectedTextRange=(17, 0))
    assert keys("enter") == [0x24, 0x24]
    safari.clear()
    assert keys("enter") == [0x24, 0x24]
    safari.update(AXIdentifier="WEB_BROWSER_ADDRESS_AND_SEARCH_FIELD", AXSelectedTextRange=(17, 0), AXNumberOfCharacters=17)
    rig.names = ("com.google.Chrome",)
    assert keys("enter") == [0x24, 0x24]
