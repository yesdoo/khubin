"""Mouse and keyboard on Windows: what goes out, and what is believed to have arrived."""
import threading
import time

import pytest

from khubin.driver import keys
from khubin.driver.stop import Refused
from khubin.driver.win import boxes, clipboard, forward, process, reach, send, strokes
from khubin.driver.win import keyboard as keyboard_
from khubin.driver.system import Monitor, NotHere
from tests.pace import SLOW

from . import fake
from .fake import GERMAN, HIGH, THAI, US


def nowhere() -> None: ...


# ------------------------------------------------------------------ mouse


@pytest.mark.parametrize("desk", [(0, 0, 1920, 1080), (-1920, 0, 5760, 2160), (-2560, -1440, 6400, 3600), (0, 0, 1366, 768)])
def test_every_pixel_is_hit(d, desk):
    d.w.desk = desk
    for x, y in [*((desk[0] + i, desk[1] + i % desk[3]) for i in range(0, desk[2], 7)), (desk[0] + desk[2] - 1, desk[1] + desk[3] - 1)]:
        send.sender().send(send.moved(x, y))
        assert d.w.cursor == (x, y)


def test_a_click_is_one_piece_with_its_place(d):
    d.mouse.click(500, 300, "left", 1, [], "normal", d.g)
    press, let_go = d.w.sent[-2], d.w.sent[-1]
    assert [e["mouse"] & 0x7FF for e in press] == [1, 2] and [e["mouse"] & 0x7FF for e in let_go] == [1, 4]
    assert press[1]["at"] == let_go[1]["at"] == (500, 300) and d.after() == []


def test_the_second_monitor_and_the_left_handed(d):
    d.w.desk, d.w.swapped = (-1920, 0, 3840, 1180), True
    d.screen.use(Monitor(7, -1920, 100, 1920, 1080, 1.5))
    d.hand.to(10, 20)
    assert d.w.cursor == (-1910, 120) and d.screen.pointer() == (10, 20)
    d.hand.button("left", True, (30, 40))
    d.hand.button("left", False)
    d.hand.wheel("left", 2)
    d.hand.wheel("down", 1)
    assert d.buttons() == [8, 0x10] and d.w.cursor == (-1890, 140) and d.after() == []
    assert [(e["mouse"], e["data"]) for b in d.w.sent for e in b if e["mouse"] & 0x1800] == [(0x1000, -120)] * 2 + [(0x800, -120)]


def test_a_program_that_holds_the_pointer(d):
    d.w.held_back = True
    with pytest.raises(Refused) as e:
        d.mouse.click(500, 300, "left", 1, [], "fast", d.g)
    assert e.value.code == "off_screen" and not d.buttons()


def test_a_part_that_belongs_to_somebody_above_us(d):
    """The screen of a virtual machine, in an ordinary window."""
    d.w.levels[5000], vm = 0x4000, d.program()
    d.w.part(vm, 5000)
    with pytest.raises(Refused) as e:
        d.hand.button("left", True, (50, 50))
    assert e.value.code == "out_of_reach" and not d.buttons()


# ------------------------------------------------------------------ text

TEXT = "Dear all,\n\tสวัสดีครับ ผมชื่อต้น — 25 °C 😀👍🏽\r\nThe end"


@pytest.mark.parametrize("speed", ["slow", "normal", "fast"])
def test_text(d, speed):
    d.keyboard.type(TEXT, speed, d.g, d.program(), nowhere)
    assert d.typed() == TEXT.replace("\r\n", "\n") and not d.w.down
    assert max(len(b) for b in d.w.sent) == 4            # one character at a time; an emoji is the longest


def test_text_stops_at_once(d):
    d.program(kind="Chrome_WidgetWin_1")
    then = []

    def hand() -> None:
        d.w.person_mouse(300, 0)
        then.append(len(d.typed()))
    threading.Timer(0.1, hand).start()
    with pytest.raises(Refused) as e:
        d.keyboard.type("x" * 5000, "normal", d.g, d.w.front, nowhere)
    # Counted in characters and not in time: a thread that has to wait for a processor is late, but then it does not type either.
    assert e.value.code == "person" and 0 < then[0] <= len(d.typed()) <= then[0] + 4


