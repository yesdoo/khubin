"""Attacks on the bar: what a person at mouse and keyboard, a chatty AI and GNOME itself can do to it. The line above a test
says what went wrong before it was repaired. Written by somebody who did not build the bar. Same desk and same tools as
test_ui_bar.py."""
import asyncio
import os
import random
import re
import resource
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

if sys.platform != "linux":
    pytest.skip("the windows of GNOME", allow_module_level=True)

from bench.ui_gallery import OPTIONS, VALUES
from khubin.core.settings import DEFAULTS
from khubin.wire import Child, WireError

from .fakes import World
from .test_ui_bar import EDITOR, caught, desk, shown, ui  # noqa: F401  (two of them are fixtures)
from .test_ui_pages import bar, engine, settings  # noqa: F401  (fixtures: the page of the bar alone, that of the settings alone)

PROJECT = Path(__file__).resolve().parents[1]
CONFIRM = {"id": "c", "title": "Delete it?", "detail": "“Delete forever” in Mail", "note": "", "kind": "delete", "seconds": None, "offer_all": False}
REMARK = "The mail from accounting says that the quotation has to be corrected before noon. "


# Enter, twice within a millisecond, as a remote desktop types it.
TWICE = """
import ctypes as C
x, t = C.CDLL("libX11.so.6"), C.CDLL("libXtst.so.6")
x.XOpenDisplay.restype, x.XKeysymToKeycode.argtypes, t.XTestFakeKeyEvent.argtypes = C.c_void_p, [C.c_void_p, C.c_ulong], [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
d = C.c_void_p(x.XOpenDisplay(None))
for on in (1, 0, 1, 0):
    t.XTestFakeKeyEvent(d, x.XKeysymToKeycode(d, 0xFF0D), on, 0)
x.XSync(d, 0)
"""


# A click at a place, in a given moment of the clock.
CLICK = TWICE.split("for on in")[0] + """
import sys, time
t.XTestFakeMotionEvent.argtypes, t.XTestFakeButtonEvent.argtypes = [C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_ulong], [C.c_void_p, C.c_uint, C.c_int, C.c_ulong]
a, b, when = map(float, sys.argv[1:])
t.XTestFakeMotionEvent(d, -1, round(a), round(b), 0); x.XSync(d, 0)
time.sleep(max(0, when - time.monotonic()))
for on in (1, 0):
    t.XTestFakeButtonEvent(d, 1, on, 0); x.XSync(d, 0); time.sleep(0.03)
"""


async def waiting_step(ui, focus: bool, **more) -> None:
    """A risky step waits for a yes. focus: the person has called the bar with the shortcut to answer it."""
    ui.cast("state", state="confirm", text="x")
    ui.cast("confirm", **{**CONFIRM, **more})
    ui.cast("show", focus=focus)
    await asyncio.sleep(0.8)


def typed(desk, since: int) -> str:
    return "".join(line.split()[1] for line in caught(desk)[since:] if line.startswith("key") and len(line.split()[1]) == 1)


# ================================================================ a no that is taken for a yes


# Once: letters are thrown away while a card has the keyboard, and the Enter behind them counts as yes
async def test_no_and_enter_is_not_yes(ui):
    await waiting_step(ui, focus=True)
    ui.person(["type", "no"], ["key", "Return"])
    await asyncio.sleep(0.4)
    assert not ui.got("answer") and ui.got("submit") == [{"text": "no"}]


# Once: Enter always means yes, also with the ring around Don't or Stop
@pytest.mark.parametrize("tabs,event,p", [(1, "stop", {}), (2, "answer", {"id": "c", "yes": False, "all": False})])
async def test_enter_presses_the_button_with_the_ring(ui, tabs, event, p):
    await waiting_step(ui, focus=True)
    ui.person(*[["key", "Tab"]] * tabs, ["wait", 0.1], ["key", "Return"])
    await asyncio.sleep(0.4)
    assert ui.got(event) == [p] and not [a for a in ui.got("answer") if a["yes"]]


