"""What the watch on Windows takes for the person, and what for us."""
import threading
import time
from contextlib import contextmanager

import pytest

from khubin.driver import keys
from khubin.driver.stop import Refused
from khubin.driver.win import api, watch, windows
from khubin.driver.win import ledger as ledger_

from . import fake
from .fake import ME


def nowhere() -> None: ...


def test_our_own_input_is_no_takeover(d):
    d.program()
    d.mouse.click(500, 300, "left", 2, ["Control_L"], "normal", d.g)
    d.keyboard.type("Hello ครับ 😀\n", "fast", d.g, d.w.front, nowhere)
    d.keyboard.press(keys.parse("ctrl+shift+left")[0], d.g)
    d.mouse.scroll("down", 5, "fast", d.g)
    assert d.after() == [] and d.person.armed


def test_a_hand_on_the_mouse(d):
    for _ in range(3):
        d.w.person_mouse(1, 1)                                  # a tremor
    assert d.after() == []
    for _ in range(5):
        d.w.person_mouse(3, 0)
    assert d.after()[0] == ("takeover", "move") and not d.person.armed
    with pytest.raises(Refused):
        d.stop.check(d.g)
    d.w.person_mouse(0, 0, api.RI_LEFT_DOWN)
    assert d.after() == [("person", "button")]


@pytest.mark.parametrize("what, kind", [(dict(flags=api.RI_LEFT_DOWN), "button"), (dict(flags=api.RI_WHEEL, data=-120), "scroll"),
                                        (dict(flags=api.RI_HWHEEL, data=120), "scroll"),
                                        (dict(flags=api.RI_LEFT_DOWN, device=None, extra=0xFF515780), "button"), (dict(dx=30, device=None), "move")])
def test_buttons_wheel_touch_and_a_touchpad(d, what, kind):
    """A touchpad has no device either, and is the person all the same."""
    if kind != "move":
        d.new(moves=False)
        d.w.person_mouse(500, 500)
        d.w.person_mouse(30, 0, device=None, extra=0xFF515780)      # a finger that glides
        assert d.after() == []                                  # while the AI only thinks, the mouse may move
    d.w.person_mouse(**what)
    assert d.after() == [("takeover", kind)]


def test_a_remote_desktop(d):
    d.w.person_mouse(20000, 20000, device=None, extra=100, absolute=True)       # RustDesk marks its own with 100
    d.w.person_mouse(21000, 20000, device=None, extra=100, absolute=True)
    assert d.after() == [("takeover", "move")]
    d.new()
    d.w.person_key(0x41, device=None, extra=100)
    assert d.after() == [("takeover", "key")]


def test_a_key_that_comes_back_without_our_mark(d):
    d.keyboard.press(keys.parse("ctrl+c")[0], d.g)
    for vk, pressed in ((0xA2, True), (0x43, True), (0x43, False), (0xA2, False)):
        d.w.person_key(vk, pressed, device=None)
    assert d.after() == []
    d.w.tick += ledger_.KEEP
    d.w.person_key(0x43, device=None)
    assert d.after() == [("takeover", "key")]


def test_an_input_method_that_sends_every_key_again(d):
    d.w.resent = True
    for _ in range(3):
        d.keyboard.press(keys.parse("ctrl+shift+left")[0], d.g)     # neither "blind" nor a takeover
    assert d.after() == [] and d.person.armed


def test_the_shortcut(d):
    hotkey = lambda text: d.watch.set_hotkey(keys.parse(text)[0])
    assert hotkey("j") == "bad" and hotkey("super") == "bad"
    d.w.taken.add((8, 0x4A))
    assert hotkey("super+j") == "taken"
    assert hotkey("super+shift+j") == "" and hotkey("super+shift+j") == ""
    d.own.set([], [d.w.window(0, 0, 100, 40, 1234)], 0)
    for vk in (0x5B, 0xA0, 0x4A):
        d.w.person_key(vk)
    for vk in (0x4A, 0xA0, 0x5B):
        d.w.person_key(vk, False)
    assert d.after() == [("hotkey", "open")] and d.person.armed and d.w.allowed == [1234]      # our bar may take the keyboard now
    assert hotkey("ctrl+alt+j") == "" and list(d.w.hotkeys) == [(3, 0x4A)]


def test_escape_twice_and_win_alone(d):
    d.w.person_key(0xA2)
    d.w.person_key(0xA2, False)
    d.w.person_key(0x5B)
    assert d.after() == [] and time.monotonic() - d.person.modifier_at < 1
    d.w.person_key(0x5B, False)                                 # now the Start menu opens
    assert d.after() == [("takeover", "key")]
    for pressed in (True, True, False):                         # it repeats while it is held
        d.w.person_key(0x1B, pressed)
    assert ("esc2",) not in d.after()
    d.w.person_key(0x1B)
    assert d.after() == [("esc2",)]


