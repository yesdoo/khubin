"""Takes the ui folder of this computer through the contract of khubin/ui/system.py, on its real screen, and says what holds.

    python -m tests.ui.real [NAME...]

It opens windows above everything and takes the keyboard for a moment: only for a virtual desktop, or for a computer that nobody
uses (tests/ui/test_real.py asks for KHUBIN_REAL_DESKTOP=yes). A page of its own (probe/) stands in for ours. What it cannot
see is whether the mouse goes through: that needs hands, and belongs into the tests of each system.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from PIL import ImageGrab

from khubin.ui import page as pages
from khubin.ui.panel import ORDER
from khubin.ui.system import load

PATIENCE = 8.0                              # seconds until something that has to happen has not happened
Steps = Iterator[Any]                       # a look gives a number (wait so many ms) or a function (wait until it says yes)
LOOKS: dict[str, Callable[..., Steps]] = {}
NASTY = "ไทย “quotes” ' \" \\ </script><!--   ‮ 😀 ${1+1} `x`\n\t\x01" + "long " * 20_000
SMALL = (584, 660)


def look(f: Callable[..., Steps]) -> Callable[..., Steps]:
    LOOKS[f.__name__] = f
    return f


class Probe:
    """The page of the probe in one of the system's views."""

    def __init__(self, kit: Any, system: Any, **how: bool):
        self.heard: list[tuple[str, dict]] = []
        self.page = pages.Page(kit, system.View, "probe", self._hear, lambda: self.heard.append(("lost", {})), **how)
        self.view = self.page.view

    def _hear(self, name: str, p: dict) -> None:
        self.heard.append((name, p))
        if p.get("stumble"):
            raise ValueError("on purpose: it goes to the log, and nothing else stops")

    def got(self, name: str) -> list[dict]:
        return [p for n, p in self.heard if n == name]

    def ask(self, name: str, answer: str, **p: Any) -> Steps:
        before = len(self.got(answer))
        self.page.send(name, **p)
        yield lambda: len(self.got(answer)) > before
        return self.got(answer)[-1]


def seen(kit: Any, *places: tuple[float, float]) -> list[tuple[int, int, int]]:
    """The colours at these places of the screen in use, as a person sees it."""
    im = ImageGrab.grab(include_layered_windows=True).convert("RGB")       # that is for Windows, where ours are such windows
    k = im.width / kit.area().whole.w
    return [im.getpixel((round(x * k), round(y * k))) for x, y in places]


def green(colour: tuple[int, int, int]) -> bool:
    """Is that a patch of the probe?"""
    r, g, b = colour
    return g > 150 and r < 90 and b < 140


def alike(a: tuple[int, int, int], b: tuple[int, int, int]) -> bool:
    return max(abs(x - y) for x, y in zip(a, b)) < 12


def painted(kit: Any, place: tuple[float, float], on: bool = True) -> Steps:
    """Wait until a patch of the probe is there, or has gone: a busy computer takes its time."""
    yield lambda: green(seen(kit, place)[0]) is on
    yield 150


# ---------------------------------------------------------------- the kit


@look
def the_loop(kit: Any, system: Any) -> Steps:
    main, order, where = threading.get_ident(), [], set()

    def from_outside() -> None:
        for n in range(200):
            kit.soon(lambda n=n: (order.append(n), where.add(threading.get_ident())))
    threading.Thread(target=from_outside).start()
    yield lambda: len(order) == 200
    assert order == list(range(200)), "`soon` keeps the order"
    assert where == {main}, "everything happens on the main thread"


@look
def the_timers(kit: Any, system: Any) -> Steps:
    begun, once, again, never = time.monotonic(), [], [], []
    timer = kit.after(100, lambda: once.append(time.monotonic() - begun))
    kit.every(20, lambda: again.append(time.monotonic() - begun) or len(again) < 5)
    ended = kit.after(50, lambda: never.append(1))
    ended.cancel()
    ended.cancel()
    kit.after(30, lambda: 1 / 0)                                    # it goes to the log, and nothing else stops
    yield 400
    assert len(once) == 1 and 0.095 <= once[0] < 0.3, f"`after` 100 ms: {once}"
    assert len(again) == 5 and again[0] >= 0.0149, f"`every` until it says no: {again}"
    assert not never, "a cancelled timer never rings"
    timer.cancel()