# Once: the second Enter reaches the bar before the keyboard has left it, and answers the card
async def test_enter_twice_after_a_sentence_is_not_yes(ui):
    await waiting_step(ui, focus=False)
    await ui.click(ui.shape()[0][0] + 60, 64)
    ui.person(["type", "wait"])
    subprocess.run([sys.executable, "-c", TWICE], env=ui.desk.env, check=True, timeout=20)
    await asyncio.sleep(0.4)
    assert ui.got("submit") == [{"text": "wait"}] and not ui.got("answer")


# Once: the buttons are protected when a card opens, but not when it jumps
async def test_a_click_on_its_way_to_the_text_does_not_run_the_command(ui):
    """A remark of one line folds away after six seconds. The card below it then moves up by exactly so much that “Go ahead”
    comes to lie where “more lines” was."""
    await shown(ui)
    ui.cast("state", state="acting", text="Click", sub="2")
    said = time.monotonic()
    ui.cast("say", text="I will clean up the folder now")
    await waiting_step(ui, focus=False, kind="command", detail="\n".join(f"rm -rf ./part-{n}" for n in range(40)))
    x, y = ui.shape()[-1][2] - 66, ui.shape()[-1][3] - 88
    hand = await asyncio.create_subprocess_exec(sys.executable, "-c", CLICK, *map(str, (x * ui.k, y * ui.k, said + 6.23)), env=ui.desk.env)
    await hand.wait()                                                               # about 0.2 s after the jump: no hand stops so soon
    await asyncio.sleep(0.3)
    assert not ui.got("answer")


# ================================================================ letters that get lost, a keyboard that does not come back


# Once: the core hears of the writing only with the first letter, and until then the AI's next step takes the keyboard away
async def test_the_ai_keeps_still_from_the_moment_the_person_begins_to_write(ui):
    await shown(ui)
    ui.cast("state", state="acting", text="Type", sub="3")
    ui.cast("show", focus=True)
    await asyncio.sleep(0.4)
    assert ui.got("drafting") == [{"on": True}]                                     # they look for the first word
    ui.person(["type", "make it"])
    await asyncio.sleep(3.2)                                                        # and for the next one
    assert ui.got("drafting").count({"on": True}) >= 2
    ui.person(["key", "Escape"])
    await asyncio.sleep(0.3)
    assert ui.got("drafting")[-1] == {"on": False}


# Once: the core asks whether they write before it judges a step, and not again when it is carried out
async def test_a_step_that_is_being_judged_waits_for_the_writer_too(tmp_path):
    w = World(tmp_path, ['type "hello"\ndone\n'])
    plain = w.driver.call

    async def call(method, *a, **p):
        if method == "focused" and not w.s._draft_at:                               # in this very moment they call the bar
            w.s._submitted_at = 0
            w.s.drafting(True)
        return await plain(method, *a, **p)
    w.driver.call = call
    w.s.submit("write something")
    await w.until(lambda: w.s._draft_at)
    await asyncio.sleep(0.3)
    assert w.driver.did == []
    w.s.drafting(False)
    await w.finished()
    assert w.driver.did == ["type hello"]


# Super+J, with Super held as long as a hand holds it.
CALL = TWICE.split("for on in")[0] + """
import time
for key, on, rest in ((0xFFEB, 1, 0.01), (0x6A, 1, 0.01), (0x6A, 0, 0.12), (0xFFEB, 0, 0)):
    t.XTestFakeKeyEvent(d, x.XKeysymToKeycode(d, key), on, 0); x.XSync(d, 0); time.sleep(rest)
    if rest == 0.01: print(key, flush=True)
"""


# Once: the driver looks where the keyboard is before it waits for the person's Super key to come up, and not after that
async def test_the_bar_does_not_get_the_letters_of_the_ai(ui):
    driver = Child("driver", ui.desk.command([sys.executable, "-m", "khubin.driver"], env={"PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1"}))
    await driver.start()
    try:
        await driver.call("hello", timeout=30)
        driver.cast("own", windows=[ui.ids[n] for n in ("bar", "overlay", "settings")], bar=[ui.ids["bar"]], overlay=ui.ids["overlay"])
        driver.cast("gen", n=1)
        a = {"verb": "type", "text": "working on it " * 6, "x": None, "y": None, "x2": None, "y2": None, "n": 1, "direction": "", "mods": []}
        typing = asyncio.create_task(driver.call("act", gen=1, frame=None, a=a, speed="slow", check=False, timeout=20))
        await asyncio.sleep(0.4)
        hand = await asyncio.create_subprocess_exec(sys.executable, "-c", CALL, env=ui.desk.env, stdout=asyncio.subprocess.PIPE)
        for _ in range(2):
            await hand.stdout.readline()
        ui.cast("show", focus=True)
        await hand.wait()
        with pytest.raises(WireError):
            await typing                                                            # it notices, and the AI looks again
        ui.person(["type", "x"], ["key", "Return"])
        await asyncio.sleep(0.3)
        assert ui.got("submit") == [{"text": "x"}]
    finally:
        await driver.stop(4)


