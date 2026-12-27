"""python -m tests.real.mac.driver [names]: the whole driver process, as the core uses it, on the desktop of a throw-away Mac. One line of JSON for each
check, and pictures, into the folder KHUBIN_REAL_OUT."""
from __future__ import annotations

import faulthandler
import http.server
import json
import multiprocessing
import os
import platform
import socketserver
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable

import HIServices as HI
import Quartz as Q

from khubin.wire import WireError

from .core import Core, Lines, Window

OUT = Path(os.environ.get("KHUBIN_REAL_OUT", "out"))
SAMPLE = "สวัสดีครับ น้ำผึ้ง ๑๒๓ ก็ได้ ที่นี่\tGrüße “quoted” 日本語 👍🏽🇹🇭👨‍👩‍👧 end.\nsecond line, 100% (of) it: a_b-c/d\\e"
CHECKS: list[Callable[[], Any]] = []
LIMIT = 90                      # seconds for one check
SPACE, ESC = 0x31, 0x35
CMD, CTRL = 1 << 20, 1 << 18


def check(f: Callable) -> Callable:
    CHECKS.append(f)
    return f


def say(name: str, ok: bool | None, **more: Any) -> None:
    line = json.dumps({"check": name, "ok": ok, **more}, ensure_ascii=False, default=str)
    print(line, flush=True)
    with open(OUT / "results.jsonl", "a", encoding="utf-8") as f:
        f.write(line + "\n")


class Desk:
    core: Core
    window: Window
    bar: Lines
    hand: Lines


d = Desk()


def middle(rect: list[float]) -> tuple[float, float]:
    return rect[0] + rect[2] / 2, rect[1] + rect[3] / 2