@look
def the_screen(kit: Any, system: Any) -> Steps:
    whole, free = kit.area()
    assert (whole.x, whole.y) == (0, 0) and whole.w >= 640 and whole.h >= 480, whole
    assert free.x >= 0 and free.y >= 0 and free.x + free.w <= whole.w and free.y + free.h <= whole.h and free.w > whole.w / 2, free
    assert all(isinstance(v, int) for v in (*whole, *free)), "whole numbers"
    assert 0.5 <= kit.scale() <= 8, kit.scale()
    p = kit.pointer()
    assert isinstance(p.pressed, bool) and not p.pressed and abs(p.x) < 100_000, p
    assert kit.animates() in (True, False) and all(isinstance(n, int) and n > 0 for n in kit.others)
    kit.on_change(lambda: None)
    yield 0


@look
def the_programs(kit: Any, system: Any) -> Steps:
    found: list[dict] = []
    kit.programs(found.extend)
    yield lambda: found
    assert all(p["name"] and p["id"] for p in found) and len({p["id"] for p in found}) == len(found), found[:3]
    kit.leave_overview()
    kit.icon({"open": "Open the bar", "open_settings": "Settings", "quit": "Quit"}, lambda name: None)
    kit.icon({"open": "เปิดแถบ", "open_settings": "การตั้งค่า", "quit": "ปิด"}, lambda name: None)
    kit.copy("copied")
    yield 50


# ---------------------------------------------------------------- the view


@look
def a_page_speaks_with_python(kit: Any, system: Any) -> Steps:
    probe = Probe(kit, system, exact=True)
    host = system.BarHost(kit, probe.view, SMALL, lambda on, back: None)
    probe.page.send("echo", n=1)                                    # while it still loads
    yield lambda: probe.got("ready") and probe.got("echo")
    assert probe.got("ready") == [{"fonts": 4}], f"our font is there before the page measures its texts: {probe.got('ready')}"
    text = (yield from probe.ask("echo", "echo", text=NASTY))["text"]
    assert text == NASTY, "a text arrives as it was, also a long one"
    yield from probe.ask("later", "later", ms=100)                  # nobody sees the page, but its timers go on
    probe.page.send("fail")
    probe.page.send("echo", stumble=True)
    yield from probe.ask("echo", "echo", n=2)                       # neither does one bad message stop the page, nor a mistake of ours the system
    host.show()
    yield 300
    facts = yield from probe.ask("facts", "facts")
    assert (facts["w"], facts["h"]) == SMALL, f"the page is as large as its window: {facts}"
    assert abs(facts["k"] - kit.scale()) < 0.02, f"the page counts in css px: {facts['k']} instead of {kit.scale()}"
    assert facts["back"] in ("rgba(0, 0, 0, 0)", "transparent"), facts
    assert facts["calm"] is not kit.animates(), "the page and the kit agree about movement"
    assert facts["has"] and facts["property"] and facts["css"][0] and facts["css"][2], f"too old an engine: {facts}"


@look
def a_page_cannot_get_out(kit: Any, system: Any) -> Steps:
    probe = Probe(kit, system, exact=True)
    system.BarHost(kit, probe.view, SMALL, lambda on, back: None)
    yield lambda: probe.got("ready")
    told = yield from probe.ask("break_out", "broken_out")
    out = told["out"]
    assert out["script_from_text"] == "undefined" and out["eval"].startswith("refused") and out["fetch"].startswith("refused"), out
    assert out["own_program"].startswith("refused") and out["picture"].startswith("refused") and out["cookie"] in ("", "refused: SecurityError"), out
    assert out["window"] in ("null", "undefined") or out["window"].startswith("refused"), out
    assert {"connect-src", "img-src"} <= set(told["refused"]), f"it is the policy that forbids it, and not a missing network: {told['refused']}"
    yield 700                                                       # it also tried to go to another address
    assert (yield from probe.ask("echo", "echo", n=3)) == {"n": 3}, "it is still our page"
    assert len(probe.got("ready")) == 1 and not probe.got("lost")


@look
def a_page_can_be_thrown_away_and_loaded_again(kit: Any, system: Any) -> Steps:
    probe = Probe(kit, system, ink=True)
    host = system.PanelHost(kit, (900, 680), (520, 420), lambda: None)
    host.fill(probe.view)
    yield lambda: probe.got("ready")
    probe.view.load()                                               # as after a crash
    yield lambda: len(probe.got("ready")) == 2
    host.fill(None)
    probe.view.close()
    before = len(probe.heard)
    yield 300
    assert len(probe.heard) == before
    other = Probe(kit, system, ink=True)
    host.fill(other.view)
    yield lambda: other.got("ready")