# Once: the menu of the right mouse button counts as the end of the writing
async def test_paste_with_the_right_mouse_button(ui):
    ui.desk.probe("setclip", input="ab")
    await shown(ui, focus=True)
    x = (ui.shape()[0][0] + 80) * ui.k
    ui.person(["move", x, 128], ["click", x, 128, 3], ["wait", 0.6], *[["key", "Down"], ["wait", 0.1]] * 3, ["key", "Return"], ["wait", 0.4], ["type", "cd"], ["key", "Return"])
    await asyncio.sleep(0.4)
    assert ui.got("submit") == [{"text": "abcd"}]


# Once: GNOME borrows the keyboard, and the bar takes that for the end of the writing
@pytest.mark.parametrize("keys", [[["key", "super+space"]] * 2, [["key", "Super_L"], ["wait", 0.8], ["key", "Super_L"]], [["key", "super+v"], ["wait", 0.6], ["key", "Escape"]]],
                         ids=["layout and back", "overview and back", "notices and back"])
async def test_writing_goes_on_after_gnome_had_the_keyboard(ui, keys):
    await shown(ui, focus=True)
    ui.person(["type", "one "], *[step for key in keys for step in (key, ["wait", 0.7])])
    await asyncio.sleep(0.5)
    before = len(caught(ui.desk))
    ui.person(["type", "two"], ["key", "Return"])
    await asyncio.sleep(0.4)
    assert ui.got("submit") == [{"text": "one two"}] and ui.active() == EDITOR and not typed(ui.desk, before)


# Once: the bar keeps the keyboard when its card is closed by the core
@pytest.mark.parametrize("kind", ["confirm", "ask"])
async def test_a_question_answered_by_voice_gives_the_keyboard_back(ui, kind):
    if kind == "confirm":
        await waiting_step(ui, focus=True)
    else:
        ui.cast("state", state="ask", text="Who?")
        ui.cast("ask", id="c", text="Who?")
        await shown(ui, focus=True)
        ui.person(["type", "sal"])
    ui.cast("close_card", id="c")
    ui.cast("state", state="acting", text="Click Send", sub="3")
    await asyncio.sleep(0.4)
    before = len(caught(ui.desk))
    ui.person(["type", "abc"])
    await asyncio.sleep(0.2)
    assert ui.active() == EDITOR and typed(ui.desk, before) == "abc"


# Once: Esc only works in a text field and with no button chosen
async def test_escape_leaves_the_bar_from_every_button(ui):
    for tabs in range(4):
        await shown(ui, focus=True)
        ui.person(*[["key", "Tab"]] * tabs, ["wait", 0.1], ["key", "Escape"])
        await asyncio.sleep(0.3)
        assert ui.active() == EDITOR, f"after {tabs} times Tab"


# Once: while a shortcut is recorded nobody notices that another window is in front now
async def test_a_shortcut_that_is_not_finished_does_not_keep_the_keyboard(ui):
    ui.cast("settings", values={**VALUES, "language": "en"}, options=OPTIONS, open=True)
    await asyncio.sleep(1.2)
    w = ui.panel()
    await ui.click(w["x"] + w["w"] - 90, w["y"] + 218)                              # “press the new keys”
    await ui.click(150, 800, 0.5)                                                   # and then into the program instead
    before = len(caught(ui.desk))
    ui.person(["type", "abc"], ["key", "ctrl+alt+x"])
    await asyncio.sleep(0.3)
    try:
        assert ui.active() == EDITOR and typed(ui.desk, before)[:3] == "abc" and not ui.got("set")
    finally:
        ui.desk.probe("window", "close", ui.ids["settings"])
        await asyncio.sleep(0.4)


