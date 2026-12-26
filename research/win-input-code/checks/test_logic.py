"""Tries the logic of win/ against the imitation of Windows in fake.py.    python -m pytest checks/test_logic.py"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import fake  # noqa: E402  (first: it takes the place of Windows)
from fake import GERMAN, HIGH, ME, THAI, US, windows as w  # noqa: E402

from tandem.driver import keys  # noqa: E402
from tandem.driver.stop import Refused, Stop  # noqa: E402
from win import api, clipboard, forward, process, reach, send, strokes  # noqa: E402
from win.keyboard import Keyboard  # noqa: E402
from win.mouse import Mouse  # noqa: E402
from win.watch import Watcher  # noqa: E402


class Own:
    """Our own windows, as the driver's windows module will have them."""

    def __init__(self) -> None:
        self.windows: set[int] = set()
        self.log: list[str] = []

    def bring_forward(self, x: int, y: int) -> None:
        self.log.append(f"forward {x} {y}")

    def aside(self, x: int, y: int):
        import contextlib

        @contextlib.contextmanager
        def block():
            self.log.append("aside")
            try:
                yield
            finally:
                self.log.append("back")
        return block()


class Hand:
    def __init__(self, watched: bool = False) -> None:
        w.reset()
        self.sender, self.stop, self.own, self.modifier_at, self.program = send.Sender(), Stop(), Own(), -1e9, ""
        self.stop.newer(1)
        self.watcher: Watcher | None = None
        if not watched:
            self.sender.seen = lambda: None                     # no watcher in these tests: nobody could say that anything has come back
        self.keyboard = Keyboard(self.sender, self.stop, lambda: self.modifier_at, lambda window: self.program, lambda: self.watcher and self.watcher.hotkey)
        self.mouse = Mouse(self.sender, self.stop, self.keyboard, self.own)

    def typed(self) -> str:
        """The text that has arrived, put together again from what went out."""
        out = b""
        for batch in w.sent:
            for e in batch:
                assert e["mark"] & 0xFFFF0000 == send.MARK
                if e.get("flags", 0) & 4 and not e["up"]:
                    out += e["scan"].to_bytes(2, "little")
                elif e.get("vk") and not e["up"] and e["vk"] in (0x0D, 0x09):
                    out += {0x0D: "\n", 0x09: "\t"}[e["vk"]].encode("utf-16-le")
        return out.decode("utf-16-le")

    def keys(self) -> list[str]:
        name = {s.vk: n for n, s in strokes.NAMED.items() if n != "XF86AudioPause" and n != "KP_Enter"} | {s.vk: c for c, s in strokes.US.items() if not s.shift}
        return [("-" if e["up"] else "+") + name.get(e["vk"], hex(e["vk"])) for batch in w.sent for e in batch if e.get("vk")]


@pytest.fixture
def h() -> Hand:
    return Hand()


def nowhere() -> None:
    pass


# ------------------------------------------------------------------ mouse


@pytest.mark.parametrize("desk", [(0, 0, 1920, 1080), (-1920, 0, 5760, 2160), (-2560, -1440, 6400, 3600), (0, 0, 1366, 768), (0, 0, 3840, 2160)])
def test_every_pixel_is_hit(h: Hand, desk: tuple) -> None:
    w.desk = desk
    for i in range(0, desk[2], 7):
        x, y = desk[0] + i, desk[1] + i % desk[3]
        h.sender.send(send.moved(x, y))
        assert w.cursor == (x, y)
    for x, y in ((desk[0], desk[1]), (desk[0] + desk[2] - 1, desk[1] + desk[3] - 1)):
        h.sender.send(send.moved(x, y))
        assert w.cursor == (x, y)


def test_a_click_is_one_piece_with_its_place(h: Hand) -> None:
    h.mouse.click(500, 300, "left", 1, [], "normal", 1)
    press, let_go = w.sent[-2], w.sent[-1]
    assert [e["mouse"] & 0x7FF for e in press] == [1, 2] and [e["mouse"] & 0x7FF for e in let_go] == [1, 4]
    assert press[1]["at"] == let_go[1]["at"] == (500, 300)
    assert h.own.log == ["forward 500 300", "aside", "back"]