def test_text_does_not_go_elsewhere(d):
    n = []

    def check() -> None:
        n.append(1)
        if len(n) > 4:
            raise Refused("stale")
    with pytest.raises(Refused):
        d.keyboard.type("abcdefgh", "fast", d.g, d.program(), nowhere, check)
    assert d.typed() == "abcd"


def test_the_window_of_another_computer_gets_keys(d):
    d.w.files[fake.OTHERS] = r"C:\Windows\System32\mstsc.exe"
    d.keyboard.type("Hi!\n", "fast", d.g, d.program(), nowhere)
    assert d.keys() == ["+Shift_L", "+h", "-h", "-Shift_L", "+i", "-i", "+Shift_L", "+1", "-1", "-Shift_L", "+Return", "-Return"]
    d.w.sent.clear()
    for no_key_for_it in ("abc ก", "ok 😀"):
        with pytest.raises(Refused) as e:
            d.keyboard.type(no_key_for_it, "fast", d.g, d.w.front, nowhere)
        assert e.value.code == "bad" and not d.w.sent


@pytest.mark.parametrize("burst, text", [(False, "The quick fox. สวัสดีครับ วันนี้ 25 °C 😀👍🏽 aabbcc"), (True, "The quick fox. สวัสดีครับ วันนี้ 25 °C aabbcc")])
def test_a_program_that_cannot_keep_up_gets_every_character(d, burst, text):
    """It moves only when we wait for it, so it could not be slower. (One that always works in bursts would break an emoji, whose halves go out
    together.)"""
    d.w.program = fake.Program(burst)
    d.keyboard.type(text, "fast", d.g, d.program(), nowhere)
    assert d.w.program.text == text and not d.w.program.queue


def test_why_it_waits(d):
    """Without that a program that fetches many keys at once finds the last character behind all of them, as Notepad of Windows 11 did."""
    d.program()
    d.w.program = fake.Program(burst=True)
    for ch in "abcdef":
        send.sender().character(ch)
    for _ in range(20):
        d.w.program.look()
    assert d.w.program.text == "ffffff"


def test_a_program_that_is_busy_or_hangs(d, monkeypatch):
    free_at = time.monotonic() + 0.3
    d.program()
    d.w.program = fake.Program(True, lambda: time.monotonic() < free_at)
    d.keyboard.type("abc", "fast", d.g, d.w.front, nowhere)
    assert d.w.program.text == "abc" and time.monotonic() >= free_at
    monkeypatch.setattr(keyboard_, "STUCK", 0.2)
    d.w.program.busy = lambda: True
    with pytest.raises(Refused) as e:
        d.keyboard.type("abc", "fast", d.g, d.w.front, nowhere)
    assert e.value.code == "stale"


def in_box(d, kind: str, box: fake.Box, text: str) -> str:
    d.w.clip = [(13, "old\0".encode("utf-16-le"))]
    d.program(kind=kind)
    d.w.program = fake.Program(False)
    d.w.program.box = box
    try:
        d.keyboard.type(text, "fast", d.g, d.w.front, nowhere)
    finally:
        assert dict(d.w.clip)[13] == "old\0".encode("utf-16-le") and not d.w.down          # whatever happens, the person has theirs back
    return box.text.decode("utf-16-le").replace("\r\n", "\r").replace("\r", "\n")


def test_which_way(d):
    def way(program: str, window: str, box: str) -> str:
        return boxes.way(program, d.w.window(0, 0, 9, 9, kind=window), d.w.window(0, 0, 9, 9, kind=box))
    assert way("mstsc.exe", "TscShellContainerClass", "IHWindowClass") == "keys"
    assert way("Notepad.exe", "Notepad", "RichEditD2DPT") == "paste"
    assert way("notepad.exe", "Notepad", "Edit") == way("app.exe", "x", "WindowsForms10.EDIT.app.0.1") == "characters"
    assert way("chrome.exe", "Chrome_WidgetWin_1", "Chrome_RenderWidgetHostHWND") == "characters"
    assert way("ApplicationFrameHost.exe", "ApplicationFrameWindow", "Windows.UI.Core.CoreWindow") == way("winword.exe", "OpusApp", "_WwG") == "careful"