async def test_typing_goes_on_undisturbed_while_everything_happens_in_the_bar(ui):
    await shown(ui)
    r, before, text = random.Random(5), len(caught(ui.desk)), "packmyboxwithfivedozenliquorjugs" * 6

    async def happen():
        for n in range(120):
            what = r.choice(["confirm", "ask", "state", "say", "mark", "hide", "show", "close", "error", "pointer", "transcript"])
            if what == "confirm":
                ui.cast("confirm", **{**CONFIRM, "id": f"c{n}"})
            elif what == "ask":
                ui.cast("ask", id=f"c{n}", text="Which one?")
            elif what == "close":
                ui.cast("close_card", id=f"c{n - 1}")
            elif what in ("state", "error"):
                ui.cast("state", state="error" if what == "error" else r.choice(["idle", "listening", "thinking", "acting", "paused", "done"]), text=f"n {n}", sub="3")
            elif what in ("say", "transcript"):
                ui.cast(what, text="some words " * r.randint(1, 9), **({"final": False} if what == "transcript" else {}))
            elif what == "mark":
                ui.cast("mark", ops=[{"op": "circle", "x": 700, "y": 500, "r": 40, "ry": 40, "label": "here"}])
            elif what == "pointer":
                ui.cast("pointer", x=r.randint(1, 1900), y=500, kind="click", label="")
            else:
                ui.cast(what, focus=False)
            await asyncio.sleep(r.choice([0, 0.01, 0.05, 0.1]))

    await asyncio.gather(happen(), asyncio.to_thread(ui.person, ["type", text]))
    await asyncio.sleep(0.3)
    assert typed(ui.desk, before) == text


# ================================================================ a card that cannot be read or answered


# Once: the part that takes the mouse is told before the field has grown
async def test_the_send_button_of_an_answer_with_three_lines_works(ui):
    ui.desk.probe("setclip", input="one\ntwo\nthree")
    for n in range(3):                                                              # now and then something else sets it right in time
        ui.cast("state", state="ask", text="What?")
        ui.cast("ask", id=f"c{n}", text="What shall I write?")
        await shown(ui, focus=True)
        ui.person(["key", "ctrl+v"])
        await asyncio.sleep(0.6)
        before, bottom = len(caught(ui.desk)), 94 + 108 + 2 * 24                     # css px: the card with one line, and two more
        await ui.click(960 + 210 - 36, bottom - 36)
        assert caught(ui.desk)[before:] == [], "the click went to the program below"
        assert ui.got("reply")[n:] == [{"id": f"c{n}", "text": "one\ntwo\nthree"}]
        ui.cast("state", state="idle")
        await ui.away(0.3)


# Once: a remark takes the room that the question below it needs
async def test_a_question_is_there_in_full_below_a_long_remark(ui):
    await shown(ui)
    ui.cast("state", state="acting", text="Click", sub="2")
    ui.cast("say", text=REMARK * 16)
    await waiting_step(ui, focus=False)
    card = ui.shape()[-1]
    assert card[3] <= 692 and card[3] - card[1] > 150, card                         # inside our window, and with its buttons
    await ui.click((card[0] + card[2]) / 2 - 100, card[3] - 36)
    assert ui.got("answer") == [{"id": "c", "yes": False, "all": False}]


# Once: a long question pushes its own field out of the card, a long problem its buttons
@pytest.mark.parametrize("state", ["ask", "error"])
async def test_a_long_text_leaves_the_controls_in_sight(ui, state):
    await shown(ui)
    ui.cast("state", state=state, text=REMARK * 20)
    if state == "ask":
        ui.cast("ask", id="c", text=REMARK * 20)
    await asyncio.sleep(0.8)
    left, _, right, bottom = ui.shape()[-1]
    orange = [ui.picture((right - 200, bottom - 56, right - 16, bottom - 16)).resize((92, 20)).getpixel((x, 10)) for x in range(92)]
    assert (sum(r > 200 and b < 90 for r, _, b in orange) > 40) if state == "error" else max(max(p) for p in orange) > 90
    await ui.click(left + 100, bottom - 36)
    if state == "ask":
        ui.person(["type", "a"], ["wait", 0.1])
        field = ui.picture((left + 20, bottom - 52, left + 120, bottom - 20))
        assert max(field.convert("L").getextrema()) > 200, "what is typed cannot be seen"
    else:
        assert not ui.got("resume") and len(ui.shape()) == 1                        # “Close” closes