def test_a_double_click_and_the_right_button(h: Hand) -> None:
    t = time.monotonic()
    h.mouse.click(5, 5, "left", 2, [], "fast", 1)
    assert [e["mouse"] & 0x7FE for b in w.sent for e in b if e["mouse"] & 0x7FE] == [2, 4, 2, 4] and time.monotonic() - t < 0.2
    w.sent.clear()
    h.mouse.click(5, 5, "right", 1, [], "fast", 1)
    assert [e["mouse"] & 0x7FE for b in w.sent for e in b if e["mouse"] & 0x7FE] == [8, 0x10]


def test_left_handed(h: Hand) -> None:
    w.swapped = True
    h.mouse.click(5, 5, "left", 1, [], "fast", 1)
    assert [e["mouse"] & 0x7FE for b in w.sent for e in b if e["mouse"] & 0x7FE] == [8, 0x10]


def test_ctrl_click_lets_go_of_ctrl(h: Hand) -> None:
    h.mouse.click(5, 5, "left", 1, ["Control_L"], "fast", 1)
    order = [("ctrl" if e.get("vk") else "button") + ("-" if e.get("up") or e.get("mouse", 0) & 4 else "+") for b in w.sent for e in b if e.get("vk") or e.get("mouse", 0) & 6]
    assert order == ["ctrl+", "button+", "button-", "ctrl-"] and not w.down


def test_nothing_is_pressed_when_something_else_has_come(h: Hand) -> None:
    def sure() -> None:
        raise Refused("stale")
    with pytest.raises(Refused):
        h.mouse.click(5, 5, "left", 1, ["Shift_L"], "fast", 1, sure)
    assert not any(e.get("mouse", 0) & 6 for b in w.sent for e in b) and not w.down


def test_a_stop_during_a_click_still_lets_go(h: Hand) -> None:
    def pressed() -> None:
        h.stop.person()
    h.mouse.go(50, 50, "fast", 1)
    w.after_send = None
    original = h.mouse._button

    def button(*a) -> None:
        original(*a)
        if a[1]:
            pressed()
    h.mouse._button = button
    with pytest.raises(Refused):
        h.mouse.click(50, 50, "left", 2, [], "fast", 1)
    assert [e["mouse"] & 6 for b in w.sent for e in b if e["mouse"] & 6] == [2, 4]           # one whole click, and no second


def test_a_held_pointer_is_told(h: Hand) -> None:
    w.held_back = True
    with pytest.raises(Refused) as e:
        h.mouse.click(500, 300, "left", 1, [], "fast", 1)
    assert e.value.code == "off_screen" and not any(x["mouse"] & 6 for b in w.sent for x in b)


def test_our_own_windows_stay_aside_until_the_button_is_up(h: Hand) -> None:
    original = h.mouse._button
    h.mouse._button = lambda b, pressed, at=None: (h.own.log.append("down" if pressed else "up"), original(b, pressed, at))
    h.mouse.click(50, 50, "left", 2, [], "fast", 1)
    assert h.own.log == ["forward 50 50", *["aside", "down", "up", "back"] * 2]


def test_a_drag_that_is_stopped_lets_go(h: Hand) -> None:
    def still():
        threading.Timer(0.1, h.stop.person).start()             # the button is down by now
        return lambda seconds: h.stop.wait(seconds, 1)
    with pytest.raises(Refused):
        h.mouse.drag(100, 100, 1400, 200, "slow", 1, still)
    assert [e["mouse"] & 6 for b in w.sent for e in b if e["mouse"] & 6] == [2, 4] and h.own.log[-1] == "back"


def test_a_drag(h: Hand) -> None:
    waited = []
    h.mouse.drag(100, 100, 400, 200, "fast", 1, lambda: waited.append)
    flat = [e for b in w.sent for e in b]
    down = next(i for i, e in enumerate(flat) if e["mouse"] & 2)
    up = next(i for i, e in enumerate(flat) if e["mouse"] & 4)
    assert flat[down]["at"] == (100, 100) and flat[up]["at"] == (400, 200) and up - down > 8 and waited == [1.0]