LINES = "Dear all,\n\tสวัสดีครับ — 25 °C 😀👍🏽\nThe end"


def test_notepad_gets_it_over_the_clipboard(d, monkeypatch):
    began = time.monotonic()
    assert in_box(d, "RichEditD2DPT", fake.Box("a\rb😀", change=lambda c: "%"), LINES) == "a\nb😀" + LINES
    assert d.keys() == ["+Control_L", "+v", "-v", "-Control_L"] and time.monotonic() - began < 1            # it is seen to have come: nobody waits


def test_notepad_without_a_clipboard(d, monkeypatch):
    monkeypatch.setattr(clipboard, "PAUSE", 0.001)
    d.w.clip_open = True
    assert in_box(d, "RichEditD2DPT", fake.Box(change=lambda c: "%"), LINES) == LINES
    assert not any(e.get("flags", 0) & 4 for batch in d.w.sent for e in batch)              # none without a key


def test_notepad_that_does_not_paste(d, monkeypatch):
    """It may do so later: typed after that, the text would stand there twice."""
    monkeypatch.setattr(keyboard_, "PASTES", 0.05)
    box = fake.Box(pastes=False)
    with pytest.raises(Refused) as e:
        in_box(d, "RichEditD2DPT", box, LINES)
    assert e.value.code == "garbled" and not box.text


def test_notepad_that_has_only_just_started(d, monkeypatch):
    """Its text box does not answer yet, and a moment before it is not even there. What was sent then has got mixed up with the keys after it."""
    real, there = boxes.caret, time.monotonic() + 0.3
    monkeypatch.setattr(boxes, "caret", lambda box: real(box) if time.monotonic() > there else None)
    assert in_box(d, "RichEditD2DPT", fake.Box(change=lambda c: "%"), LINES) == LINES and d.keys() == ["+Control_L", "+v", "-v", "-Control_L"]
    notepad = d.program(kind="Notepad")
    site = d.w.window(0, 0, 9, 9, kind="Windows.UI.Input.InputSite.WindowClass")
    assert boxes.waking(notepad, notepad) and boxes.waking(notepad, site) and not boxes.waking(site, site)
    d.w.windows[d.w.part(notepad, fake.OTHERS)]["kind"] = "RichEditD2DPT"
    assert not boxes.waking(notepad, site)                      # the line for searching has the keyboard


@pytest.mark.parametrize("rich", [True, False])
def test_an_old_text_box_is_looked_at(d, rich):
    assert in_box(d, "RICHEDIT50W" if rich else "Edit", fake.Box("a\rb" if rich else "a\r\nb", rich), LINES) == "a\nb" + LINES
    assert "+v" not in d.keys()


def test_wrong_text_is_written_over_once(d, monkeypatch):
    monkeypatch.setattr(keyboard_, "SETTLE", 0.05)
    monkeypatch.setattr(keyboard_, "PASTES", 0.05)
    assert in_box(d, "Edit", fake.Box("before ", False, lambda c: "%"), "ภาษาไทย 😀") == "before ภาษาไทย 😀"
    box = fake.Box("before ", False, lambda c: "%")
    with pytest.raises(Refused) as e:                               # Enter may have sent it: not a second time
        in_box(d, "Edit", box, "one\ntwo")
    assert e.value.code == "garbled" and "%%%" in str(e.value) and "+v" not in d.keys()[8:]
    box = fake.Box("", False, lambda c: c.upper(), pastes=False)
    with pytest.raises(Refused) as e:
        in_box(d, "Edit", box, "abc")
    assert e.value.code == "garbled" and box.marked == (3, 3)


def test_a_password_is_not_read(d):
    assert in_box(d, "Edit", fake.Box("", False, lambda c: "%", secret=0x25CF), "abc") == "%%%"             # and nothing is said about it