def test_what_is_typed_and_pasted_is_counted(d):
    console, page = d.w.window(0, 0, 800, 600, kind="ConsoleWindowClass"), d.w.window(800, 0, 800, 600)
    d.w.bring(page)
    assert d.own.last_front == page
    d.w.bring(console)
    for vk in (0x41, 0x42, 0xA2):
        d.w.person_key(vk)
    d.w.cursor = 50, 50
    d.w.person_mouse(flags=api.RI_RIGHT_DOWN)
    d.after()
    d.w.cursor = 850, 50
    d.w.person_mouse(flags=api.RI_RIGHT_DOWN)                   # elsewhere it opens a menu
    d.after()
    assert d.own.last_front == console and d.person.typed == {console: 3}


def test_our_own_bar(d):
    bar = d.w.window(0, 0, 400, 60, ME, ex=windows.TOOL)
    d.own.set([], [bar], 0)
    d.w.front, d.w.cursor = bar, (50, 20)
    d.w.person_mouse(0, 0, api.RI_LEFT_DOWN)
    d.w.person_key(0x41)
    assert d.after() == [] and d.person.armed and not d.person.typed


def test_a_rest(d):
    before = d.person.gaps
    d.watch.rest(True)
    time.sleep(0.05)
    assert not d.watch.sees() and not d.w.raw
    d.w.person_key(0x41)
    d.watch.rest(False)
    time.sleep(0.05)
    assert d.watch.sees() and set(d.w.raw) == {2, 6} and d.after() == [] and d.person.gaps == before + 1


def test_keys_of_another_desktop_are_forgotten(d):
    d.w.person_key(0xA2)
    time.sleep(0.03)
    d.w.switch_desktop(False)
    assert not d.person.held


def test_the_thread_sleeps_when_nothing_happens(d):
    """Windows goes on believing that there is raw input until somebody looks for its messages; GetRawInputBuffer does not count."""
    d.w.person_key(0x41)
    d.w.person_key(0x41, False)
    d.after(0.05)
    before = d.w.waits
    d.after(0.6)
    assert d.w.waits - before <= 2


def test_nothing_is_lost_between_the_two_ways_of_reading(d, monkeypatch):
    """An event that comes when the buffer has just been found empty is fetched as a message."""
    monkeypatch.setattr(watch, "MANY", 1)
    original, n = fake.Windows.GetRawInputBuffer, []

    def late(self, p, size, header):
        got = original(self, p, size, header)
        if not got and len(n) < 3:
            n.append(1)
            d.w.person_key(0x40 + len(n))
        return got
    monkeypatch.setattr(fake.Windows, "GetRawInputBuffer", late)
    d.program()
    d.w.person_key(0x50)
    d.after(0.1)
    assert d.person.typed == {d.w.front: 4} and not d.w.queue and not d.w.taken_out


@contextmanager
def busy(d):
    """The computer has no time for the thread that watches."""
    over = threading.Event()
    d.watch._inside(lambda: over.wait(5))
    yield
    over.set()


@pytest.mark.parametrize("clock", [1_000_000, 0xFFFFFFFF - 50])          # it begins again at 0 after 49 days
def test_the_enter_that_has_sent_the_request_is_no_takeover_when_we_are_late(d, clock):
    """What counts is when it was pressed, not when this thread gets to it."""
    d.person.arm(False)
    d.w.tick = clock
    with busy(d):
        d.w.person_key(0x0D)
        d.person.arm(True)
        d.w.tick += 900
    assert d.after(0.1) == [] and d.person.armed
    with busy(d):
        d.w.person_key(0x41)
        d.w.tick += 20                                          # late again, but it was pressed after the beginning
    assert d.after(0.1) == [("takeover", "key")]


@pytest.mark.parametrize("wrong", [5000, -5000])
def test_a_message_with_a_wrong_time_counts_as_one_of_now(d, wrong):
    with busy(d):
        d.w.person_key(0x41)
        d.w.tick += wrong
    assert d.after(0.1) == [("takeover", "key")]


def test_a_thread_that_hangs_sees_nothing(d, monkeypatch):
    monkeypatch.setattr("khubin.driver.win.watch.SLEEPS", 0.1)
    monkeypatch.setattr(d.person, "wheel", lambda: time.sleep(0.4))
    d.w.person_mouse(flags=api.RI_WHEEL, data=120)
    time.sleep(0.25)
    assert not d.watch.sees()
    time.sleep(0.25)