def test_the_wheel(h: Hand) -> None:
    h.mouse.scroll("down", 5, "normal", 1)
    assert [len(b) for b in w.sent] == [3, 2] and all(e["mouse"] == 0x800 and e["data"] == -120 for b in w.sent for e in b)
    w.sent.clear()
    h.mouse.scroll("right", 1, "normal", 1)
    assert w.sent[0][0]["mouse"] == 0x1000 and w.sent[0][0]["data"] == 120
    assert h.mouse.wheel_follows_pointer()
    w.routing = 1
    assert not h.mouse.wheel_follows_pointer()


# ------------------------------------------------------------------ keyboard

TEXT = "Dear all,\n\tสวัสดีครับ ผมชื่อต้น — 25 °C 😀👍🏽\r\nThe end"


@pytest.mark.parametrize("speed", ["slow", "normal", "fast"])
def test_text(h: Hand, speed: str) -> None:
    w.front = w.window(0, 0, 800, 600)
    h.keyboard.type(TEXT, speed, 1, w.front, nowhere)
    assert h.typed() == TEXT.replace("\r\n", "\n")
    assert max(len(b) for b in w.sent) == 4                      # one character at a time: an emoji is the longest
    assert not w.down


def test_text_stops_at_once(h: Hand) -> None:
    w.front = w.window(0, 0, 800, 600)
    threading.Timer(0.1, h.stop.person).start()
    t = time.monotonic()
    with pytest.raises(Refused) as e:
        h.keyboard.type("x" * 5000, "normal", 1, w.front, nowhere)
    assert e.value.code == "person" and time.monotonic() - t < 0.15
    assert 0 < len(h.typed()) < 200


def test_text_does_not_go_elsewhere(h: Hand) -> None:
    w.front = w.window(0, 0, 800, 600)
    n = []

    def check() -> None:
        n.append(1)
        if len(n) > 4:
            raise Refused("stale")
    with pytest.raises(Refused):
        h.keyboard.type("abcdefgh", "fast", 1, w.front, nowhere, check)
    assert h.typed() == "abcd"


def test_the_window_of_another_computer_gets_keys(h: Hand) -> None:
    w.front, h.program = w.window(0, 0, 800, 600), "mstsc.exe"
    h.keyboard.type("Hi!\n", "fast", 1, w.front, nowhere)
    assert h.keys() == ["+Shift_L", "+h", "-h", "-Shift_L", "+i", "-i", "+Shift_L", "+1", "-1", "-Shift_L", "+Return", "-Return"]
    w.sent.clear()
    with pytest.raises(Refused) as e:
        h.keyboard.type("abc ก", "fast", 1, w.front, nowhere)
    assert e.value.code == "bad" and not w.sent


def combo(h: Hand, text: str) -> list[str]:
    w.sent.clear()
    for c in keys.parse(text):
        h.keyboard.press(c, 1)
    assert not w.down
    return h.keys()


def test_combinations(h: Hand) -> None:
    assert combo(h, "ctrl+c") == ["+Control_L", "+c", "-c", "-Control_L"]
    assert combo(h, "alt+left") == ["+Alt_L", "+Left", "-Left", "-Alt_L"]
    assert w.sent[0][1]["scan"] == 0x4B and w.sent[0][1]["flags"] == 1                      # the arrow, not the 4 of the number pad
    assert combo(h, "ctrl++") == ["+Shift_L", "+Control_L", "+=", "-=", "-Control_L", "-Shift_L"]
    assert combo(h, "ctrl+k ctrl+s") == ["+Control_L", "+k", "-k", "-Control_L", "+Control_L", "+s", "-s", "-Control_L"]
    assert combo(h, "super") == ["+Super_L", "-Super_L"] and combo(h, "f24") == ["+F24", "-F24"]
    with pytest.raises(Refused):
        combo(h, "brightnessup")