def test_a_program_that_nobody_has_tried_gets_it_slowly(d):
    d.program(kind="OpusApp")
    began = time.monotonic()
    d.keyboard.type("x" * 20, "fast", d.g, d.w.front, nowhere)
    assert time.monotonic() - began >= 19 * 0.015


# ------------------------------------------------------------------ combinations


def combo(d, text: str) -> list[str]:
    d.w.sent.clear()
    for c in keys.parse(text):
        d.keyboard.press(c, d.g)
    assert not d.w.down
    return d.keys()


def test_combinations(d):
    assert combo(d, "ctrl+c") == ["+Control_L", "+c", "-c", "-Control_L"]
    assert combo(d, "alt+left") == ["+Alt_L", "+Left", "-Left", "-Alt_L"]
    assert d.w.sent[0][1]["scan"] == 0x4B and d.w.sent[0][1]["flags"] == 1                  # the arrow, not the 4 of the number pad
    assert combo(d, "ctrl++") == ["+Shift_L", "+Control_L", "+=", "-=", "-Control_L", "-Shift_L"]
    assert combo(d, "ctrl+k ctrl+s") == ["+Control_L", "+k", "-k", "-Control_L", "+Control_L", "+s", "-s", "-Control_L"]
    assert combo(d, "super") == ["+Super_L", "-Super_L"] and combo(d, "f24") == ["+F24", "-F24"]
    with pytest.raises(Refused):
        combo(d, "brightnessup")
    assert d.after() == []


@pytest.mark.parametrize("answers_at_first", [0, 1])
def test_a_program_that_is_too_busy_to_answer_has_not_done_it_yet(d, monkeypatch, answers_at_first):
    """While the first text goes into a new Notepad, it says nothing for up to a second. That was taken for a caret that had moved; and when it said nothing
    from the beginning, its first answer was."""
    d.program(kind="RichEditD2DPT")
    d.w.program = fake.Program(False)
    box = d.w.program.box = fake.Box("abc")
    real, asked = boxes.caret, []
    monkeypatch.setattr(boxes, "caret", lambda h: asked.append(h) or (None if answers_at_first < len(asked) < 8 else real(h)))

    def does_it() -> None:
        while len(asked) < 10:
            time.sleep(0.005)
        time.sleep(0.05)
        box.marked = (0, 3)
    threading.Thread(target=does_it, daemon=True).start()
    combo(d, "ctrl+a")
    assert box.marked == (0, 3)


def test_a_new_program_without_such_a_text_box_is_not_waited_for(d):
    d.program(kind="Windows.UI.Input.InputSite.WindowClass")
    began = time.monotonic()
    combo(d, "ctrl+a")
    assert time.monotonic() - began < 1


def test_ctrl_is_held_until_a_new_program_has_seen_it(d):
    """The first text in a new Notepad, then ctrl+a: half a second later it asked whether Ctrl was down."""
    d.program(kind="RichEditD2DPT")
    d.w.program = fake.Program(False)
    box = d.w.program.box = fake.Box("abc")

    def took(text: str) -> float:
        began = time.monotonic()
        combo(d, text)
        return time.monotonic() - began
    for i in range(3):
        box.marked = (i, i)
        threading.Timer(0.25, lambda: setattr(box, "marked", (0, 3))).start()
        assert 0.2 < took("ctrl+a") < 0.25 + 0.15 * SLOW           # without the caret it would be 1.5 s
    assert took("ctrl+s") > 1.5 and took("ctrl+s") < 1.0        # it does nothing to the caret: nobody waits so long for that again, but 0.3 s, and a slow Mac needed 0.5


def test_every_name_has_a_key_or_is_known_to_have_none():
    without = {"XF86AudioMicMute", "XF86MonBrightnessUp", "XF86MonBrightnessDown"}
    assert {n for n in keys.NAMES if n not in strokes.NAMED} == without