# Once: only some of the invisible characters are shown, and those that belong to an emoji too
async def test_nothing_invisible_hides_in_a_command(bar):                        # noqa: F811
    signs = [chr(c) for c in (0x00A0, 0x3000, 0x3164, 0x061C, 0xE0041, 0x115F, 0x180E, 0x200B, 0x202E, 0x000D)]
    family, heart = chr(0x200D).join(chr(c) for c in (0x1F468, 0x1F469, 0x1F467)), chr(0x2764) + chr(0xFE0F)
    bar.send("confirm", **{**CONFIRM, "kind": "command", "detail": f"rm -rf\t/tmp/x{'x'.join(signs)} {signs[0]} a\necho {heart} {family} น้ำ"})
    await bar.until("$('.thing.code')")
    assert await bar.js("[...document.querySelectorAll('.thing mark')].map((m) => m.textContent)") == [f"U+{ord(s):04X}" for s in [*signs, signs[0]]]
    bar.send("confirm", **{**CONFIRM, "id": "price", "kind": "pay", "detail": f"“฿{chr(0x00A0)}1,290” in Shop"})        # ordinary on a page
    await bar.until("S.card?.id === 'price'")
    assert not await bar.js("document.querySelectorAll('.thing mark').length")


# Once: the first figure of a number that is too large is taken over
async def test_a_number_that_is_too_large_changes_nothing(settings):             # noqa: F811
    settings.send("settings", values={**DEFAULTS, "confirm": "countdown"}, options={})
    await settings.js("document.querySelector('[data-section=safety]').click()")
    for text in ("9", "99"):                                                        # key by key
        await settings.js(f"it.write(document.querySelector('.stepper input'), '{text}')")
    await settings.js("document.activeElement.blur()")
    await asyncio.sleep(0.1)
    assert await settings.js("document.querySelector('.stepper input').value") == str(DEFAULTS["countdown_s"])
    assert not settings.got("set") or settings.got("set")[-1] == {"key": "countdown_s", "value": DEFAULTS["countdown_s"]}


# ================================================================ the screen changes, GNOME covers the bar


async def set_scale(desk, scale: int) -> None:
    ask = lambda *a: desk.run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.DisplayConfig", "--object-path", "/org/gnome/Mutter/DisplayConfig",  # noqa: E731
                               "--method", "org.gnome.Mutter.DisplayConfig." + a[0], *a[1:]]).stdout
    now = ask("GetCurrentState")
    ask("ApplyMonitorsConfig", re.search(r"uint32 (\d+)", now)[1], "1", f"[(0, 0, {scale}.0, 0, true, [('screen', '{re.search(r'3840x2160@[0-9.]+', now)[0]}', @a{{sv}} {{}})])]", "{}")
    await asyncio.sleep(1.5)


# Once: only the place is worked out again, too early, and the part that takes the mouse not at all
async def test_after_a_change_of_the_scale_the_bar_is_where_it_can_be_clicked(ui):
    await shown(ui)
    try:
        await set_scale(ui.desk, 1)
        one = [tuple(v * ui.k for v in box) for box in ui.shape()]                    # real pixels, which are css px now
        assert one == [(1770, 42, 2070, 86)]
    finally:
        await set_scale(ui.desk, ui.k)
    assert ui.shape() == [(810, 42, 1110, 86)]


# Once: larger text in GNOME enlarges the page but not its window
async def test_with_larger_text_in_gnome_the_card_can_still_be_used(ui):
    try:
        ui.desk.dconf("write", "/org/gnome/desktop/interface/text-scaling-factor", "1.25")
        await asyncio.sleep(1.2)
        await waiting_step(ui, focus=False)
        left, top, right, bottom = ui.shape()[-1]
        assert right - left == 420
        edges = ui.picture((left - 6, top + 60, right + 6, top + 61)).convert("L")
        assert edges.getpixel((2, 0)) > 200 and edges.getpixel((edges.width - 3, 0)) > 200, "the card is wider than the part that takes the mouse"
        await ui.click((left + right) / 2 - 100, bottom - 36)
        assert ui.got("answer") == [{"id": "c", "yes": False, "all": False}]
    finally:
        ui.desk.dconf("write", "/org/gnome/desktop/interface/text-scaling-factor", "1.0")
        await asyncio.sleep(0.8)