def test_shortcuts_on_other_keyboards(h: Hand) -> None:
    w.layout, w.layouts = THAI, [THAI, US]
    assert combo(h, "ctrl+c") == ["+Control_L", "+c", "-c", "-Control_L"]
    assert combo(h, "ctrl+/") == ["+Control_L", "+/", "-/", "-Control_L"]                   # not the key of the 2, which has "/" in Thai
    w.layouts = [THAI]
    assert combo(h, "ctrl+/") == ["+Control_L", "+/", "-/", "-Control_L"]
    assert combo(h, "ctrl+ก") == ["+Control_L", "+d", "-d", "-Control_L"]
    w.layout, w.layouts = GERMAN, [GERMAN]
    assert combo(h, "ctrl+/") == ["+Shift_L", "+Control_L", "+7", "-7", "-Control_L", "-Shift_L"]
    assert combo(h, "ctrl+@") == ["+Shift_L", "+Control_L", "+2", "-2", "-Control_L", "-Shift_L"]         # AltGr is no part of a shortcut


def test_somebody_holds_ctrl_and_lets_go(h: Hand) -> None:
    w.down.add(0xA2)
    h.modifier_at = time.monotonic()
    threading.Timer(0.1, w.down.clear).start()
    combo(h, "a")
    assert h.keys() == ["+a", "-a"]


def test_a_hanging_win_key_opens_no_menu(h: Hand) -> None:
    w.down.add(0x5B)
    t = time.monotonic()
    assert combo(h, "a") == ["+0xe8", "-0xe8", "-Super_L", "+a", "-a"]
    assert 0.24 < time.monotonic() - t < 0.5


def test_keys_are_let_go_when_the_time_is_up(h: Hand) -> None:
    threading.Timer(0.05, lambda: h.stop.newer(2)).start()
    with pytest.raises(Refused):
        with h.keyboard.hold(keys.parse("shift+right")[0], 1):
            h.stop.wait(5, 1)
    assert h.keys() == ["+Shift_L", "+Right", "-Right", "-Shift_L"] and not w.down


def test_a_uac_prompt_is_told(h: Hand) -> None:
    w.input_desktop = False
    with pytest.raises(Refused) as e:
        h.keyboard.press(keys.parse("a")[0], 1)
    assert e.value.code == "locked"


def test_a_uac_prompt_while_something_is_held(h: Hand) -> None:
    with pytest.raises(Refused):
        with h.keyboard.hold(keys.parse("ctrl+shift+a")[0], 1):
            w.input_desktop = False
    h.keyboard.release()                                        # as the service does at the end of every action: must not fail
    assert w.down == {0xA2, 0xA0, 0x41}                         # nobody took it
    w.input_desktop, w.front = True, w.window(0, 0, 800, 600)
    h.keyboard.type("b", "fast", 1, w.front, nowhere)
    assert not w.down and h.keys()[-3:] == ["-a", "-Shift_L", "-Control_L"] and h.typed() == "b"
    w.sent.clear()
    with pytest.raises(Refused):
        with h.mouse._pressed("left", 1, (9, 9)):
            w.input_desktop = False
    h.mouse.release()
    w.input_desktop = True
    h.mouse.click(5, 5, "right", 1, [], "fast", 1)
    assert [e["mouse"] & 0x7FE for b in w.sent for e in b if e["mouse"] & 0x7FE] == [2, 4, 8, 0x10]


# ------------------------------------------------------------------ noticing the person


class Eyes(Hand):
    def __init__(self, clock: bool = False) -> None:
        super().__init__(watched=True)
        self.told: list[tuple] = []
        self.changes: list[str] = []
        self.watcher = Watcher(self.sender, self.stop, self.own, 1.0, lambda event, **p: self.told.append((event, p.get("kind") or p.get("name") or (p or None) and tuple(p.values()))),
                               self.changes.append, clock)
        self.watcher.start()
        assert self.watcher.ready.wait(2) and not self.watcher.failure

    def after(self, seconds: float = 0.06) -> list[tuple]:
        time.sleep(seconds)
        told, self.told[:] = self.told[:], []
        return told

    def arm(self, moves: bool = True) -> None:
        self.stop.newer(self.stop.generation + 1)
        self.watcher.arm(True, moves)
        time.sleep(0.03)