def test_shortcuts_on_other_keyboards(d):
    d.w.layout, d.w.layouts = THAI, [THAI, US]
    assert combo(d, "ctrl+c") == ["+Control_L", "+c", "-c", "-Control_L"]
    assert combo(d, "ctrl+/") == ["+Control_L", "+/", "-/", "-Control_L"]                   # not the key of the 2, which has "/" in Thai
    d.w.layouts = [THAI]
    assert combo(d, "ctrl+/") == ["+Control_L", "+/", "-/", "-Control_L"]
    assert combo(d, "ctrl+ก") == ["+Control_L", "+d", "-d", "-Control_L"]
    d.w.layout, d.w.layouts = GERMAN, [GERMAN]
    assert combo(d, "ctrl+/") == ["+Shift_L", "+Control_L", "+7", "-7", "-Control_L", "-Shift_L"]
    assert combo(d, "ctrl+@") == ["+Shift_L", "+Control_L", "+2", "-2", "-Control_L", "-Shift_L"]         # AltGr is no part of a shortcut


def test_a_win_key_that_hangs_opens_no_menu(d):
    d.w.down.add(0x5B)
    assert combo(d, "a") == ["+0xe8", "-0xe8", "-Super_L", "+a", "-a"]


def test_a_question_of_windows_while_something_is_held(d):
    with pytest.raises(Refused) as e:
        with d.keyboard.hold(keys.parse("ctrl+shift+a")[0], d.g):
            d.w.input_desktop = False
    assert e.value.code == "locked"
    d.keyboard.release()                                        # as the service does at the end of every action: must not fail
    assert d.w.down == {0xA2, 0xA0, 0x41}                       # nobody took it
    d.w.input_desktop = True
    d.keyboard.type("b", "fast", d.g, d.program(), nowhere)
    assert not d.w.down and d.typed() == "b"


# ------------------------------------------------------------------ what comes back was done


def test_what_does_not_come_back_was_not_done(d, monkeypatch):
    monkeypatch.setattr(send, "BACK", 0.1)
    d.program()
    d.w.levels[3000], admin = HIGH, d.w.window(800, 0, 800, 600, 3000)
    d.ledger.number = d.ledger.back = send.NUMBERS - 5          # it must not stumble when the numbers begin again
    for _ in range(12):
        d.keyboard.press(keys.parse("ctrl+a")[0], d.g)
    d.hand.wheel("down", 9)
    d.keyboard.type("ก", "fast", d.g, d.w.front, nowhere)
    d.w.person_mouse(0, 0, 0x10, device=None, extra=0x4B424D31)     # our ui: it is no person, and proves nothing
    assert d.after() == [] and d.person.armed
    d.w.cursor, d.w.front = (300, 300), admin                   # Windows says "taken" to all of this, and throws it away
    for act in (lambda: d.keyboard.press(keys.parse("ctrl+a")[0], d.g), lambda: d.keyboard.type("ก", "fast", d.g, admin, nowhere),
                lambda: d.hand.button("left", True), lambda: d.hand.to(400, 300), lambda: d.hand.wheel("down", 3)):
        with pytest.raises(Refused) as r:
            act()
        assert r.value.code == "blind"
    d.keyboard.release()
    assert d.after() == []


def test_nobody_acts_unwatched(d, monkeypatch):
    monkeypatch.setattr(send, "BACK", 0.1)
    d.program()
    d.watch.rest(True)
    time.sleep(0.05)
    assert not d.watch.sees() and not d.w.raw
    with pytest.raises(Refused) as r:
        d.keyboard.press(keys.parse("a")[0], d.g)
    assert r.value.code == "blind" and not d.w.down


def test_our_own_shortcut_is_not_pressed(d):
    assert d.watch.set_hotkey(keys.parse("super+shift+j")[0]) == ""
    for same in ("super+shift+j", "shift+win+j"):
        with pytest.raises(Refused) as r:
            d.keyboard.press(keys.parse(same)[0], d.g)
        assert r.value.code == "own_window"
    d.keyboard.press(keys.parse("super+j")[0], d.g)
    assert d.after() == []


# ------------------------------------------------------------------ rights, locks, the foreground, the clipboard, power