def spread(times: list[float]) -> dict:
    s = sorted(1000 * t for t in times)
    return {"times": len(s), "half_ms": round(s[len(s) // 2], 1), "p95_ms": round(s[int(len(s) * 0.95)], 1), "worst_ms": round(s[-1], 1)} if s else {"times": 0}


def fresh() -> None:
    """The test window in its place and in front, and a new picture of it."""
    d.core.new_gen()
    d.window.tell("home")
    d.window.tell("front")
    d.window.tell("clear")
    d.window.tell("pad")
    time.sleep(0.4)
    d.core.look()


# ------------------------------------------------------------------ the checks


@check
def hello():
    h = d.core.hello
    say("hello", h["screen"] == [round(n) for n in Q.CGDisplayBounds(Q.CGMainDisplayID()).size], seconds=round(d.core.started_in, 2), **{k: h[k] for k in h})
    say("where", None, **d.core.call("where"))
    allowed = d.core.call("allowed")
    say("allowed", allowed == {"screen": True, "control": True}, **allowed)


@check
def look():
    begun = time.monotonic()
    r = d.core.look(save=str(OUT / "look.jpg"))
    first = time.monotonic() - begun
    d.core.cast("awake", on=True)
    times = []
    for _ in range(15):
        begun = time.monotonic()
        d.core.look()
        times.append(time.monotonic() - begun)
    names = [(w["app"], w["title"], w["rect"]) for w in r["windows"]]
    pad = d.window.now["pad_at"]
    seen = r["active"] and d.core.picture().getpixel(tuple(round(v) for v in d.core.at(pad[0] + 5, pad[1] + 5).values()))
    say("the window is in the picture", bool(seen) and min(seen) > 140 and max(seen) < 200, colour=seen)
    say("look", r["active"] and r["active"]["title"] == "Test window", first_s=round(first, 2), ms=r["ms"], active=r["active"], windows=names, again=spread(times))


@check
def clicks():
    fresh()
    x, y = middle(d.window.now["pad_at"])
    for verb, wanted in {"click": ["down", "up"], "double": ["down", "up"] * 2, "triple": ["down", "up"] * 3, "right": ["right_down", "right_up"],
                         "middle": ["middle_down", "middle_up"]}.items():
        since = time.monotonic()
        refused = d.core.refusal(lambda: d.core.act(verb, **d.core.at(x, y)))
        time.sleep(0.15)
        got = [e for e in d.window.got(since) if e["event"].endswith(("down", "up"))]
        off = max((abs(e["x"] + d.window.now["pad_at"][0] - x) + abs(e["y"] + d.window.now["pad_at"][1] - y) for e in got), default=99)
        say(f"click: {verb}", not refused and [e["event"] for e in got] == wanted and got[-1]["clicks"] == len(wanted) // 2 and off <= 2, refused=refused,
            off_by=round(off, 1), counts=[e["clicks"] for e in got], ms=round(1000 * (got[0]["at"] - since)) if got else None)
        d.core.look()
    since = time.monotonic()
    d.core.act("click", mods=["super"], **d.core.at(x, y))
    time.sleep(0.1)
    got = [e for e in d.window.got(since) if e["event"] == "down"]
    say("click: with Cmd", len(got) == 1 and bool(got[0]["flags"] & CMD), got=got)
    d.core.look()
    since = time.monotonic()
    d.core.act("click", **d.core.at(*middle(d.window.now["button_at"])))
    time.sleep(0.3)
    say("click: a button", any(e["event"] == "button" for e in d.window.got(since)))


@check
def drags():
    fresh()
    x, y = middle(d.window.now["pad_at"])
    a, b, since = d.core.at(x - 60, y), d.core.at(x + 60, y + 40), time.monotonic()
    d.core.act("drag", **a, x2=b["x"], y2=b["y"])
    time.sleep(0.15)
    got = [e for e in d.window.got(since) if e["event"] in ("down", "dragged", "up")]
    way = [round(sum(e[k] for e in got if e["event"] == "dragged")) for k in ("dx", "dy")]
    say("drag inside a window", bool(got) and got[-1]["event"] == "up" and abs(way[0] - 120) < 3 and abs(way[1] - 40) < 3, way=way, events=len(got),
        numbers=sorted({e["number"] for e in got}))
    fresh()
    frame = d.window.now["frame"]
    px, py = d.window.now["pad_at"][0] + 150, d.window.now["pad_at"][1] - 24
    a, b = d.core.at(px, py), d.core.at(px + 80, py - 40)
    d.core.act("drag", **a, x2=b["x"], y2=b["y"])
    time.sleep(0.3)
    now = d.window.tell("read")["frame"]
    say("drag a whole window", abs(now[0] - frame[0] - 80) < 4 and abs(now[1] - frame[1] - 40) < 4, moved=[now[0] - frame[0], now[1] - frame[1]])


@check
def wheel():
    fresh()
    x, y = middle(d.window.now["pad_at"])
    for direction, (sx, sy) in {"down": (0, -1), "up": (0, 1), "left": (1, 0), "right": (-1, 0)}.items():
        since = time.monotonic()
        d.core.act("scroll", direction=direction, n=3, **d.core.at(x, y))
        time.sleep(0.15)
        got = [e for e in d.window.got(since) if e["event"] == "wheel"]
        dx, dy = sum(e["dx"] for e in got), sum(e["dy"] for e in got)
        say(f"wheel {direction}", (dx, dy) == (150 * sx, 150 * sy), dx=dx, dy=dy)


@check
def keys():
    fresh()
    for keys_, wanted in {"cmd+c": (8, CMD), "ctrl+a": (0, CTRL), "Return": (36, 0), "f5": (96, 0), "alt+left": (123, 1 << 19), "?": (44, 1 << 17), "Escape": (53, 0),
                          "page down": (121, 0)}.items():
        since = time.monotonic()
        refused = d.core.refusal(lambda: d.core.act("key", text=keys_))
        end = time.monotonic() + 2
        while not (got := [e for e in d.window.got(since) if e["event"] == "key_down"]) and time.monotonic() < end:
            time.sleep(0.12)
        say(f"key {keys_}", bool(got) and len(got) == 1 and got[0]["code"] == wanted[0] and got[0]["flags"] & 0x1E0000 == wanted[1], refused=refused, got=got)
    d.window.tell("text")
    d.core.act("type", text="abc def")
    d.core.act("key", text="cmd+a")
    d.core.act("type", text="over")
    for _ in range(20):                                                 # the program works it off in its own time
        time.sleep(0.2)
        if d.window.tell("read")["text"] == "over":
            break
    say("select all and write over it", d.window.now["text"] == "over", text=d.window.now["text"])
    since = time.monotonic()
    d.window.tell("pad")
    d.core.act("hold", text="Right", n=1200)
    time.sleep(0.1)
    got = [e for e in d.window.got(since) if e["event"] in ("key_down", "key_up")]
    say("a key that is held repeats", sum(bool(e.get("repeat")) for e in got) > 10 and got[-1]["event"] == "key_up", downs=sum(e["event"] == "key_down" for e in got),
        repeats=sum(bool(e.get("repeat")) for e in got), last=got[-1:])


# ---- text into real programs

def _ax(el: Any, name: str) -> Any:
    wrong, value = HI.AXUIElementCopyAttributeValue(el, name, None)
    return value if not wrong else None


def _pid(bundle: str) -> int:
    from AppKit import NSRunningApplication
    found = NSRunningApplication.runningApplicationsWithBundleIdentifier_(bundle)
    return found[0].processIdentifier() if found else 0


def _focused_text(pid: int) -> str:
    el = _ax(HI.AXUIElementCreateApplication(pid), "AXFocusedUIElement")
    return str(_ax(el, "AXValue") or "") if el is not None else ""


@check
def typing():
    """TextEdit, a plain text, so that it changes nothing by itself."""
    subprocess.run(["defaults", "write", "com.apple.TextEdit", "RichText", "-bool", "false"], check=False)
    for off in ("SmartQuotes", "SmartDashes", "TextReplacement", "CorrectSpellingAutomatically", "CheckSpellingWhileTyping"):
        subprocess.run(["defaults", "write", "com.apple.TextEdit", off, "-bool", "false"], check=False)
    for off in ("NSAutomaticCapitalizationEnabled", "NSAutomaticPeriodSubstitutionEnabled", "NSAutomaticSpellingCorrectionEnabled"):
        subprocess.run(["defaults", "write", "-g", off, "-bool", "false"], check=False)
    page = OUT / "page.txt"
    page.write_text("")
    subprocess.run(["open", "-a", "TextEdit", str(page.resolve())], check=False)
    time.sleep(5)
    d.core.new_gen()
    r = d.core.look(save=str(OUT / "textedit.jpg"))
    say("TextEdit is in front", bool(r["active"]) and r["active"]["app"] == "TextEdit", active=r["active"])
    pid = _pid("com.apple.TextEdit")
    for speed, text in (("slow", SAMPLE), ("normal", SAMPLE), ("fast", SAMPLE), ("normal", SAMPLE * 8), ("fast", SAMPLE * 30)):
        d.core.act("key", text="cmd+a")
        d.core.act("key", text="backspace")
        begun = time.monotonic()
        refused = d.core.refusal(lambda: d.core.act("type", text=text, speed=speed))
        took = time.monotonic() - begun
        time.sleep(1.0)
        got = _focused_text(pid)
        at = next((i for i, (a, b) in enumerate(zip(got, text)) if a != b), min(len(got), len(text)))
        say(f"TextEdit, {speed}, {len(text)} characters", got == text, refused=refused, seconds=round(took, 2), arrived=len(got), differs_at=None if got == text else [at, got[at - 5:at + 20], text[at - 5:at + 20]])
    d.core.look(save=str(OUT / "textedit-typed.jpg"))
    d.core.act("key", text="cmd+a")
    d.core.act("key", text="backspace")
    d.core.act("key", text="cmd+s")
    subprocess.run(["/bin/sh", "-c", "kill $(pgrep -x TextEdit)"], check=False)
    time.sleep(1)


# ---- the person


def _spin(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        sum(i * i for i in range(1000))


class Tap:
    """When which process sent something: what arrives in the session, seen by the test itself."""

    def __init__(self) -> None:
        self.seen: list[tuple[float, int, int]] = []
        self.late: list[float] = []
        ready = threading.Event()

        def came(_proxy: Any, kind: int, event: Any, _data: Any) -> Any:
            if kind < 100:                      # when it was posted: this test may be slow to hear of it
                self.late.append(time.monotonic() - Q.CGEventGetTimestamp(event) / 1e9)
                self.seen.append((Q.CGEventGetTimestamp(event) / 1e9, Q.CGEventGetIntegerValueField(event, Q.kCGEventSourceUnixProcessID), kind))
            return event

        def run() -> None:
            mask = sum(1 << k for k in (1, 2, 5, 6, 10, 11, 12, 22))
            tap = Q.CGEventTapCreate(Q.kCGSessionEventTap, Q.kCGTailAppendEventTap, Q.kCGEventTapOptionListenOnly, mask, came, None)
            Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), Q.CFMachPortCreateRunLoopSource(None, tap, 0), Q.kCFRunLoopCommonModes)
            ready.set()
            Q.CFRunLoopRun()
        threading.Thread(target=run, daemon=True).start()
        ready.wait(5)


@check
def takeover():
    """From the hand to the last thing that the driver sends, while its own threads and three other processes compute."""
    fresh()
    tap, driver = Tap(), d.core.process.pid
    d.core.cast("awake", on=True)
    bar, glass = (int(n) for n in d.bar.ask("where").split()[1:])
    d.core.cast("own", windows=[bar, glass], bar=[bar], overlay=glass, scale=1)
    d.core.act("move", x=600, y=600, check=False)
    for load in ("quiet", "busy"):
        spinning = [multiprocessing.get_context("spawn").Process(target=_spin, args=(LIMIT,), daemon=True) for _ in range(3)] if load == "busy" else []
        for p in spinning:
            p.start()
        if load == "busy":
            d.core.call("stream", on=True, fps=30)
            time.sleep(1)
        for what in ("move", "key 11", "wheel"):
            stopped, told, went_on, missed, early = [], [], 0, [], 0
            for i in range(12):
                gen = d.core.new_gen()
                d.window.tell("front")
                d.window.tell("text")
                d.core.cast("arm", on=True)
                looks = [d.core.begin("look", elements=False) for _ in range(6)] if load == "busy" else []
                answer = d.core.acting("type", text="x" * 1500, speed="normal", gen=gen, frame=None)
                time.sleep(0.35 + 0.013 * i)
                begun = time.monotonic()
                at = float(d.hand.ask(what))
                took = d.core.until("takeover", begun - 0.1, 2)
                refused = d.core.refusal(answer)
                for look_ in looks:
                    d.core.refusal(look_)
                time.sleep(0.05)
                # From the event itself: the hand of this test takes up to 250 ms to move when the machine has much to do.
                at = next((t for t, pid, _ in list(tap.seen) if pid == d.hand.process.pid and t >= begun), at)
                ours = [t for t, pid, _ in list(tap.seen) if pid == driver]
                before = [t for t in ours if at - 0.2 < t < at]
                after = [t for t in ours if t >= at]
                if not took or refused != "person":
                    missed.append((round(at, 3), took, refused, len(before), len(after)))
                    continue
                if not before:                  # it had not begun to write yet
                    early += 1
                    continue
                stopped.append((max(after) - at) if after else 0.0)
                told.append(took[0] - at)
                went_on += len(after)
            s = spread(stopped)
            say(f"takeover by {what}, {load}", not missed and s.get("worst_ms", 999) < 100, missed=missed, before_it_wrote=early, until_the_last_key=s, until_the_core_knows=spread(told), keys_after=went_on)
        say("the clocks agree", 0 <= min(tap.late) < 0.01, least_ms=round(1000 * min(tap.late), 2), test_hears_after=spread(tap.late))
        if load == "busy":
            d.core.call("stream", on=False)
        for p in spinning:
            p.terminate()


@check
def no_false_alarm():
    """Thirty steps of our own while we are armed."""
    fresh()
    d.core.cast("arm", on=True)
    since = time.monotonic()
    x, y = middle(d.window.now["pad_at"])
    refused = []
    for i in range(6):
        for verb, about in (("click", d.core.at(x, y + i)), ("scroll", {**d.core.at(x, y), "direction": "down", "n": 3}), ("key", {"text": "cmd+c"}),
                            ("type", {"text": "กขค abc"}), ("move", d.core.at(x + 30, y + 5 * i))):
            refused.append(d.core.refusal(lambda: d.core.act(verb, check=False, **about)))
    say("our own work is not the person", not d.core.of("takeover", since) and not any(refused), told=d.core.of("takeover", since), refused=[r for r in refused if r])
    d.core.cast("arm", on=False)


@check
def esc_and_shortcut():
    since = time.monotonic()
    d.core.cast("awake", on=True)
    time.sleep(0.3)
    d.core.new_gen()
    d.core.cast("arm", on=True)
    time.sleep(0.2)
    d.hand.ask("esc2")
    say("Esc twice", d.core.until("esc2", since) is not None, events=[(e, p) for t, e, p in d.core.events if t >= since and e != "aside"])
    wrong = [d.core.refusal(lambda: d.core.call("hotkey", open=k)) for k in ("cmd+space", "alt+j", "ctrl+cmd+j", "ctrl+cmd+j")]
    say("the shortcut is left to the ui", not any(wrong), answers=wrong)
    fresh()
    since = time.monotonic()
    d.core.cast("arm", on=True)
    d.hand.ask(f"key 38 {CMD | CTRL}")
    time.sleep(0.5)
    say("our shortcut is no takeover", not d.core.of("hotkey", since) and not d.core.of("takeover", since), takeover=d.core.of("takeover", since))
    d.core.cast("arm", on=False)
    d.window.tell("text")
    before = d.core.call("focused")
    for _ in range(3):
        d.hand.ask("key 0")
    time.sleep(0.2)
    after = d.core.call("focused")
    say("keys of the person are counted", after["typed"] - before["typed"] == 3, before=before, after=after)


@check
def our_windows():
    fresh()
    bar, glass = (int(n) for n in d.bar.ask("where").split()[1:])
    height = Q.CGDisplayBounds(Q.CGMainDisplayID()).size.height
    x, y = 80 + 130, height - 530 - 30                                  # the middle of the bar
    d.core.cast("own", windows=[bar, glass], bar=[bar], overlay=glass, scale=1)
    time.sleep(0.5)
    d.core.look(save=str(OUT / "without-us.jpg"))
    a = d.core.at(x, y)
    colour = d.core.picture().getpixel((round(a["x"]), round(a["y"])))
    say("our bar is not in the picture", not (colour[0] > 200 and colour[1] < 60), colour=colour)
    since = time.monotonic()
    refused = d.core.refusal(lambda: d.core.act("click", **a))
    time.sleep(0.2)
    got = [e["event"] for e in d.window.got(since) if e["event"] in ("down", "up")]
    ours = d.bar.ask("pressed").split()[1]
    say("a click goes through our bar", not refused and got == ["down", "up"] and ours == "0", refused=refused, asides=len(d.core.of("aside", since)), got=got, ours=ours)
    d.bar.ask("note")
    time.sleep(0.2)
    begun = time.monotonic()
    d.core.look(save=str(OUT / "with-a-note.jpg"))
    took = time.monotonic() - begun
    n = d.core.at(760, height - 520)
    colour = d.core.picture().getpixel((round(n["x"]), round(n["y"])))
    bar_ = d.core.picture().getpixel((round(a["x"]), round(a["y"])))
    say("the AI sees its own note and not the bar", colour[2] > 180 and colour[0] < 90 and not (bar_[0] > 200 and bar_[1] < 60), note=colour, bar=bar_, seconds=round(took, 2))
    d.bar.ask("no_note")
    since = time.monotonic()
    d.core.call("stream", on=True, fps=5)
    frame = d.core.until("frame", since, 6)
    d.core.call("stream", on=False)
    if frame:
        import io
        from PIL import Image
        p = Image.open(io.BytesIO(frame[1]["data"])).convert("RGB")
        p.save(OUT / "for-the-phone.jpg")
        colour = p.getpixel((round((x - 90) * p.width / Q.CGDisplayBounds(Q.CGMainDisplayID()).size.width), round(y * p.height / height)))
    say("the phone sees our bar", bool(frame) and colour[0] > 200 and colour[1] < 90, colour=frame and colour)
    d.bar.ask("keys")
    d.core.cast("keyboard", on=True)
    d.window.tell("text")
    d.window.tell("clear")
    refused = d.core.refusal(lambda: d.core.act("type", text="below"))
    d.core.cast("keyboard", on=False)
    time.sleep(0.2)
    say("writing goes past our bar", not refused and d.window.tell("read")["text"] == "below", refused=refused, text=d.window.now["text"])
    d.core.cast("own", windows=[], bar=[], overlay=0, scale=1)


@check
def behind():
    """A click into a window behind: its button has to notice the first one."""
    fresh()
    other = Window(second=True)
    try:
        time.sleep(0.3)
        d.core.look(save=str(OUT / "two-windows.jpg"))
        x, y = d.window.now["pad_at"][0] + 40, d.window.now["pad_at"][1] + 200
        for i in range(4):
            here, there = (d.window, other) if i % 2 == 0 else (other, d.window)
            px, py = (x, y) if i % 2 == 0 else middle(other.now["button_at"])
            since = time.monotonic()
            refused = d.core.refusal(lambda: d.core.act("click", **d.core.at(px, py)))
            time.sleep(0.3)
            got = [e["event"] for e in here.got(since) if e["event"] in ("down", "button")]
            now = here.tell("read")
            say(f"a click into a window behind, {i}", got in (["down"], ["button"]) and now["active"] and now["key"], refused=refused, got=got, seconds=round(time.monotonic() - since, 2))
            d.core.look()
    finally:
        other.tell("quit")
        time.sleep(0.5)


@check
def stale():
    fresh()
    x, y = middle(d.window.now["pad_at"])
    a = d.core.at(x, y)
    d.core.picture().save(OUT / "before-the-paint.png")
    d.window.tell("paint:20,120,40")
    since = time.monotonic()
    refused = d.core.refusal(lambda: d.core.act("click", **a))
    d.core.look(save=str(OUT / "after-the-paint.jpg"))
    say("a place that has changed is not clicked", refused == "stale" and not [e for e in d.window.got(since) if e["event"] == "down"], refused=refused)
    d.window.tell("paint:170,170,170")
    d.core.look()
    s = d.core.call("settle", gen=d.core.gen, after="click", final=True)
    say("settle", s["settled"], **s)


@check
def hidden_keys():
    fresh()
    d.window.tell("secret")
    time.sleep(0.3)
    refused = d.core.refusal(lambda: d.core.act("type", text="nobody"))
    say("nothing is typed while the keyboard is hidden", refused == "blind" and d.window.tell("read")["secret"] == 0, refused=refused)
    since = time.monotonic()
    d.window.tell("secret")
    d.core.new_gen()
    d.core.cast("arm", on=True)
    time.sleep(0.4)
    d.hand.ask("esc2")
    say("Esc twice while the keyboard is hidden", d.core.until("esc2", since) is not None, events=[e for t, e, _ in d.core.events if t >= since])
    d.core.cast("arm", on=False)
    d.window.tell("pad")


@check
def overview():
    fresh()
    for name, keys_ in {"Mission Control": "ctrl+up", "Spotlight": "cmd+space"}.items():
        d.core.act("key", text=keys_)
        time.sleep(1.5)
        d.core.look(save=str(OUT / f"{name.replace(' ', '-').lower()}.jpg"))
        f = d.core.call("focused")
        say(f"{name} is noticed", f["xid"] == 0, focused=f)
        d.core.act("key", text="escape", check=False)
        time.sleep(1.2)
        f = d.core.call("focused")
        say(f"{name} is over", f["xid"] != 0, focused=f)


# ---- text into other programs

@check
def a_question_of_macos():
    """Chrome was put there by a program that has marked it as downloaded, so macOS asks before it opens it for the first time."""
    fresh()
    _open(["open", "-a", "Google Chrome", "--args", "--no-first-run", "--no-default-browser-check", "--user-data-dir=/tmp/chrome-first"])
    for _ in range(60):
        time.sleep(1)
        r = d.core.look()
        if r["active"] and r["active"]["app"] != "Test Program":
            break
    d.core.look(save=str(OUT / "question.jpg"))
    app, rect = r["active"]["app"], r["active"]["rect"]
    if app == "Google Chrome":
        say("macOS asks nothing here", None)
    else:
        refused = [d.core.refusal(lambda: d.core.act("type", text="yes")), d.core.refusal(lambda: d.core.act("key", text="escape")),
                   d.core.refusal(lambda: d.core.act("click", x=rect[0] + rect[2] / 2, y=rect[1] + rect[3] - 30))]
        say("what macOS asks is for the person alone", refused == ["out_of_reach"] * 3, refused=refused, active=r["active"])
        subprocess.run(["sudo", "pkill", "-x", "CoreServicesUIAgent"], check=False)
        subprocess.run(["sudo", "pkill", "-x", "UserNotificationCenter"], check=False)
    subprocess.run(["sudo", "xattr", "-dr", "com.apple.quarantine", "/Applications/Google Chrome.app"], check=False)
    subprocess.run(["sudo", "pkill", "-x", "Google Chrome"], check=False)
    time.sleep(2)


PAGE = b"""<!doctype html><meta charset=utf-8><title>Typing</title><textarea autofocus style="width:90%;height:300px"></textarea>
<script>const t = document.querySelector("textarea"); let n = 0;
t.oninput = () => fetch("/" + ++n, {method: "POST", body: t.value}); onload = () => t.focus()</script>"""


class _Page(http.server.BaseHTTPRequestHandler):
    """A page with a field, that says what stands in it."""
    got, n = "", 0

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(PAGE)
        _Page.n = 0

    def do_POST(self) -> None:
        said = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if int(self.path[1:] or 0) > _Page.n:           # one may overtake the other
            _Page.n, _Page.got = int(self.path[1:]), said
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_: Any) -> None: ...


def _open(command: list[str]) -> None:
    """Not waited for: the first start of a large program takes a minute or more on these machines."""
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@check
def browsers():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Page)           # not HTTPServer: that looks for our name in the network, and macOS asks about it
    threading.Thread(target=server.serve_forever, daemon=True).start()
    page = f"http://127.0.0.1:{server.server_address[1]}/"
    chrome = ["--args", "--no-first-run", "--no-default-browser-check", "--user-data-dir=/tmp/chrome-test", page]
    text = SAMPLE.replace("\t", " ")
    for name, command in {"Google Chrome": ["open", "-a", "Google Chrome", *chrome], "Safari": ["open", "-a", "Safari", page]}.items():
        _open(command)
        for _ in range(90):
            time.sleep(1)
            d.core.new_gen()
            r = d.core.look(save=str(OUT / f"{name.split()[-1].lower()}.jpg"))
            if r["active"] and r["active"]["app"] == name and "Typing" in r["active"]["title"]:
                break
        time.sleep(2)
        for speed, times in (("slow", 1), ("normal", 1), *[("normal", 10)] * 3, *[("fast", 10)] * 3):
            for keys_ in ("cmd+a", "backspace"):
                d.core.refusal(lambda: d.core.act("key", text=keys_))
                d.core.call("settle", gen=d.core.gen, after="key")                      # as the core does it between two steps
            begun = time.monotonic()
            refused = d.core.refusal(lambda: d.core.act("type", text=text * times, speed=speed))
            took = time.monotonic() - begun
            got = None
            while got != _Page.got and time.monotonic() - begun < 60:                   # Safari on GitHub's macOS 27 takes seconds more to show it
                got = _Page.got
                time.sleep(2)
            at = next((i for i, (a, b) in enumerate(zip(got, text * times)) if a != b), min(len(got), len(text) * times))
            say(f"{name}, {speed}, {len(text) * times} characters", got == text * times, refused=refused, seconds=round(took, 2), arrived=len(got),
                differs_at=None if got == text * times else [at, got[at - 5:at + 20], (text * times)[at - 5:at + 20]], active=r["active"]["app"])
            _Page.got = ""
        d.core.refusal(lambda: d.core.act("key", text="cmd+q"))
        time.sleep(1.5)