@pytest.fixture
def e():
    eyes = Eyes()
    yield eyes
    eyes.watcher.end()
    eyes.watcher.join(2)
    assert not eyes.watcher.is_alive()


def test_our_own_input_is_no_takeover(e: Eyes) -> None:
    w.front = w.window(0, 0, 1900, 1000)
    e.arm()
    g = e.stop.generation
    e.mouse.click(500, 300, "left", 2, ["Control_L"], "normal", g)
    e.keyboard.type("Hello ครับ 😀\n", "fast", g, w.front, nowhere)
    e.keyboard.press(keys.parse("ctrl+shift+left")[0], g)
    e.mouse.scroll("down", 5, "fast", g)
    assert e.after() == [] and e.watcher.armed


def test_what_does_not_come_back_was_not_done(e: Eyes, monkeypatch) -> None:
    monkeypatch.setattr(send, "BACK", 0.1)
    w.front, admin = w.window(0, 0, 800, 600), w.window(800, 0, 800, 600, 3000)
    w.levels[3000] = HIGH
    e.arm()
    g = e.stop.generation
    e.sender._number = e.sender._back = send.NUMBERS - 5        # it must not stumble when the numbers begin again
    for _ in range(12):
        e.keyboard.press(keys.parse("ctrl+a")[0], g)
    e.mouse.click(5, 5, "left", 1, [], "fast", g)
    e.mouse.scroll("down", 9, "fast", g)
    e.keyboard.type("ก", "fast", g, w.front, nowhere)
    w.person_mouse(0, 0, api.RI_MIDDLE_DOWN, device=None, extra=0x54444D31)          # our bar: it is no person, and proves nothing
    assert e.after() == [] and e.watcher.armed
    w.cursor, w.front = (300, 300), admin                       # Windows says "taken" to all of this, and throws it away
    for act in (lambda: e.keyboard.press(keys.parse("ctrl+a")[0], g), lambda: e.keyboard.type("ก", "fast", g, admin, nowhere),
                lambda: e.mouse.click(300, 300, "left", 1, [], "fast", g), lambda: e.mouse.click(400, 300, "left", 1, [], "fast", g),
                lambda: e.mouse.scroll("down", 3, "fast", g)):
        with pytest.raises(Refused) as r:
            act()
        assert r.value.code == "blind"
    e.keyboard.release()
    assert e.after() == []


def test_nobody_acts_unwatched(e: Eyes, monkeypatch) -> None:
    monkeypatch.setattr(send, "BACK", 0.1)
    w.front = w.window(0, 0, 800, 600)
    for act in (lambda: e.mouse.click(100, 100, "left", 1, [], "fast", 1), lambda: e.keyboard.type("a", "fast", 1, w.front, nowhere)):
        with pytest.raises(Refused) as r:
            act()                                               # not armed: a hand on the mouse would not stop us
        assert r.value.code == "blind"
    assert not w.down and e.typed() == ""


def test_our_own_shortcut_is_not_pressed(e: Eyes) -> None:
    assert e.watcher.set_hotkey("super+shift+j") == ""
    e.arm()
    for same in ("super+shift+j", "shift+win+j"):
        with pytest.raises(Refused) as r:
            e.keyboard.press(keys.parse(same)[0], e.stop.generation)
        assert r.value.code == "own_window"
    e.keyboard.press(keys.parse("super+j")[0], e.stop.generation)
    assert e.after() == []


def test_a_hand_on_the_mouse(e: Eyes) -> None:
    e.arm()
    for _ in range(3):
        w.person_mouse(1, 1)                                    # a tremor
    assert e.after() == []
    for _ in range(5):
        w.person_mouse(3, 0)
    assert e.after()[0] == ("takeover", "move") and not e.watcher.armed
    with pytest.raises(Refused):
        e.stop.check(e.stop.generation)
    w.person_mouse(0, 0, api.RI_LEFT_DOWN)
    assert e.after() == [("person", "button")]