# Once: the overview covers the bar and keeps the keyboard
async def test_the_shortcut_works_in_the_overview(ui):
    ui.person(["key", "Super_L"], ["wait", 1.0])
    await shown(ui, focus=True)
    await asyncio.sleep(0.6)
    ui.person(["type", "hello"], ["key", "Return"])
    await asyncio.sleep(0.5)
    try:
        assert ui.got("submit") == [{"text": "hello"}] and ui.active() == EDITOR
    finally:
        ui.desk.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/org/gnome/Shell", "--method",
                     "org.freedesktop.DBus.Properties.Set", "org.gnome.Shell", "OverviewActive", "<false>"])
        await asyncio.sleep(0.5)


# ================================================================ the end, and 300 events of every kind, broken ones too


# Once: Python ends itself with a crash report, because a thread still waits for the core
async def test_a_logout_leaves_no_crash_report(ui):
    pid = next(pid for pid, _ in ui.desk.processes() if b"khubin.ui" in (line := Path(f"/proc/{pid}/cmdline").read_bytes()) and b"cage.py" not in line)
    resource.prlimit(pid, resource.RLIMIT_CORE, (1, resource.prlimit(pid, resource.RLIMIT_CORE)[1]))      # 1: no report, please, should it be broken again
    os.kill(pid, signal.SIGTERM)
    assert await asyncio.wait_for(ui.ui.proc.wait(), 5) == 0


async def test_three_hundred_events_in_any_order_leave_a_bar_that_works(ui):
    r, texts = random.Random(11), ["", "Send it?", "x" * 300, "<b>x</b><script>alert(1)</script>", "a\nb", "\u202egnp.exe", "😀", None, 5, ["a"]]
    for n in range(300):
        text, id_ = r.choice(texts), r.choice([f"c{n}", f"c{n - 1}", "", None])
        event, p = r.choice([
            ("state", {"state": r.choice(["idle", "listening", "thinking", "acting", "paused", "confirm", "ask", "done", "error", "flying"]), "text": text, "sub": "2"}),
            ("confirm", {**CONFIRM, "id": id_, "title": text, "seconds": r.choice([None, 5, -1])}), ("ask", {"id": id_, "text": text}), ("close_card", {"id": id_}), ("say", {"text": text}),
            ("transcript", {"text": text, "final": r.random() < 0.5}), ("level", {"v": r.choice([0.5, None, 9])}), ("mic", {"on": r.random() < 0.5}), ("show", {"focus": False}), ("hide", {}),
            ("mark", {"ops": [{"op": r.choice(["circle", "arrow", "text", "draw", "?"]), "x": r.choice([5, None, 1e9]), "y": 5, "r": 5, "x2": 1, "y2": 1, "path": "M1 1L5 5", "label": text}]}),
            ("unmark", {}), ("pointer", {"x": 100, "y": r.choice([5, "a"]), "kind": "click"}), ("usage", {"used": r.choice([None, 0.5, "x"])}), ("nonsense", {})])
        ui.cast(event, **p)
        await asyncio.sleep(r.choice([0, 0, 0.01, 0.04]))
    await asyncio.sleep(1)                              # what was said just before a question stays until it has been read, also when the bar is put away
    ui.cast("settings", values={**VALUES, "language": "en"}, options=OPTIONS, open=False)
    ui.cast("mic", on=False, available=True)
    ui.cast("state", state="idle")
    ui.cast("unmark")
    await waiting_step(ui, focus=False)
    card = ui.shape()[-1]
    await ui.click((card[0] + card[2]) / 2 + 100, card[3] - 36)
    ui.log.clear()
    assert ui.got("answer")[-1] == {"id": "c", "yes": True, "all": False} and ui.active() == EDITOR
    ui.cast("state", state="idle")
    ui.cast("hide")
    await asyncio.sleep(0.6)
    assert ui.shape() == [] and ui.shape("overlay") == []