# Each field in its row, 40 px below the one before. What stands in them is told to the server after every change.
FIELDS = """<!doctype html><meta charset=utf-8><title>Fields</title>
<style>body{margin:0} input,textarea,div{position:absolute;left:20px;width:300px;height:30px;box-sizing:border-box;border:1px solid #888;font-size:16px}</style>
<input id=plain><input id=phone><input id=five maxlength=5><textarea id=area></textarea><div id=rich contenteditable></div>
<div id=drawn>drawn:<textarea id=hidden style="left:2px;top:4px;width:1px;height:16px;border:0;opacity:0"></textarea></div><input id=deaf><input id=late>
<script>
let n = 0;
const say = (id, text) => fetch("/" + ++n + "/" + id, {method: "POST", body: text});
document.querySelectorAll("body > *:not(script)").forEach((e, i) => { e.style.top = 10 + 40 * i + "px"; e.addEventListener("input", () => setTimeout(() => say(e.id, e.value ?? e.innerText))); });
phone.addEventListener("input", () => { const n = phone.value.replace(/\\D/g, ""); phone.value = [n.slice(0, 3), n.slice(3, 6), n.slice(6)].filter(x => x).join("-"); });
drawn.onmousedown = e => { e.preventDefault(); hidden.focus(); };
hidden.oninput = () => { drawn.firstChild.data += hidden.value; hidden.value = ""; };
deaf.onkeydown = deaf.onkeypress = deaf.onbeforeinput = e => e.preventDefault();
document.addEventListener("mousedown", e => { if (e.target === late) { const t = Date.now(); while (Date.now() - t < 1000); } });
</script>""".encode()