@pytest.mark.parametrize("what, kind", [(dict(flags=api.RI_LEFT_DOWN), "button"), (dict(flags=api.RI_WHEEL, data=-120), "scroll"), (dict(flags=api.RI_HWHEEL, data=120), "scroll"),
                                        (dict(flags=api.RI_LEFT_DOWN, device=None, extra=0xFF515780), "button")])
def test_buttons_wheel_and_touch(e: Eyes, what: dict, kind: str) -> None:
    e.arm(moves=False)
    w.person_mouse(500, 500)
    assert e.after() == []                                      # while the AI only thinks, the mouse may move
    w.person_mouse(**what)
    assert e.after() == [("takeover", kind)]


def test_a_touchpad_has_no_device_and_is_the_person_all_the_same(e: Eyes) -> None:
    e.arm()
    w.person_mouse(30, 0, device=None)
    assert e.after() == [("takeover", "move")]


def test_a_remote_desktop(e: Eyes) -> None:
    e.arm()
    w.person_mouse(20000, 20000, device=None, extra=100, absolute=True)          # RustDesk marks its own with 100
    w.person_mouse(21000, 20000, device=None, extra=100, absolute=True)
    assert e.after() == [("takeover", "move")]
    e.arm()
    w.person_key(0x41, device=None, extra=100)
    assert e.after() == [("takeover", "key")]


def test_a_key_that_comes_back_without_our_mark(e: Eyes) -> None:
    e.arm()
    e.keyboard.press(keys.parse("ctrl+c")[0], e.stop.generation)
    for vk, pressed in ((0xA2, True), (0x43, True), (0x43, False), (0xA2, False)):
        w.person_key(vk, pressed, device=None)
    assert e.after() == []
    time.sleep(send.KEEP)
    w.person_key(0x43, device=None)
    assert e.after() == [("takeover", "key")]


def test_an_input_method_that_sends_every_key_again(e: Eyes) -> None:
    w.resent = True
    e.arm()
    for _ in range(3):
        e.keyboard.press(keys.parse("ctrl+shift+left")[0], e.stop.generation)       # neither "blind" nor a takeover
    assert e.after() == [] and e.watcher.armed


def test_modifiers_alone_mean_nothing_yet_but_win_does(e: Eyes) -> None:
    e.arm()
    w.person_key(0xA2)
    w.person_key(0xA2, False)
    assert e.after() == [] and time.monotonic() - e.watcher.modifier_at < 1
    w.person_key(0x5B)
    assert e.after() == []
    w.person_key(0x5B, False)                                   # now the Start menu opens
    assert e.after() == [("takeover", "key")]


def test_escape_twice(e: Eyes) -> None:
    w.person_key(0x1B)
    w.person_key(0x1B)                                          # it repeats while it is held
    w.person_key(0x1B, False)
    assert ("esc2", None) not in e.after()
    w.person_key(0x1B)
    assert e.after() == [("esc2", None)] and e.stop.ended_by_person


def test_the_shortcut(e: Eyes) -> None:
    assert e.watcher.set_hotkey("j") == "bad" and e.watcher.set_hotkey("super") == "bad"
    w.taken.add((8, 0x4A))
    assert e.watcher.set_hotkey("super+j") == "taken"
    assert e.watcher.set_hotkey("super+shift+j") == "" and e.watcher.set_hotkey("super+shift+j") == ""
    e.arm()
    for vk in (0x5B, 0xA0, 0x4A):
        w.person_key(vk)
    for vk in (0x4A, 0xA0, 0x5B):
        w.person_key(vk, False)
    assert e.after() == [("hotkey", "open")] and e.watcher.armed
    assert e.watcher.set_hotkey("ctrl+alt+j") == "" and list(w.hotkeys) == [(3, 0x4A)]


def test_keys_in_a_window_are_counted(e: Eyes) -> None:
    w.front = w.window(0, 0, 800, 600)
    for vk in (0x41, 0x42, 0xA2):
        w.person_key(vk)
    e.after()
    assert e.watcher.typed == {w.front: 2}


