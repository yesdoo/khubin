"""How long from somebody else's hand on the mouse or the keyboard until ours stop, also while three threads of the driver compute."""
from __future__ import annotations

import sys
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from khubin.driver import keys
from khubin.driver.lookout import Lookout
from khubin.driver.own import Own
from khubin.driver.stop import Refused
from khubin.driver.win import api

from .desk import Helper, Report, run, until

ROUNDS = 12


@contextmanager
def three_compute(on: bool) -> Iterator[None]:
    busy = threading.Event()
    if on:
        busy.set()
        for _ in range(3):
            threading.Thread(target=lambda: [sum(range(500)) for _ in iter(busy.is_set, False)], daemon=True).start()
    try:
        yield
    finally:
        busy.clear()


def stopping(r: Report) -> None:
    from khubin.driver.win import system as here
    sys.setswitchinterval(0.001)                        # as khubin/driver/__main__.py does it
    gone, really = [0.0], api.user32.SendInput          # when the last event has left us: Python may let us know of it much later

    def send_input(*a):
        gone[0] = time.monotonic()
        return really(*a)
    api.user32.SendInput = send_input
    here.prepare(lambda on: None)
    screen = here.Screen()
    screen.use(screen.monitors()[0])
    events: list[tuple[float, str]] = []
    lookout = Lookout(here.WATCHER, Own(), lambda what, **p: events.append((time.monotonic(), what)), lambda: None)
    lookout.scale, stop, generation = 1.0, lookout.stop, 0
    lookout.start()
    lookout.rest(False)
    r("somebody watches", until(lookout.sees, 15))
    hand, keyboard = here.Hand(screen), here.Keyboard(screen, stop, lambda: lookout.modifier_at)
    person = Helper("tests.real.win.person")
    person.wait(lambda m: "ready" in m)
    here.stay_awake(True)

    def new() -> int:
        nonlocal generation
        generation += 1
        stop.newer(generation)
        lookout.arm(True)
        time.sleep(0.15)
        return generation

    for name, wait in (("time.sleep", time.sleep), ("stop.wait", lambda s: stop.wait(s, 0))):
        for wish in (0.002, 0.012, 0.022):
            took = []
            for _ in range(30):
                begun = time.monotonic()
                wait(wish)
                took.append((time.monotonic() - begun) * 1000)
            r(f"{name}({wish}) is short, ms", max(took) < wish * 1000 + 8, _spread(took))
    for load in (False, True):
        with three_compute(load):
            label = "three threads compute" if load else "nothing else"
            g, back = new(), []
            for _ in range(40):
                begun = time.monotonic()
                keyboard.press(keys.Combo((), "F24"), g)
                back.append((time.monotonic() - begun) * 1000)
            r(f"{label}: a key of ours, until it is known to have arrived", True, _spread(back))
            for what in ("move", "button", "wheel", "key"):
                stopped, told = [], []
                for i in range(ROUNDS):
                    g, ended = new(), threading.Event()

                    def hands() -> None:                # they move the mouse a little, without a pause
                        try:
                            while True:
                                stop.check(g)
                                hand.to(300 + int(gone[0] * 1000) % 7, 300)
                                stop.wait(0.008, g)
                        except Refused:
                            pass
                        ended.set()
                    events.clear()
                    threading.Thread(target=hands, daemon=True).start()
                    time.sleep(0.1 + i * 0.007)
                    person.said.clear()
                    person.ask(do=what)
                    sent = person.wait(lambda m: m.get("did") == what)["at"]
                    if not ended.wait(3):
                        stop.newer(generation + 1000)
                        stopped.append(float("inf"))
                        continue
                    stopped.append((gone[0] - sent) * 1000)
                    at = until(lambda: next((t for t, e in events if e == "takeover"), None), 2)
                    told.append((at - sent) * 1000 if at else float("inf"))
                r(f"{label}: {what}, our last movement leaves so many ms after it", max(stopped) < 100, _spread(stopped))
                r(f"{label}: {what}, until the core could hear of it, ms", max(told, default=9e9) < 1000, _spread(told))
    wrong = 0
    g = new()
    events.clear()
    for i in range(60):
        try:
            hand.to(200 + i * 7, 300)
            hand.wheel("up", 1)
            hand.wheel("down", 1)
            keyboard.press(keys.parse("shift+f24")[0], g)
            stop.wait(0.01 * (i % 20), g)
        except Refused:
            wrong, g = wrong + 1, new()
    r("false alarms in 60 pieces of our own work", not wrong and not events, {"wrong": wrong, "events": events[:3]})
    here.stay_awake(False)
    lookout.end()
    person.end()


def _spread(ms: list[float]) -> dict:
    s = sorted(ms)
    return {"half": round(s[len(s) // 2], 2), "worst": round(s[-1], 2), "n": len(s)}


if __name__ == "__main__":
    raise SystemExit(run("tests.real.win.hands", {"stopping": (stopping, 240)}))