class _Fields(_Page):
    there: dict[str, str] = {}
    last: dict[str, int] = {}

    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(FIELDS)
        _Fields.last.clear()

    def do_POST(self) -> None:
        n, field = self.path[1:].split("/")
        said = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if int(n) > _Fields.last.get(field, 0):         # one may overtake the other
            _Fields.last[field], _Fields.there[field] = int(n), said
        self.send_response(200)
        self.end_headers()


def _page_at(pid: int) -> tuple[float, float] | None:
    todo = [_ax(HI.AXUIElementCreateApplication(pid), "AXFocusedWindow")]
    while todo:
        el = todo.pop(0)
        if el is not None and _ax(el, "AXRole") == "AXWebArea":
            return tuple(HI.AXValueGetValue(_ax(el, "AXPosition"), 1, None)[1])
        todo += _ax(el, "AXChildren") or [] if el is not None else []
    return None


@check
def fields():
    """What was typed into a field that has been clicked stands there, or the AI hears that it does not. And nobody waits for that."""
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Fields)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    page = f"http://127.0.0.1:{server.server_address[1]}/"
    bar, glass = (int(n) for n in d.bar.ask("where").split()[1:])
    d.core.cast("own", windows=[bar, glass], bar=[bar], overlay=glass, scale=1)         # it lies over some of them
    chrome = ["--args", "--no-first-run", "--no-default-browser-check", "--user-data-dir=/tmp/chrome-fields", page]
    for name, id_, command in (("Google Chrome", "com.google.Chrome", ["open", "-na", "Google Chrome", *chrome]), ("Safari", "com.apple.Safari", ["open", "-a", "Safari", page])):
        _open(command)
        at = None
        for _ in range(60):
            time.sleep(1)
            d.core.new_gen()
            r = d.core.look(save=str(OUT / f"fields-{name.split()[-1].lower()}.jpg"))
            if r["active"] and r["active"]["app"] == name and "Fields" in r["active"]["title"] and (at := _page_at(_pid(id_))):
                break
        if at is None:
            say(f"{name} shows the page", False, active=r["active"])
            continue
        time.sleep(1)
        for round_ in (1, 2):
            for i, (field, text, wanted, says) in enumerate((("plain", "สวัสดี hello", "สวัสดี hello", ""), ("phone", "0812345678", "081-234-5678", ""), ("five", "abcdefgh", "abcde", "garbled"),
                                                             ("area", "Größe “2” 👍🏽", "Größe “2” 👍🏽", ""), ("rich", "rich text", "rich text", ""), ("drawn", "let x", "drawn:let x", ""),
                                                             ("deaf", "nobody hears", None, "garbled" if round_ == 1 else ""), ("late", "after a while", "after a while", ""))):
                _Fields.there.pop(field, None)
                for again in range(3):
                    d.core.new_gen()
                    d.core.look(save=str(OUT / f"before-{name.split()[-1].lower()}-{field}-{round_}-{again}.jpg"))
                    d.core.act("click", **d.core.at(at[0] + 150, at[1] + 25 + 40 * i))
                    d.core.call("settle", gen=d.core.gen, after="click")
                    begun, words = time.monotonic(), ""
                    try:
                        if round_ == 2 and field != "drawn":
                            d.core.act("key", text="cmd+a")
                        d.core.act("type", text=text)
                    except WireError as e:
                        words = str(e)
                    took = time.monotonic() - begun
                    if "nothing was typed" not in words:
                        break
                    d.core.look(save=str(OUT / f"in-the-way-{name.split()[-1].lower()}-{field}-{round_}-{again}.jpg"))
                time.sleep(0.6)
                there = _Fields.there.get(field)
                if round_ == 2 and field == "drawn":
                    wanted = "drawn:let xlet x"
                say(f"{name}, field {field}, {round_}", bool(words) == bool(says) and there == wanted, says=words, there=there, ms=round(1000 * took), clicked=again + 1)
        d.core.look(save=str(OUT / f"fields-{name.split()[-1].lower()}.jpg"))
        d.core.refusal(lambda: d.core.act("key", text="cmd+q"))
        time.sleep(1.5)
    d.core.cast("own", windows=[], bar=[], overlay=0, scale=1)