def test_a_click_that_pastes_into_a_terminal(e: Eyes) -> None:
    console, page = w.window(0, 0, 800, 600, kind="ConsoleWindowClass"), w.window(800, 0, 800, 600)
    w.bring(page)
    assert set(w.raw) == {6} and e.own.last_front == page
    w.bring(console)
    assert set(w.raw) == {2, 6} and e.own.last_front == console
    bar = w.window(0, 0, 40, 40, ME)
    e.own.windows.add(bar)
    w.bring(bar)                                                # going to our bar changes nothing
    assert set(w.raw) == {2, 6} and e.own.last_front == console
    w.cursor = 50, 50
    w.person_mouse(flags=api.RI_RIGHT_DOWN)                     # nothing is armed: the text is there before anybody asked for anything
    w.person_mouse(flags=api.RI_LEFT_DOWN)
    assert e.after() == [] and e.watcher.typed == {console: 1}
    w.cursor = 850, 50
    w.person_mouse(flags=api.RI_RIGHT_DOWN)                     # elsewhere it opens a menu
    assert e.after() == [] and e.watcher.typed == {console: 1}
    w.bring(page)
    assert set(w.raw) == {6}


def test_our_own_bar(e: Eyes) -> None:
    bar = w.window(0, 0, 400, 60, ME)
    e.own.windows.add(bar)
    e.arm()
    w.front, w.cursor = bar, (50, 20)
    w.person_mouse(0, 0, api.RI_LEFT_DOWN)
    w.person_key(0x41)
    assert e.after() == [] and e.watcher.armed and not e.watcher.typed


def test_the_mouse_is_only_watched_when_needed(e: Eyes) -> None:
    assert set(w.raw) == {6}
    e.arm()
    assert set(w.raw) == {2, 6}
    e.watcher.arm(False)
    time.sleep(0.03)
    assert set(w.raw) == {6}
    e.watcher.clicks = True
    time.sleep(0.03)
    w.person_mouse(0, 0, api.RI_RIGHT_DOWN)
    assert e.after() == [("person_click", (100, 100, 3))]


def test_another_desktop(e: Eyes) -> None:
    w.person_key(0xA2)
    time.sleep(0.03)
    w.switch_desktop(False)
    w.tell_session(api.WTS_SESSION_LOCK)
    e.after()
    assert e.changes == ["desktop", "session"] and not e.watcher._held


def test_right_after_signing_in(monkeypatch) -> None:
    reset = w.reset
    monkeypatch.setattr(w, "reset", lambda: (reset(), setattr(w, "not_yet", 2)))
    eyes = Eyes()
    try:
        for _ in range(3):
            w.person_key(0x41)
            time.sleep(0.03)
        assert eyes.watcher._session and w.not_yet < 0
    finally:
        eyes.watcher.end()
        eyes.watcher.join(2)


def test_the_clock_sees_what_raw_input_does_not() -> None:
    eyes = Eyes(clock=True)
    try:
        eyes.arm()
        eyes.mouse.go(300, 300, "fast", eyes.stop.generation)
        assert eyes.after(0.2) == []
        w.packet()
        assert eyes.after(0.2) == [("takeover", "key")]
    finally:
        eyes.watcher.end()
        eyes.watcher.join(2)


def test_eight_thousand_events_a_second(e: Eyes) -> None:
    e.arm(moves=False)
    t = time.process_time()
    for _ in range(4000):
        w.person_mouse(1, 0)
    assert e.after(0.3) == [] and not w.queue
    print("4000 events:", round(time.process_time() - t, 2), "s of processor time, the imitation included")


# ------------------------------------------------------------------ reach, foreground, clipboard, power