# ---------------------------------------------------------------- the windows


@look
def the_bar(kit: Any, system: Any) -> Steps:
    probe, focus = Probe(kit, system, exact=True), []
    host = system.BarHost(kit, probe.view, SMALL, lambda on, back: focus.append((on, back)))
    number, free = host.id, kit.area().free
    assert isinstance(number, int) and number > 0 and not host.visible() and not host.focused
    yield lambda: probe.got("ready")
    x, y = free.x + 40, free.y + 20
    middle, beside = (x + 160, y + 240), (x + 400, y + 240)
    before = seen(kit, middle, beside)
    assert not any(map(green, before))
    host.take_input([{"x": 100, "y": 200, "w": 120, "h": 80, "r": 22}, {"x": 300, "y": 0, "w": 60, "h": 60}])
    host.move(x, y)
    host.show()
    yield from painted(kit, middle)                                 # it is where it was put, and above everything
    assert host.visible() and host.id == number
    now = seen(kit, beside)[0]
    assert alike(now, before[1]), f"it is see-through beside that: {now} instead of {before[1]}"
    assert not focus and not host.focused, "it does not take the keyboard by itself"
    host.move(x + 120, y + 30)
    yield from painted(kit, (middle[0] + 120, middle[1] + 30))
    assert not green(seen(kit, (x + 110, y + 210))[0]), "it is no longer where it was"
    host.let_through(True)
    host.take_input([{"x": 0, "y": 0, "w": 10, "h": 10, "r": 0}])
    host.let_through(False)
    host.hide()
    yield from painted(kit, (middle[0] + 120, middle[1] + 30), on=False)
    assert not host.visible() and host.id == number and alike(seen(kit, middle)[0], before[0]), "it goes without a trace"


@look
def the_keyboard_comes_to_the_bar_and_goes_back(kit: Any, system: Any) -> Steps:
    probe, focus = Probe(kit, system, exact=True), []
    host = system.BarHost(kit, probe.view, SMALL, lambda on, back: focus.append((on, back)))
    host.move(kit.area().free.x + 40, kit.area().free.y + 20)
    yield lambda: probe.got("ready")
    for _ in range(2):
        focus.clear()
        host.take_focus(0)                                          # they pressed the shortcut: the wish comes before the window
        host.show()
        probe.page.send("focus")
        yield lambda: host.focused and (True, False) in focus
        yield 200
        host.drop_focus()
        yield lambda: not host.focused and focus[-1] == (False, False)
        host.hide()
        yield 300


@look
def the_drawings(kit: Any, system: Any) -> Steps:
    probe, whole = Probe(kit, system, exact=True), kit.area().whole
    host = system.GlassHost(kit, probe.view)
    w, h = host.fit()
    assert whole.w - 2 <= w <= whole.w and whole.h - 2 <= h <= whole.h, f"{w}x{h} on a screen of {whole.w}x{whole.h}"
    host.take_input([])
    assert not host.visible() and host.id > 0
    yield lambda: probe.got("ready")
    top, middle, bottom, beside = places = (330, 6), (160, 240), (330, whole.h - 8), (600, 240)
    before = seen(kit, *places)
    assert not any(map(green, before))
    host.show()
    yield from painted(kit, middle)
    now = seen(kit, *places)
    assert all(map(green, now[:3])), f"it is above everything, also above the bars of the system at the top and at the bottom: {now[:3]}"
    assert alike(now[3], before[3]), f"it is see-through elsewhere: {now[3]} instead of {before[3]}"
    assert host.visible() and not host.below_a_menu()
    host.show()                                                     # again does no harm
    facts = yield from probe.ask("facts", "facts")
    assert (facts["w"], facts["h"]) == (w, h), facts
    host.hide()
    yield from painted(kit, middle, on=False)
    assert not host.visible() and alike(seen(kit, middle)[0], before[1]), "it goes without a trace"


@look
def the_settings(kit: Any, system: Any) -> Steps:
    host = system.PanelHost(kit, (900, 680), (520, 420), lambda: None)
    number = host.id
    assert isinstance(number, int) and number > 0 and not host.visible() and not host.active()
    host.title("การตั้งค่า")
    probe = Probe(kit, system, ink=True)
    host.fill(probe.view)
    host.show()
    yield lambda: probe.got("ready") and host.visible() and host.active()
    facts = yield from probe.ask("facts", "facts")
    assert facts["w"] >= 520 and facts["h"] >= 420, facts
    host.show()                                                     # once more: to the front
    host.hide()
    yield lambda: not host.visible() and not host.active()
    host.fill(None)
    probe.view.close()
    assert host.id == number