@check
def terminal():
    """`cat` writes down what arrives."""
    file = OUT / "from-the-terminal.txt"
    file.unlink(missing_ok=True)
    _open(["open", "-a", "Terminal"])
    for _ in range(30):
        time.sleep(2)
        d.core.new_gen()
        r = d.core.look(save=str(OUT / "terminal.jpg"))
        if r["active"] and r["active"]["app"] == "Terminal":
            break
    time.sleep(3)
    for speed in ("normal", "fast"):
        d.core.act("type", text=f"cat > {file.resolve()}\n", speed=speed)
        time.sleep(0.5)
        refused = d.core.refusal(lambda: d.core.act("type", text=SAMPLE + "\n", speed=speed))
        time.sleep(0.5)
        d.core.act("key", text="ctrl+d")
        time.sleep(0.5)
        got = file.read_text("utf-8") if file.exists() else ""
        say(f"Terminal, {speed}", got == SAMPLE + "\n", refused=refused, active=r["active"], got=got)
    d.core.act("key", text="cmd+q")
    time.sleep(1)


@check
def leaving():
    children = subprocess.run(["pgrep", "-P", str(d.core.process.pid)], capture_output=True, text=True).stdout.split()
    code, took = d.core.close()
    time.sleep(0.5)
    left = [p for p in children if subprocess.run(["ps", "-p", p], capture_output=True).returncode == 0]
    say("the driver leaves", code == 0 and not left and took < 5, code=code, seconds=round(took, 2), children=len(children), left=left)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    wanted = sys.argv[1:]
    print(platform.mac_ver()[0], sys.version, flush=True)
    d.window, d.bar, d.hand = Window(), Lines("bar"), Lines("hand")
    d.core = Core()
    d.core.bar = d.bar
    d.core.cast("awake", on=True)
    for f in CHECKS:
        if wanted and f.__name__ not in wanted and f is not leaving:
            continue
        print(f"-- {f.__name__}", flush=True)
        faulthandler.dump_traceback_later(LIMIT * (4 if f in (browsers, fields, a_question_of_macos) else 1), exit=True)
        try:
            f()
        except Exception as e:
            traceback.print_exc()
            say(f.__name__, False, error=repr(e))
    faulthandler.cancel_dump_traceback_later()
    d.window.tell("quit")
    results = [json.loads(line) for line in (OUT / "results.jsonl").read_text("utf-8").splitlines()]
    bad = [r["check"] for r in results if r["ok"] is False or r["ok"] is not None and not r["ok"]]
    print(f"{len(results) - len(bad)} of {len(results)} hold; not: {bad}", flush=True)
    os._exit(bool(bad))


if __name__ == "__main__":
    main()