def test_windows_with_more_rights(d):
    ordinary = d.program()
    d.w.levels[3000], admin = HIGH, d.w.window(800, 0, 800, 600, 3000)
    assert reach.reachable(ordinary) and reach.reachable(0) and not reach.reachable(admin)
    d.w.front = admin
    assert not reach.reachable(ordinary)                        # the mouse is dead everywhere now
    d.w.front = ordinary
    d.w.levels[4000] = None                                     # Windows does not even let us ask
    assert not reach.reachable(d.w.window(0, 0, 10, 10, 4000))


def test_what_is_on_the_screen(d, monkeypatch):
    monkeypatch.setattr(reach, "LOCK_ANSWER", 0)
    assert reach.locked() == ""
    d.w.input_desktop = False
    assert reach.locked() == "uac"
    d.w.locked = True
    assert reach.locked() == "lock"
    d.w.input_desktop = True                                    # the page with the clock, which is a program on the ordinary desktop
    assert reach.locked() == "lock"
    d.w.locked, d.w.active = False, False                       # a remote desktop that was closed
    assert reach.locked() == "lock"
    d.w.active, d.w.input_desktop, d.w.saver = True, False, True        # a screen saver, on a desktop of its own: seen on Server 2025 and Windows 11
    assert reach.locked() == "lock"


def test_bringing_a_window_forward(d):
    other, mine = d.w.window(0, 0, 800, 600), d.program()
    assert forward.activate(other) and d.w.front == other
    assert [e["mouse"] for b in d.w.sent for e in b] == [0]     # nothing moved, nothing pressed
    question = d.w.window(10, 10, 100, 100)
    d.w.windows[mine].update(small=True, question=question)
    assert forward.activate(mine) and d.w.front == question and not d.w.windows[mine]["small"]
    assert not forward.activate(12345)
    d.w.menu, d.w.after_send = True, lambda: setattr(d.w, "menu", False)
    assert forward.activate(other) and d.keys() == ["+Escape", "-Escape"]
    d.w.sent.clear()
    d.w.front = d.w.window(0, 0, 600, 600, kind="Windows.UI.Core.CoreWindow", title="Start")
    assert forward.activate(mine) and d.keys() == ["+Escape", "-Escape"]


def test_the_clipboard_is_given_back(d, monkeypatch):
    before = [(13, "ของเดิม\0".encode("utf-16-le")), (8, b"DIB" * 100), (0xC123, b"<html>")]
    d.w.clip = [*before, (1, b"old"), (2, b""), (17, b"x")]
    with clipboard.lent("ข้อความ\n2", bool, 0.01):
        seen = dict(d.w.clip)[13].decode("utf-16-le")
        assert d.w.formats[clipboard.SECRET] in dict(d.w.clip)
    assert seen == "ข้อความ\r\n2\0" and [c for c in d.w.clip if c[0] in (13, 8, 0xC123)] == before
    with clipboard.lent("a", bool, 0.01):
        d.w.clip, d.w.sequence = [(13, b"b\0\0\0")], d.w.sequence + 1         # the person copies something meanwhile
    assert d.w.clip == [(13, b"b\0\0\0")]
    d.w.clip = [(14, b"")]                                      # a drawing of the system
    with pytest.raises(clipboard.Unwilling):
        with clipboard.lent("a", bool, 0.01):
            raise AssertionError
    assert d.w.clip == [(14, b"")]


def test_power_and_process(d):
    awake, exact = forward.Awake(), process.Exact()
    for on in (True, True):
        awake.set(on)
        exact.set(on)
    assert list(d.w.wishes.values()) == [{0, 1}] and d.w.exact == 1
    awake.set(False)
    exact.set(False)
    assert not d.w.wishes and d.w.exact == 0
    process.begin()
    assert d.w.dpi == -4 and d.w.throttle == [(1, 1, 0), (1, 4, 0)]
    process.begin()                                             # as if the manifest had said it already
    d.w.dpi = -2                                                # it has said something less: made-up pixels on the second screen
    with pytest.raises(NotHere):
        process.begin()