@look
def the_keyboard_while_a_shortcut_is_chosen(kit: Any, system: Any) -> Steps:
    host = system.PanelHost(kit, (900, 680), (520, 420), lambda: None)
    probe = Probe(kit, system, ink=True)
    host.fill(probe.view)
    host.show()
    yield lambda: probe.got("ready") and host.active()
    keys = system.Keys(kit, host, lambda name, down: None)
    assert system.Keys.COMMAND in ("ctrl", "super") and system.Keys.FREE in ("super", "ctrl", "alt")
    assert system.Keys.HOLD and set(system.Keys.HOLD) <= set(ORDER) and set(system.Keys.HOLD) != {"shift"}
    assert set(system.Keys.NAMES) <= {*ORDER, "enter", "escape", "space", "tab", "insert", "pause", "home", "end", "up"}, "names that common.js knows"
    taken = keys.taken()
    assert all(re.fullmatch(r"((super|ctrl|alt|shift)\+)*(\w+|.)", t) for t in taken), f"as the settings write them: {sorted(taken)[:5]}"
    assert all([p for p in ORDER if p in t.split("+")[:-1]] == t.split("+")[:-1] for t in taken), "in the order super, ctrl, alt, shift"
    keys.stop()                                                     # when it is not listening
    assert keys.start(), "nobody else holds the keyboard"
    yield 200
    keys.stop()
    host.hide()
    yield 200


# ---------------------------------------------------------------- one after the other, on the main loop of the system itself


class Tidy:
    """The system, which remembers the windows of one look: whatever happens in it, the next one finds an empty screen."""

    def __init__(self, system: Any):
        self.Kit, self.View, self.Keys, self._system, self._windows = system.Kit, system.View, system.Keys, system, []

    def __getattr__(self, name: str) -> Callable[..., Any]:
        def make(*a: Any) -> Any:
            self._windows.append(getattr(self._system, name)(*a))
            return self._windows[-1]
        return make

    def up(self) -> None:
        for window in self._windows:
            window.hide()


def run(names: list[str], say: Callable[[str, str], None]) -> int:
    """say(name, why): "" when it holds."""
    folder = Path(tempfile.mkdtemp(prefix="khubin-probe-"))
    for source in (pages.WEB, Path(__file__).with_name("probe")):   # its own page needs common.js and the fonts
        shutil.copytree(source, folder, dirs_exist_ok=True)
    pages.WEB = folder
    system = Tidy(load())
    kit = system.Kit()
    todo, turn = iter(names), 0

    def later(ms: float, f: Callable[[], None]) -> None:
        """Only the newest of these counts: what is looked at may be a timer that rings too often."""
        nonlocal turn
        mine = turn = turn + 1
        kit.after(max(1, round(ms)), lambda: f() if mine == turn else None)

    def next_look() -> None:
        system.up()
        if name := next(todo, None):
            later(300, lambda: step(name, LOOKS[name](kit, system)))
        else:
            kit.quit()

    def step(name: str, steps: Steps, late: bool = False) -> None:
        try:
            wish = steps.throw(TimeoutError(f"it did not happen within {PATIENCE:g} s")) if late else next(steps)
        except StopIteration:
            say(name, "")
            later(1, next_look)
        except Exception as e:
            line = e.__traceback__.tb_next.tb_lineno if e.__traceback__ and e.__traceback__.tb_next else 0
            say(name, f"line {line}: {type(e).__name__}: {e}")
            later(1, next_look)
        else:
            if callable(wish):
                wait(name, steps, wish, time.monotonic() + PATIENCE)
            else:
                later(wish, lambda: step(name, steps))

    def wait(name: str, steps: Steps, true: Callable[[], Any], end: float) -> None:
        if true():
            step(name, steps)
        elif time.monotonic() > end:
            step(name, steps, late=True)
        else:
            later(20, lambda: wait(name, steps, true, end))

    try:
        return kit.run(lambda: later(1, next_look))
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def main() -> int:
    wanted = sys.argv[1:] or list(LOOKS)
    code = run(wanted, lambda name, why: print(json.dumps({"look": name, "ok": not why, "why": why}, ensure_ascii=False), flush=True))
    print(json.dumps({"look": "it leaves when it is told to", "ok": code == 0, "why": "" if code == 0 else f"code {code}"}), flush=True)
    return code


if __name__ == "__main__":
    os._exit(main())