def test_windows_with_higher_rights() -> None:
    w.reset()
    r = reach.Reach()
    ordinary, admin = w.window(0, 0, 800, 600), w.window(800, 0, 800, 600, 3000)
    w.levels[3000] = HIGH
    w.front = ordinary
    assert r.keys() and r.mouse(10, 10) and not r.mouse(900, 10)
    w.front = admin
    assert not r.keys() and not r.mouse(10, 10)
    w.levels[4000] = None                                       # Windows does not even let us ask
    assert r.beyond(w.window(0, 0, 10, 10, 4000)) and not r.beyond(0)
    w.levels[5000], vm = 0x4000, w.window(0, 700, 800, 300)     # the screen of a virtual machine, in an ordinary window
    w.part(vm, 5000)
    w.front = ordinary
    assert api.root_at(10, 710) == vm and not r.mouse(10, 710) and r.keys()
    w.front = vm
    assert not r.beyond(vm) and not r.keys() and r.mouse(10, 300)


def test_what_is_on_the_screen() -> None:
    w.reset()
    lock = reach.Lock()
    assert lock.state() == "" and not lock.is_on()
    w.input_desktop = False
    assert lock.state() == ""                                   # not asked again until somebody says so
    lock.ask_again()
    assert lock.state() == "uac"
    w.locked = True
    lock.ask_again()
    assert lock.state() == "locked"
    w.locked, w.active = False, False
    lock.ask_again()
    assert lock.state() == "away"


def test_bringing_a_window_forward(h: Hand) -> None:
    other, mine = w.window(0, 0, 800, 600), w.window(0, 0, 800, 600)
    w.front = mine
    assert forward.activate(other, h.sender) and w.front == other
    assert w.sent == [[{"mouse": 0, "data": 0, "x": 0, "y": 0, "mark": send.MARK, "at": (100, 100)}]]          # nothing moved, nothing pressed
    question = w.window(10, 10, 100, 100)
    w.windows[mine].update(small=True, question=question)
    assert forward.activate(mine, h.sender) and w.front == question and not w.windows[mine]["small"]
    assert not forward.activate(12345, h.sender)


def test_a_menu_is_closed_first(h: Hand) -> None:
    other = w.window(0, 0, 800, 600)
    w.menu = True
    w.after_send = lambda: setattr(w, "menu", False)
    assert forward.activate(other, h.sender) and h.keys() == ["+Escape", "-Escape"]


def test_the_clipboard_is_given_back() -> None:
    w.reset()
    before = [(13, "ของเดิม\0".encode("utf-16-le")), (8, b"DIB" * 100), (0xC123, b"<html>")]
    w.clip = [*before, (1, b"old"), (2, b""), (17, b"x")]
    seen = []
    clipboard.READ_BY_THEN = 0.01
    with clipboard.lent("ข้อความ\n2", 99):
        seen = dict(w.clip)[13].decode("utf-16-le")
        assert w.formats[clipboard.SECRET] in dict(w.clip)
    assert seen == "ข้อความ\r\n2\0" and [c for c in w.clip if c[0] in (13, 8, 0xC123)] == before


def test_what_the_person_copies_meanwhile_stays() -> None:
    w.reset()
    with clipboard.lent("a", 99):
        w.clip, w.sequence = [(13, b"b\0\0\0")], w.sequence + 1
    assert w.clip == [(13, b"b\0\0\0")]


def test_a_clipboard_that_cannot_be_copied_is_left_alone() -> None:
    w.reset()
    w.clip = [(14, b"")]
    with pytest.raises(clipboard.Unwilling):
        with clipboard.lent("a", 99):
            raise AssertionError
    assert w.clip == [(14, b"")]


def test_power_and_process() -> None:
    w.reset()
    awake = forward.Awake()
    awake.set(True)
    awake.set(True)
    assert list(w.wishes.values()) == [{0, 1}]
    awake.set(False)
    assert not w.wishes
    process.begin()
    assert w.dpi == -4 and w.throttle == [(1, 1, 0), (1, 4, 0)]
    process.begin()                                             # as if the manifest had said it already
    w.dpi = -2                                                  # it has said something less: made-up pixels on the second screen
    with pytest.raises(RuntimeError):
        process.begin()
    exact = process.Exact()
    exact.set(True)
    exact.set(True)
    assert w.exact == 1
    exact.set(False)
    assert w.exact == 0
