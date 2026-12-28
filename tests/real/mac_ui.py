"""The face of Khubin on a real Mac: starts khubin.ui the way the core does, puts another program below it, uses both with a real mouse and a
real keyboard, and says for each question what happened.

    KHUBIN_REAL_DESKTOP=yes python -m tests.real.mac_ui [folder for pictures] [name of one check ...]
    KHUBIN_SHAPE=never ...      without the shape of the windows, as on a system that no longer has it

Only for a computer that nobody uses, like GitHub's: it takes the mouse and the keyboard. Each line of the result is one JSON object: {"check", "ok": true |
false | null, ...}; null: only a measurement or a picture, somebody has to look. Ends with 1 when something is false."""
from __future__ import annotations

import asyncio
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    raise SystemExit("it takes the mouse and the keyboard: only with KHUBIN_REAL_DESKTOP=yes, on a computer that nobody uses")

from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSPasteboard, NSPasteboardTypeString, NSRunningApplication, NSScreen,  # noqa: E402
                    NSWindow, NSWorkspace)
from Foundation import NSMakePoint  # noqa: E402
from Quartz import (CGEventCreateKeyboardEvent, CGEventCreateMouseEvent, CGEventPost, CGEventSetFlags, CGEventSetIntegerValueField,  # noqa: E402
                    CGWindowListCopyWindowInfo, kCGEventFlagMaskCommand, kCGEventFlagMaskControl, kCGEventFlagMaskShift, kCGEventLeftMouseDown,
                    kCGEventLeftMouseDragged, kCGEventLeftMouseUp, kCGEventMouseMoved, kCGHIDEventTap, kCGMouseButtonLeft, kCGMouseEventClickState,
                    kCGNullWindowID, kCGWindowListOptionAll, kCGWindowListOptionOnScreenOnly)

from khubin.ui.words import say  # noqa: E402
from khubin.wire import Child  # noqa: E402

HERE = Path(__file__).resolve()
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "mac-ui-pictures").resolve()
ONLY = set(sys.argv[2:])
MODE = os.environ.get("KHUBIN_SHAPE", "")
CODES = {"a": 0x00, "b": 0x0B, "c": 0x08, "d": 0x02, "e": 0x0E, "f": 0x03, "g": 0x05, "h": 0x04, "i": 0x22, "j": 0x26, "k": 0x28, "l": 0x25,
         "m": 0x2E, "n": 0x2D, "o": 0x1F, "p": 0x23, "q": 0x0C, "r": 0x0F, "s": 0x01, "t": 0x11, "u": 0x20, "v": 0x09, "w": 0x0D, "x": 0x07,
         "y": 0x10, "z": 0x06, " ": 0x31, "\r": 0x24, "\x1b": 0x35, "\t": 0x30, "<": 0x7B, ">": 0x7C}
HOLD = {"cmd": (0x37, kCGEventFlagMaskCommand), "ctrl": (0x3B, kCGEventFlagMaskControl), "shift": (0x38, kCGEventFlagMaskShift)}
VALUES = {"language": "en", "position": "center", "hotkey": "ctrl+super+j", "theme": {"background": "", "text": "", "accent": ""}, "mic": "", "model": "standard",
          "speed": "normal", "confirm": "ask", "countdown_s": 5, "instructions": "", "listen_on_open": True, "remote": {"on": False, "devices": []},
          "start_early": True, "blocked_apps": ["1Password"], "debug_log": False, "at_login": False}
OPTIONS = {"mics": [], "models": ["standard", "careful"]}
CHECKS, FAILED = [], []


def check(f):
    CHECKS.append(f)
    return f


def report(name: str, ok, **more) -> None:
    ok = ok if ok is None else bool(ok)
    if ok is False:
        FAILED.append(name)
    print(json.dumps({"check": name, "ok": ok, **more}, ensure_ascii=False), flush=True)


# ---------------------------------------------------------------- a hand


def _mouse(kind, x, y, clicks=0):
    e = CGEventCreateMouseEvent(None, kind, (x, y), kCGMouseButtonLeft)
    if clicks:
        CGEventSetIntegerValueField(e, kCGMouseEventClickState, clicks)
    CGEventPost(kCGHIDEventTap, e)


async def move(x, y):
    _mouse(kCGEventMouseMoved, x, y)
    await asyncio.sleep(0.03)


async def click(x, y, pause=0.05):
    """pause=0: the mouse jumps there and presses at once, as remote desktops do."""
    _mouse(kCGEventMouseMoved, x, y)
    await asyncio.sleep(pause)
    _mouse(kCGEventLeftMouseDown, x, y, 1)
    await asyncio.sleep(0.03)
    _mouse(kCGEventLeftMouseUp, x, y, 1)
    await asyncio.sleep(0.25)


def _key(code, down, flags=0):
    e = CGEventCreateKeyboardEvent(None, code, down)
    CGEventSetFlags(e, flags)
    CGEventPost(kCGHIDEventTap, e)


async def keys(text, *held, wait=0.25):
    """With modifiers as a person does it: they go down first and come up last."""
    flags = 0
    for name in held:
        flags |= HOLD[name][1]
        _key(HOLD[name][0], True, flags)
        await asyncio.sleep(0.02)
    for c in text:
        for down in (True, False):
            _key(CODES[c.lower()], down, flags | (kCGEventFlagMaskShift if c.isupper() else 0))
        await asyncio.sleep(0.02)
    for name in reversed(held):
        flags &= ~HOLD[name][1]
        _key(HOLD[name][0], False, flags)
    await asyncio.sleep(wait)


# ---------------------------------------------------------------- an eye


def hit(x, y) -> int:
    """The number of the window that a click there would reach, whoever it belongs to."""
    return NSWindow.windowNumberAtPoint_belowWindowWithWindowNumber_(NSMakePoint(x, NSScreen.screens()[0].frame().size.height - y), 0)


def listed(number) -> dict:
    for w in CGWindowListCopyWindowInfo(kCGWindowListOptionAll, kCGNullWindowID):
        if w["kCGWindowNumber"] == number:
            return {"layer": int(w["kCGWindowLayer"]), "bounds": {k: float(v) for k, v in w["kCGWindowBounds"].items()},
                    "on_screen": bool(w.get("kCGWindowIsOnscreen")), "owner": str(w.get("kCGWindowOwnerName"))}
    return {}


def on_screen(number) -> bool:
    return any(w["kCGWindowNumber"] == number for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID))


def middle(number) -> tuple[float, float]:
    f = listed(number)["bounds"]
    return f["X"] + f["Width"] / 2, f["Y"] + f["Height"] / 2


def front() -> int:
    """The process of the program in front. NSWorkspace would only know it if we had an event loop of AppKit."""
    asn = subprocess.run(["lsappinfo", "front"], capture_output=True, text=True, timeout=10).stdout.strip()
    said = subprocess.run(["lsappinfo", "info", "-only", "pid", asn], capture_output=True, text=True, timeout=10).stdout
    return int(re.search(r"\d+", said.partition("=")[2] or "0")[0])


def picture(name) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/usr/sbin/screencapture", "-x", str(OUT / f"{name}.png")], timeout=20)
    return f"{name}.png"


def script(*lines) -> str:
    try:
        r = subprocess.run(["/usr/bin/osascript", *(x for line in lines for x in ("-e", line))], capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        return "no answer"
    return (r.stdout + r.stderr).strip()


async def usage(pid, seconds=0) -> dict:
    """Of our process, its pages and the window server: memory, and the share of one processor in the next seconds."""
    def look() -> dict:
        out = {}
        for line in subprocess.run(["ps", "-A", "-o", "pid=,time=,rss=,comm="], capture_output=True, text=True).stdout.splitlines():
            number, used, rss, name = line.split(None, 3)
            short = name.rsplit("/", 1)[-1]
            if int(number) == pid or "com.apple.WebKit" in short or short == "WindowServer":
                minutes, rest = used.rsplit(":", 1)
                out[f"{short} {number}"] = int(minutes.split(":")[-1]) * 60 + float(rest), round(int(rss) / 1024)
        return out
    before = look()
    await asyncio.sleep(seconds)
    after = look()
    return {k: {"cpu": f"{(used - before[k][0]) / seconds:.1%}", "mb": mb} for k, (used, mb) in after.items() if k in before}


# ---------------------------------------------------------------- the two programs


class Bench:
    def __init__(self):
        self.events, self.ids, self.words, self.log = [], {}, [], []
        self.ui = Child("ui", [sys.executable, "-m", "tests.real.mac_ui_face"], on_event=lambda e, p, _d: self.events.append((e, p)), on_log=self.heard)
        self.other = None
        self.high = NSScreen.screens()[0].frame().size.height
        self.wide = NSScreen.screens()[0].frame().size.width

    def heard(self, line):
        self.log.append(line)
        print("   [ui]", line, file=sys.stderr, flush=True)

    async def start(self):
        await self.start_other()
        await self.greet()

    async def start_other(self):
        self.other = await asyncio.create_subprocess_exec(sys.executable, str(HERE.with_name("mac_other.py")), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        asyncio.create_task(self._read())
        await asyncio.sleep(3)
        await self.tell("front")
        await keys("w")                         # its very first letter takes macOS 15 longer than a check waits
        await self.until(lambda: self.last("text") == "w", 10)
        await self.tell("clear")

    async def greet(self):
        begun = time.monotonic()
        await self.ui.start()
        self.ids = dict(await self.ui.call("hello", timeout=30))
        await self.until(lambda: any(e == "ready" for e, _ in self.events), 20)
        report("it_starts", any(e == "ready" for e, _ in self.events), ready_after_s=round(time.monotonic() - begun, 2), ids=self.ids)
        self.ui.cast("language", code="en")
        self.settings()
        self.ui.cast("mic", on=False, available=True)

    def settings(self, open=False, **values):
        self.ui.cast("settings", values={**VALUES, **values}, options=OPTIONS, open=open)

    async def _read(self):
        while line := await self.other.stdout.readline():
            self.words.append(json.loads(line))

    async def tell(self, order):
        self.other.stdin.write((order + "\n").encode())
        await self.other.stdin.drain()
        await asyncio.sleep(0.3)

    async def fresh(self):
        """The other program in front, with an empty text."""
        await self.tell("front")
        await self.tell("clear")
        self.words.clear()

    async def until(self, true, seconds=3.0) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if true():
                return True
            await asyncio.sleep(0.02)
        return False

    async def full_screen(self, on):
        """The other program goes to a Space of its own, or comes back."""
        self.words = [w for w in self.words if "screen" not in w]
        await self.tell("fullscreen")
        await self.until(lambda: self.last("screen") is on, 10)
        await asyncio.sleep(1.5)

    async def snapshot(self, page, name) -> str:
        OUT.mkdir(parents=True, exist_ok=True)
        self.ui.cast("snapshot", page=page, file=str(OUT / f"{name}.png"))
        done = await self.until(lambda: self.said("snapshot"), 5)
        why = self.said("snapshot")[-1]["error"] if done else "no answer"
        self.events = [e for e in self.events if e[0] != "snapshot"]
        return f"{name}.png {why}".strip()

    def last(self, key):
        return next((w[key] for w in reversed(self.words) if key in w), None)

    def said(self, event):
        return [p for e, p in self.events if e == event]

    def beside(self):
        """A place in the other program where none of our windows lies and no Dock, also on GitHub's screens of 1024 x 768."""
        return 100, round(self.high * 0.6)

    async def bar(self, focus=False):
        """The bar, open and at rest. Returns the middle of its capsule."""
        self.events.clear()
        self.ui.cast("state", state="idle", text="", sub="")
        self.ui.cast("show", focus=focus, age=0)
        await asyncio.sleep(1.0)
        b = listed(self.ids["bar"])["bounds"]
        return b["X"] + b["Width"] / 2, b["Y"] + 32


# ---------------------------------------------------------------- the questions: the mouse


@check
async def windows_and_their_numbers(b):
    await b.bar()
    bar, glass = listed(b.ids["bar"]), listed(b.ids["overlay"])
    report("windows_and_their_numbers", bar.get("on_screen") and bar["layer"] == 25 and glass.get("layer") == 1000 and len(b.ids["others"]) == 1, bar=bar, glass=glass)


@check
async def the_shape_lets_clicks_through(b):
    x, y = await b.bar()
    f = listed(b.ids["bar"])["bounds"]
    beside = [(f["X"] + 20, y), (f["X"] + f["Width"] - 20, y), (x, f["Y"] + 300), (x, f["Y"] + f["Height"] - 5)]
    reached = []
    for px, py in beside:
        b.words.clear()
        await click(px, py, pause=0)
        reached.append(b.last("click") is not None)
    asked, capsule = [hit(*p) == b.ids["bar"] for p in beside], hit(x, y) == b.ids["bar"]
    report("the_shape_lets_clicks_through", all(reached) and (capsule or MODE) and not any(asked), went_through=reached,
           asked_it_says_ours=asked, on_the_capsule_it_says_ours=capsule)


@check
async def a_jumping_click_is_not_lost(b):
    x, y = await b.bar()
    good = 0
    b.words.clear()
    for _ in range(20):                         # the button of the microphone: each click switches it
        await move(*b.beside())
        b.events.clear()
        await click(x + 92, y, pause=0)
        good += bool(b.said("mic"))
    report("a_jumping_click_is_not_lost", None if MODE else good == 20 and b.last("click") is None, mode=MODE, hits=good, gone_to_the_other_program=b.last("click"))


@check
async def buttons_light_up_without_the_keyboard(b):
    x, y = await b.bar()
    await move(*b.beside())
    await asyncio.sleep(0.6)
    look = [await b.snapshot("bar", "hover-0")]
    await move(x + 92, y)
    await move(x + 93, y)
    await asyncio.sleep(0.6)
    look += [picture("hover-1"), await b.snapshot("bar", "hover-1-page")]
    await move(*b.beside())
    await asyncio.sleep(0.8)
    report("buttons_light_up_without_the_keyboard", None, look=[*look, await b.snapshot("bar", "hover-2-page")])


@check
async def dragging(b):
    x, y = await b.bar()
    _mouse(kCGEventMouseMoved, x - 60, y)
    _mouse(kCGEventLeftMouseDown, x - 60, y, 1)
    for i in range(40):
        _mouse(kCGEventLeftMouseDragged, x - 60 - i * 20, y)
        await asyncio.sleep(0.016)
    _mouse(kCGEventLeftMouseUp, x - 860, y, 1)
    await asyncio.sleep(0.5)
    where = listed(b.ids["bar"])["bounds"]["X"]
    report("dragging", {"key": "position", "value": "left"} in b.said("set") and where == 0, x=where, said=b.said("set"))
    b.settings(position="center")


@check
async def aside_for_the_driver(b):
    """The driver clicks as soon as it has the answer. How long after it does the window server still say the opposite? And it takes the keyboard away."""
    x, y = await b.bar()
    n, answered, late = 0, [], {True: [], False: []}

    async def aside(on):
        nonlocal n
        n += 1
        start = time.perf_counter()
        b.ui.cast("aside", n=n, on=on)
        while not any(p["n"] == n for p in b.said("aside_done")):
            await asyncio.sleep(0)
            if time.perf_counter() - start > 2:
                raise TimeoutError(f"no answer to aside on={on}")
        return time.perf_counter() - start
    for on in (True, False) * 10:
        answered.append(await aside(on))
        done = time.perf_counter()
        while (hit(x, y) == b.ids["bar"]) == on and time.perf_counter() - done < 0.3:
            pass
        late[on].append(time.perf_counter() - done)
    b.words.clear()
    await aside(True)
    await click(x, y, pause=0)
    through = b.last("click") is not None
    b.events.clear()
    await aside(False)
    await click(x + 92, y, pause=0)
    at_once = bool(b.said("mic"))               # macOS 27 may need a moment more than it says
    b.events.clear()
    await click(x + 92, y, pause=0)
    ours_again = bool(b.said("mic"))
    await b.fresh()
    await b.bar(focus=True)
    with_keys = [await aside(True), await aside(False)]
    await keys("driver")
    typed = await b.until(lambda: b.last("text") == "driver")
    ms = lambda seconds: round(max(seconds) * 1000, 1)                          # noqa: E731
    report("aside_for_the_driver", through and ours_again and ms(late[True]) < 5 and typed and with_keys[0] < 0.4, through=through, ours_again=ours_again, at_once=at_once,
           answer_ms=ms(answered), still_ours_ms=ms(late[True]), not_yet_ours_again_ms=ms(late[False]), with_the_keyboard_ms=ms(with_keys), typed=b.last("text"))


# ---------------------------------------------------------------- the keyboard


@check
async def buttons_leave_the_keyboard_alone(b):
    x, y = await b.bar()
    await b.fresh()
    b.events.clear()
    await click(x + 92, y)
    await keys("abc")
    await b.until(lambda: b.last("text") == "abc")
    report("buttons_leave_the_keyboard_alone", b.last("text") == "abc" and b.said("mic"), text=b.last("text"), from_the_bar=[e for e, _ in b.events], state=b.last("state"))


@check
async def whose_microphone_it_is(b):
    """A phone or another computer: its picture is on the button, which ends it. And words that somebody else still listens to have dots behind them."""
    from tests.real.mac_use import things
    wrong, look = [], []
    for language in ("en", "th"):
        b.ui.cast("language", code=language)
        for device in ("phone", "laptop"):
            await b.bar()
            b.ui.cast("mic", on=True, available=True, **{"from": device})
            b.ui.cast("state", state="listening", text=say(language, "listening"), sub="")
            await asyncio.sleep(0.8)
            look += [picture(f"listening-to-a-{device}-{language}"), await b.snapshot("bar", f"listening-to-a-{device}-{language}-page")]
            for _ in range(10):                 # macOS 26 says nothing about a page when it is asked for the first time
                there = {t["name"]: t for t in things(b.ui.proc.pid)}
                button, line = there.get(say(language, f"mic_off_{device}")), there.get(say(language, f"listening_{device}"))
                if button:
                    break
                await asyncio.sleep(0.3)
            if not button or not line or line["x"] + line["w"] > button["x"]:
                wrong.append([language, device, list(there)])
                continue
            b.events.clear()
            await click(button["x"] + button["w"] / 2, button["y"] + button["h"] / 2)
            if b.said("mic") != [{"on": False}]:
                wrong.append([language, device, b.events[:]])
        b.ui.cast("mic", on=True, available=True, **{"from": ""})
        b.ui.cast("transcript", text="เปิดเมลจากคุณสมชาย" if language == "th" else "Open the mail from Somchai", final=False, wait=True)
        await asyncio.sleep(0.8)
        look += [picture(f"still-listened-to-{language}"), await b.snapshot("bar", f"still-listened-to-{language}-page")]
        b.ui.cast("transcript", text="", final=True)
    b.ui.cast("language", code="en")
    b.ui.cast("mic", on=False, available=True, **{"from": ""})
    b.ui.cast("state", state="idle", text="", sub="")
    report("whose_microphone_it_is", not wrong, wrong=wrong, look=look)


@check
async def the_field_takes_the_keyboard_and_gives_it_back(b):
    await b.fresh()
    await b.bar(focus=True)
    taken = b.last("state")
    await keys("hello")
    while_open = b.last("text")
    seen, watching = [], True

    def watch():
        while watching:
            seen.append(on_screen(b.ids["bar"]))
    t = threading.Thread(target=watch)
    t.start()
    await keys("\r")
    await asyncio.sleep(0.3)
    watching = False
    t.join()
    await keys("back")
    await b.until(lambda: b.last("text") == "back")
    await b.tell("state")
    submitted, keyboard = b.said("submit"), [k["on"] for k in b.said("keyboard")]
    report("the_field_takes_the_keyboard_and_gives_it_back",
           submitted == [{"text": "hello"}] and while_open in (None, "") and b.last("text") == "back" and keyboard == [True, False] and not seen.count(False),
           submitted=submitted, other_text=b.last("text"), other_while_we_write=taken, other_after=b.last("state"), keyboard=keyboard,
           bar_missing_in=f"{seen.count(False)} of {len(seen)} looks")


@check
async def no_letter_is_lost_on_the_way(b):
    """The first letters after the keyboard has come, and after it has gone back: as soon as the ui says so, not after a rest."""
    wrong, waits = [], {True: [], False: []}
    await b.bar()
    for n in range(8):
        await b.fresh()
        b.events.clear()
        for on in (True, False):
            begun = time.perf_counter()
            if on:
                b.ui.cast("show", focus=True, age=0)
            else:
                await keys("\r", wait=0)
            await b.until(lambda: any(k["on"] is on for k in b.said("keyboard")))
            waits[on].append(round((time.perf_counter() - begun) * 1000))
            await keys("abc")
        await b.until(lambda: b.last("text") == "abc")
        if (b.said("submit"), b.last("text")) != ([{"text": "abc"}], "abc"):
            wrong.append([b.said("submit"), b.last("text")])
    report("no_letter_is_lost_on_the_way", not wrong, wrong=wrong, comes_ms=waits[True], goes_ms=waits[False])


@check
async def a_click_elsewhere_ends_the_writing(b):
    await b.fresh()
    await b.bar(focus=True)
    await keys("dra")
    b.words.clear()
    await click(*b.beside())
    await keys("x")
    await b.until(lambda: b.last("text") == "x")
    report("a_click_elsewhere_ends_the_writing", b.last("text") == "x", text=b.last("text"), state=b.last("state"))
    b.ui.cast("show", focus=True, age=0)
    await asyncio.sleep(0.5)
    await keys("ft\r")
    report("the_draft_is_still_there", b.said("submit")[-1:] == [{"text": "draft"}], submitted=b.said("submit"))


@check
async def shortcuts_for_text(b):
    """Each by itself, so that one that fails can be told from the others."""
    async def field(*steps) -> str:
        """What the field holds after these keys; "C-" stands for Cmd. Enter gives the text away."""
        await b.bar(focus=True)
        for s in steps:
            await keys(s.removeprefix("C-"), *(["cmd"] if s.startswith("C-") else []))
        await keys("\r")
        text = next((p["text"] for p in b.said("submit")), "")
        if not text:                            # leave nothing for the next one
            await keys("\x1b")
        return text
    board = NSPasteboard.generalPasteboard()
    lies_there = lambda: str(board.stringForType_(NSPasteboardTypeString))     # noqa: E731
    board.clearContents()
    board.setString_forType_("outside", NSPasteboardTypeString)
    got = {"paste from another program": await field("C-v"), "select all": await field("one", "C-a", "two")}
    got["copy"] = await field("abc", "C-a", "C-c") and lies_there()
    got["paste"] = await field("C-v")
    got["cut"] = await field("cut", "C-a", "C-x")
    got["what was cut"] = lies_there()
    got["paste it"] = await field("C-v")
    got["undo a cut"] = await field("back", "C-a", "C-x", "C-z")
    got["undo typing"] = await field("un", "C-z", "x")
    wanted = {"paste from another program": "outside", "select all": "two", "copy": "abc", "paste": "abc", "cut": "", "what was cut": "cut", "paste it": "cut",
              "undo a cut": "back", "undo typing": "x"}
    report("shortcuts_for_text", got == wanted, wrong={k: v for k, v in got.items() if v != wanted[k]})


@check
async def thai_typing(b):
    import objc
    from Foundation import NSBundle
    fn = {}
    objc.loadBundleFunctions(NSBundle.bundleWithIdentifier_("com.apple.HIToolbox"), fn, [
        ("TISCreateInputSourceList", b"@@Z"), ("TISSelectInputSource", b"i@"), ("TISEnableInputSource", b"i@"), ("TISCopyCurrentKeyboardInputSource", b"@")])
    before = fn["TISCopyCurrentKeyboardInputSource"]()
    found = fn["TISCreateInputSourceList"]({"TISPropertyInputSourceID": "com.apple.keylayout.Thai"}, True)
    fn["TISEnableInputSource"](found[0])
    try:
        await b.bar(focus=True)
        fn["TISSelectInputSource"](found[0])
        await asyncio.sleep(0.5)
        await keys("lvrg")
        look = picture("thai-typed"), await b.snapshot("bar", "thai-typed-page")
        await keys("\r")
        got = b.said("submit")
        b.events.clear()
        await keys("j", "ctrl", "cmd")          # on a Thai keyboard the J is still a J
        report("thai_typing", got == [{"text": "สอพเ"}] and len(b.said("hotkey")) == 1, submitted=got, hotkey=b.said("hotkey"), look=look)
    finally:
        fn["TISSelectInputSource"](before)


@check
async def the_shortcut_on_a_french_keyboard(b):
    """The Z is where an American keyboard has its W. (Not A and Q: Ctrl+Cmd+Q locks the screen.) The shortcut is meant by its letter, also when they change the keyboard later."""
    import objc
    from Foundation import NSBundle
    fn = {}
    objc.loadBundleFunctions(NSBundle.bundleWithIdentifier_("com.apple.HIToolbox"), fn, [
        ("TISCreateInputSourceList", b"@@Z"), ("TISSelectInputSource", b"i@"), ("TISEnableInputSource", b"i@"), ("TISCopyCurrentKeyboardInputSource", b"@")])
    before, french = fn["TISCopyCurrentKeyboardInputSource"](), fn["TISCreateInputSourceList"]({"TISPropertyInputSourceID": "com.apple.keylayout.French"}, True)[0]
    await b.fresh()
    b.settings(hotkey="ctrl+super+z")
    fn["TISEnableInputSource"](french)

    async def heard(key):
        b.events.clear()
        await keys(key, "ctrl", "cmd", wait=0.4)
        return len(b.said("hotkey"))
    try:
        await asyncio.sleep(0.5)
        american = await heard("z"), await heard("w")
        fn["TISSelectInputSource"](french)
        await asyncio.sleep(1)
        now = await heard("z"), await heard("w")
        fn["TISSelectInputSource"](before)
        await asyncio.sleep(1)
        again = await heard("z"), await heard("w")
        report("the_shortcut_on_a_french_keyboard", (american, now, again) == ((1, 0), (0, 1), (1, 0)), american=american, french=now, american_again=again)
    finally:
        fn["TISSelectInputSource"](before)
        b.settings()


# ---------------------------------------------------------------- the shortcut and the icon


@check
async def the_shortcut_that_opens_the_bar(b):
    await b.fresh()
    b.events.clear()
    begun = time.perf_counter()
    await keys("j", "ctrl", "cmd", wait=0)
    came = await b.until(lambda: b.said("hotkey"))
    ms = round((time.perf_counter() - begun) * 1000)
    await asyncio.sleep(0.5)
    once = len(b.said("hotkey"))
    b.settings(hotkey="super+space")            # Spotlight's
    refused = await b.until(lambda: any("shortcut super+space: taken" in line for line in b.log))
    b.events.clear()
    await keys("j", "ctrl", "cmd")
    stays = len(b.said("hotkey"))
    b.settings(hotkey="ctrl+super+k")
    await asyncio.sleep(0.3)
    b.events.clear()
    await keys("j", "ctrl", "cmd")
    old = len(b.said("hotkey"))
    await keys("k", "ctrl", "cmd")
    new = len(b.said("hotkey"))
    b.settings()
    await b.tell("state")
    report("the_shortcut_that_opens_the_bar", came and once == 1 and refused and stays == 1 and old == 0 and new == 1 and not b.last("text"), ms=ms, once=once,
           spotlights_is_refused=refused, the_old_one_stays=stays, a_new_one=[old, new], reached_the_program=b.last("text"), log=b.log[-2:])


@check
async def choosing_a_shortcut(b):
    """In the settings, with real keys: ours is no wish to open the bar meanwhile, and the new one works at once."""
    await b.fresh()
    b.settings(open=True)
    await asyncio.sleep(2.5)
    b.events.clear()
    look = [picture("settings-general")]
    x, y = middle(b.ids["settings"])
    f = listed(b.ids["settings"])["bounds"]
    where = [(px, py) for py in range(int(f["Y"]) + 60, int(f["Y"]) + 420, 14) for px in (f["X"] + f["Width"] - 80,)]
    for px, py in where:                        # the button with the shortcut is somewhere at the right
        await click(px, py)
        if b.said("recording"):
            break
    recording = b.said("recording")
    b.events.clear()
    await keys("j", "ctrl", "cmd")              # the present one
    same = b.said("hotkey"), b.said("set")
    await asyncio.sleep(0.6)
    b.events.clear()
    await click(px, py)
    await keys("c", "cmd")                      # programs need this one
    look.append(picture("shortcut-refused"))
    common = b.said("set")
    await keys("u", "ctrl", "cmd")
    chosen = b.said("set")
    await asyncio.sleep(0.6)
    b.events.clear()
    await keys("u", "ctrl", "cmd")
    works = b.said("hotkey")
    look.append(picture("shortcut-chosen"))
    await keys("\x1b")
    report("choosing_a_shortcut", recording == [{"on": True}] and not same[0] and not common and chosen == [{"key": "hotkey", "value": "super+ctrl+u"}]
           and len(works) == 1, recording=recording, the_present_one=same, common=common, chosen=chosen, works=works, look=look)
    b.settings()
    await b.tell("front")


@check
async def the_icon(b):
    """In the menu bar, light and dark, with its menu. The Accessibility tree says what is there."""
    await b.bar()
    pid = b.ui.proc.pid
    looks = []
    for dark in (False, True):
        script(f'tell application "System Events" to tell appearance preferences to set dark mode to {str(dark).lower()}')
        await asyncio.sleep(1.5)
        looks.append(picture(f"icon-{'dark' if dark else 'light'}"))
    script('tell application "System Events" to tell appearance preferences to set dark mode to false')
    b.events.clear()
    ask = f'tell application "System Events" to tell (first process whose unix id is {pid})'
    items = script(ask, 'click menu bar item 1 of menu bar 2', 'delay 0.5', 'get name of every menu item of menu 1 of menu bar item 1 of menu bar 2', 'end tell')
    looks.append(picture("icon-menu"))
    script(ask, 'click menu item 1 of menu 1 of menu bar item 1 of menu bar 2', 'end tell')
    opened = await b.until(lambda: b.said("wanted"))
    script(ask, 'click menu bar item 1 of menu bar 2', 'delay 0.5', 'click menu item 2 of menu 1 of menu bar item 1 of menu bar 2', 'end tell')
    settings = await b.until(lambda: b.said("open_settings"))
    report("the_icon", opened and settings, items=items, look=looks, said=[e for e, _ in b.events])


# ---------------------------------------------------------------- other Spaces


@check
async def over_a_full_screen_program(b):
    await b.fresh()
    await b.full_screen(True)
    x, y = await b.bar()
    b.ui.cast("mark", ops=[{"op": "circle", "x": x, "y": y + 300, "r": 60, "label": "over a full screen program"}])
    await asyncio.sleep(1.5)
    ok = on_screen(b.ids["bar"]) and on_screen(b.ids["overlay"]) and hit(x, y) == b.ids["bar"]
    look = picture("full-screen")
    b.ui.cast("show", focus=True, age=0)
    await asyncio.sleep(0.6)
    await keys("in full screen\r")
    await keys("z")
    typed = await b.until(lambda: b.last("text") == "z")
    b.events.clear()
    await keys("j", "ctrl", "cmd")
    hotkey = bool(b.said("hotkey"))
    b.ui.cast("unmark")
    b.settings(open=True)
    await asyncio.sleep(2)
    settings = hit(*middle(b.ids["settings"])) == b.ids["settings"]
    look = look, picture("full-screen-settings")
    await keys("\x1b")
    await asyncio.sleep(0.8)
    await keys("y")
    back = await b.until(lambda: b.last("text") == "zy")
    report("over_a_full_screen_program", ok and typed and hotkey and settings and back, look=look, seen=ok, keys_back_to_it=typed, hotkey=hotkey,
           settings_over_it=settings, and_back_to_it=back, still_full_screen=b.last("screen"), state=b.last("state"))
    await b.full_screen(False)


@check
async def on_every_space(b):
    """A second desktop: the bar is there too, and takes the keyboard there."""
    script('tell application "Mission Control" to launch')
    await asyncio.sleep(2)
    await move(b.wide / 2, 8)                   # the row of desktops opens
    await asyncio.sleep(1)
    for y in (20, 72, 100):                     # and at its right end is the +: closed, open, and open on macOS 27
        await click(b.wide - 30, y)
    await asyncio.sleep(1)
    look = [picture("mission-control")]
    await keys("\x1b")
    await asyncio.sleep(1.5)
    x, y = await b.bar()
    here = on_screen(b.ids["bar"])
    subprocess.run(["osascript", "-e", 'tell application "System Events" to key code 124 using control down'], timeout=20)
    await asyncio.sleep(2)
    other = not any("Other program" == w.get("kCGWindowName") for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID))
    there = on_screen(b.ids["bar"]) and hit(x, y) == b.ids["bar"]
    look.append(picture("second-space"))
    b.events.clear()
    b.ui.cast("show", focus=True, age=0)
    await asyncio.sleep(0.6)
    await keys("on the second\r")
    submitted = b.said("submit")
    still = not any("Other program" == w.get("kCGWindowName") for w in CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID))
    b.settings(open=True)
    await asyncio.sleep(1.5)
    settings = on_screen(b.ids["settings"])
    look.append(picture("second-space-settings"))
    await keys("\x1b")
    subprocess.run(["osascript", "-e", 'tell application "System Events" to key code 123 using control down'], timeout=20)
    await asyncio.sleep(2)
    report("on_every_space", (here and there and submitted == [{"text": "on the second"}] and settings and still) if other else None, went_to_another=other,
           bar_there=there, submitted=submitted, stayed_there=still, settings_there=settings, look=look)
    await b.tell("front")


def second_display(wide: int, high: int):
    """A display that is not there, with two pixels for each point. Private classes of CoreGraphics; the display lives as long as what this returns."""
    import ctypes

    import objc
    from Foundation import NSMakeSize
    named = lambda name: objc.lookUpClass(name).alloc()                         # noqa: E731
    d = named("CGVirtualDisplayDescriptor").init()
    d.setQueue_(objc.objc_object(c_void_p=ctypes.addressof(ctypes.c_char.in_dll(ctypes.CDLL(None), "_dispatch_main_q"))))
    d.setName_("Second")
    d.setMaxPixelsWide_(2 * wide)
    d.setMaxPixelsHigh_(2 * high)
    d.setSizeInMillimeters_(NSMakeSize(290, 180))          # so small that macOS gives it two pixels for each point
    d.setProductID_(0x1234)
    d.setVendorID_(0x3456)
    d.setSerialNum_(1)
    display, how = named("CGVirtualDisplay").initWithDescriptor_(d), named("CGVirtualDisplaySettings").init()
    how.setHiDPI_(1)
    how.setModes_([named("CGVirtualDisplayMode").initWithWidth_height_refreshRate_(wide, high, 60)])
    return display if display.applySettings_(how) else None


@check
async def a_second_display_with_another_scale(b):
    """Two pixels for each point, as on every Mac that people have. The bar and the drawings go there, and come back when it is unplugged."""
    from Quartz import CGDisplayBounds, CGGetActiveDisplayList
    try:
        display = second_display(1280, 800)
    except Exception as e:
        return report("a_second_display_with_another_scale", None, why=f"this Mac cannot pretend one: {e!r}")
    found = lambda: [n for n in CGGetActiveDisplayList(8, None, None)[1]]       # noqa: E731
    if display is None or not await b.until(lambda: len(found()) == 2, 5):
        return report("a_second_display_with_another_scale", None, why="this Mac cannot pretend one", displays=len(found()))
    await asyncio.sleep(2)
    id_ = display.displayID()
    r = CGDisplayBounds(id_)
    x, y, w, h = r.origin.x, r.origin.y, r.size.width, r.size.height
    await b.bar()
    b.events.clear()
    b.ui.cast("screen", id=id_, x=x, y=y, w=w, h=h, scale=2)
    await asyncio.sleep(1.5)
    f = listed(b.ids["bar"])["bounds"]
    cx, cy = f["X"] + f["Width"] / 2, f["Y"] + 32
    told = b.said("scale")
    beside = [hit(*p) == b.ids["bar"] for p in ((f["X"] + 20, cy), (f["X"] + f["Width"] - 20, cy), (cx, f["Y"] + 60), (cx, f["Y"] + 300))]
    edges = [hit(*p) == b.ids["bar"] for p in ((cx - 140, cy), (cx + 140, cy), (cx, cy - 18), (cx, cy + 18))]
    good = 0
    for _ in range(6):
        b.events.clear()
        await move(*b.beside())
        await click(cx + 92, cy, pause=0)
        good += bool(b.said("mic"))
    b.ui.cast("mark", ops=[{"op": "circle", "x": 600, "y": 500, "r": 60, "label": "จอที่สอง"}])
    await asyncio.sleep(1.2)
    g = listed(b.ids["overlay"])["bounds"]
    OUT.mkdir(parents=True, exist_ok=True)
    subprocess.run(["/usr/sbin/screencapture", "-x", "-D", "2", str(OUT / "second-display.png")], timeout=20)
    look = ["second-display.png", picture("first-display-meanwhile")]
    b.ui.cast("unmark")
    b.settings(open=True)
    await asyncio.sleep(1.5)
    p = middle(b.ids["settings"])
    settings = x <= p[0] < x + w and y <= p[1] < y + h
    await keys("\x1b")
    b.settings()
    await asyncio.sleep(0.5)
    b.events.clear()
    del display
    await b.until(lambda: len(found()) == 1, 5)
    await asyncio.sleep(1.5)
    after = listed(b.ids["bar"])["bounds"]
    home = after["X"] == 220 and after["Y"] < 60
    await click(after["X"] + after["Width"] / 2 + 92, after["Y"] + 32)
    report("a_second_display_with_another_scale", told == [{"scale": 2}] and x <= f["X"] < x + w and not any(beside) and all(edges) and good == 6 and settings and home and b.said("mic")
           and (g["X"], g["Y"], g["Width"], g["Height"]) == (x, y, w, h), told=told, display=[x, y, w, h], bar=f, glass=g, beside_it_says_ours=beside,
           on_it_it_says_ours=edges, clicks=good, settings_there=settings, unplugged_and_home=home, bar_after=after, displays_after=len(found()), look=look, log=b.log[-3:])


# ---------------------------------------------------------------- the drawings


@check
async def the_glass(b):
    await b.bar()
    b.ui.cast("mark", ops=[{"op": "circle", "x": 60, "y": 12, "r": 24, "label": "เมนูบาร์ (menu bar)"},
                           {"op": "box", "x": b.wide / 2 - 200, "y": b.high - 60, "w": 400, "h": 50, "label": "Dock"},
                           {"op": "arrow", "x": 300, "y": 500, "x2": 420, "y2": 600, "label": "คลิกตรงนี้ที่ปุ่มนี้"}])
    await asyncio.sleep(1.2)
    b.words.clear()
    await click(*b.beside(), pause=0)
    through = b.last("click") is not None
    look = [picture("glass"), await b.snapshot("draw", "glass-page")]
    asyncio.get_running_loop().call_later(0.8, picture, "glass-menu")
    b.ui.cast("mark", ops=[{"op": "circle", "x": b.wide / 2, "y": b.high / 2 + 60, "r": 40, "label": "over a menu"}])
    await b.tell("menu")
    await asyncio.sleep(3)
    report("the_glass", through and hit(*b.beside()) != b.ids["overlay"], look=[*look, "glass-menu.png"])
    b.ui.cast("unmark")
    await asyncio.sleep(0.5)
    report("the_glass_leaves", not on_screen(b.ids["overlay"]))


@check
async def the_small_x(b):
    """The only place where the glass takes the mouse. It is looked for by asking the window server about many points."""
    await b.bar()
    glass, before = b.ids["overlay"], len(b.log)
    b.ui.cast("mark", ops=[{"op": "circle", "x": 700, "y": 500, "r": 60, "label": "take me away"}])
    await asyncio.sleep(1.2)
    spots = [(x, y) for x in range(560, 1000, 4) for y in range(380, 640, 4) if hit(x, y) == glass]
    look = [picture("the-small-x")]
    if spots:
        at = [sum(all_) / len(spots) for all_ in zip(*spots)]
        await move(*at)
        await asyncio.sleep(0.3)
        look.append(await b.snapshot("draw", "the-small-x-hover-page"))
        await click(*at)
    gone = await b.until(lambda: not on_screen(glass), 2)
    report("the_small_x", spots and gone, points_that_are_ours=len(spots), gone=gone, look=look, log=b.log[before:])
    b.ui.cast("unmark")


@check
async def the_arrowhead(b):
    """With movement and without: it follows the pointer. What it costs is measured on the way."""
    await b.bar()
    report("animations", None, reduce_motion=bool(NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()))
    b.ui.cast("state", state="acting", text="Working", sub="1")
    look, costs = [], asyncio.create_task(usage(b.ui.proc.pid, 3))
    for i in range(240):
        px, py = 300 + 300 * ((i // 30) % 2), 300 + (i % 30) * 10
        if i % 30 == 0:
            b.ui.cast("pointer", x=px, y=py + 290, kind="click", label="")
        _mouse(kCGEventMouseMoved, px, py)
        if i in (75, 89):
            look.append(picture(f"arrowhead-{i}"))
        await asyncio.sleep(0.016)
    moving = await costs
    b.ui.cast("state", state="idle", text="", sub="")
    await asyncio.sleep(1)
    report("the_arrowhead", not on_screen(b.ids["overlay"]), look=look, arrowhead_flying=moving)


@check
async def cards_and_words(b):
    """Pictures of the bar in its states, in both languages: somebody has to look at the letters."""
    look = []
    for code in ("th", "en"):
        b.ui.cast("language", code=code)
        b.ui.cast("mic", on=True, available=True)
        await b.bar()
        b.ui.cast("state", state="listening", text="", sub="")
        b.ui.cast("transcript", text="เปิดโปรแกรมตารางแล้วสรุปยอดขายที่นี่ให้หน่อย" if code == "th" else "open the spreadsheet and sum it up", final=False)
        b.ui.cast("level", v=0.6)
        await asyncio.sleep(0.5)
        look += [picture(f"listening-{code}"), await b.snapshot("bar", f"listening-{code}-page")]
        b.ui.cast("mic", on=False, available=True)
        b.ui.cast("state", state="confirm", text="", sub="")
        b.ui.cast("confirm", id="1", title="ส่งอีเมลนี้เลยไหม" if code == "th" else "Send this mail?", detail="ถึง somchai@example.com\nเรื่อง ใบเสนอราคา", kind="send",
                  yes="ส่ง" if code == "th" else "Send", no="ไม่" if code == "th" else "No")
        await asyncio.sleep(0.8)
        look += [picture(f"card-{code}"), await b.snapshot("bar", f"card-{code}-page")]
        b.ui.cast("close_card", id="1")
        b.ui.cast("state", state="error", text="ต่ออินเทอร์เน็ตไม่ได้ ตรวจ Wi-Fi แล้วลองใหม่" if code == "th" else "No internet", sub="")
        await asyncio.sleep(0.5)
        look.append(await b.snapshot("bar", f"error-{code}-page"))
    b.ui.cast("theme", background="#FFFFFF", text="#1B1B1F", accent="#0A66C2")
    await b.bar()
    await asyncio.sleep(0.5)
    look += [picture("paper"), await b.snapshot("bar", "paper-page")]
    b.ui.cast("theme", background="", text="", accent="")
    report("cards_and_words", None, look=look)


# ---------------------------------------------------------------- the settings


@check
async def the_settings(b):
    """Opened from the bar, twice. When they close, the program before them has to have the keys."""
    seen = []
    for n, code in enumerate(("en", "th")):
        await b.fresh()
        await b.bar()
        b.settings(open=True, language=code)
        in_front = await b.until(lambda: front() == b.ui.proc.pid and hit(*middle(b.ids["settings"])) == b.ids["settings"])
        await asyncio.sleep(1.5)
        look = [picture(f"settings-{code}"), await b.snapshot("settings", f"settings-{code}-page")]
        await keys(*(["\x1b"] if n == 0 else ["w", "cmd"]))         # Esc closes them, if they have the keyboard; and so does Cmd+W
        closed = await b.until(lambda: not on_screen(b.ids["settings"]))
        before = await b.until(lambda: front() == b.other.pid)
        await asyncio.sleep(0.3)
        await keys("k")
        typed = await b.until(lambda: b.last("text") == "k")
        await b.tell("state")
        seen.append({"in_front": in_front, "closed_with_keys": closed, "program_before_is_in_front": before, "keys_go_there": typed, "look": look, "other": b.last("state")})
    b.settings()
    report("the_settings", all(v for s in seen for k, v in s.items() if k not in ("look", "other")), seen=seen, log=b.log[-5:])


@check
async def tab_reaches_the_buttons(b):
    await b.fresh()
    b.settings(open=True)
    await asyncio.sleep(2)
    await keys("\t\t\t")                       # general, how it works, voice
    look = [await b.snapshot("settings", "tab-page")]
    await keys("\r")
    await asyncio.sleep(0.5)
    look.append(await b.snapshot("settings", "tab-enter-page"))
    await keys("\x1b")
    report("tab_reaches_the_buttons", (OUT / "tab-page.png").read_bytes() != (OUT / "tab-enter-page.png").read_bytes(), look=look)


@check
async def the_bar_beside_the_settings(b):
    """Both of our windows: the keys go from the settings to the bar and back, and not to the other program."""
    await b.fresh()
    b.settings(open=True)
    await asyncio.sleep(2)
    await b.bar(focus=True)
    await keys("beside\r")
    submitted = b.said("submit")
    await asyncio.sleep(0.5)
    still = front() == b.ui.proc.pid
    await keys("\x1b")                          # and now they are closed with this
    closed = await b.until(lambda: not on_screen(b.ids["settings"]))
    report("the_bar_beside_the_settings", submitted == [{"text": "beside"}] and still and closed and not b.last("text"), submitted=submitted, settings_in_front=still,
           closed=closed, reached_the_program=b.last("text"))


@check
async def the_settings_beside_the_start(b):
    """Two ordinary windows of ours. The keys go from the settings to the bar and back to them, whichever window was made last. A window that nobody sees
    takes nothing away when it is told to go, and when one of the two goes, the other one has the keys, and only after the last the other program."""
    page = {"step": "report", "n": 0, "of": 0, "language": "en", "title": "A page", "lines": ["One line"], "steps": [], "note": "", "main": None, "other": None}
    start = lambda open: (b.ui.cast("welcome", **page), b.ui.cast("welcome_window", open=open, aside=False))         # noqa: E731
    await b.fresh()
    b.settings(open=True)
    await asyncio.sleep(2)
    await b.bar(focus=True)
    await keys("beside")
    start(False)                                # it is not there anyway
    await keys("s\r")
    submitted = b.said("submit")
    await asyncio.sleep(0.6)
    still = front() == b.ui.proc.pid
    start(True)
    both = await b.until(lambda: on_screen(b.ids["start"]) and on_screen(b.ids["settings"]))
    await asyncio.sleep(1.5)
    look = [picture("two-windows")]
    start(False)
    gone = await b.until(lambda: not on_screen(b.ids["start"]))
    await asyncio.sleep(0.5)
    left = front() == b.ui.proc.pid
    await keys("\x1b")                          # the settings have the keys again: this closes them
    closed = await b.until(lambda: not on_screen(b.ids["settings"]))
    before = await b.until(lambda: front() == b.other.pid)
    await keys("k")
    typed = await b.until(lambda: b.last("text") == "k")
    report("the_settings_beside_the_start", submitted == [{"text": "besides"}] and still and both and gone and left and closed and before and typed,
           submitted=submitted, settings_in_front=still, both=both, start_gone=gone, settings_left_in_front=left, closed_with_esc=closed,
           program_before_is_in_front=before, keys_go_there=typed, text=b.last("text"), look=look, log=b.log[-4:])
    if not closed:
        await click(*[int(v) for v in b.beside()])
        b.settings()


# ---------------------------------------------------------------- trouble, costs, the end


@check
async def a_page_that_dies(b):
    x, y = await b.bar()
    pids = [int(p) for p in subprocess.run(["pgrep", "-f", "com.apple.WebKit.WebContent"], capture_output=True, text=True).stdout.split()]
    for p in pids:
        try:
            os.kill(p, 9)
        except (ProcessLookupError, PermissionError):
            pass
    await asyncio.sleep(3)
    b.events.clear()
    await click(x + 92, y)
    report("a_page_that_dies", hit(x, y) == b.ids["bar"] and b.ui.alive and b.said("mic"), killed=len(pids), look=[picture("after-crash"), await b.snapshot("bar", "after-crash-page")])


@check
async def what_it_costs(b):
    """At rest nothing. The window server has other customers, so what it takes without us is asked at the end, see main."""
    await b.bar()
    await move(*b.beside())
    b.ui.cast("hide")
    await asyncio.sleep(3)
    hidden = await usage(b.ui.proc.pid, 8)
    await b.bar()
    await asyncio.sleep(3)
    report("what_it_costs", None, hidden=hidden, at_rest=await usage(b.ui.proc.pid, 8))


@check
async def quit_from_outside(b):
    """The last one, because the face leaves 3 s later when nobody else ends it. At the end of a session macOS sends a quit event. The face has to hand it on, and an
    answer like "cancel" would stop the whole logout, which only a person who logs out can see."""
    b.events.clear()
    NSRunningApplication.runningApplicationWithProcessIdentifier_(b.ui.proc.pid).terminate()
    said = await b.until(lambda: bool(b.said("quit")), 3)
    alive = b.ui.alive
    begun = time.monotonic()
    await b.ui.stop()
    report("quit_from_outside", said and alive and not b.ui.alive, said=[e for e, _ in b.events], ended_after_s=round(time.monotonic() - begun, 2))


async def main() -> int:
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    report("this_mac", None, system=platform.mac_ver()[0], python=platform.python_version(), shape=MODE)
    os.environ.setdefault("KHUBIN_HOME", tempfile.mkdtemp(prefix="khubin-"))
    b = Bench()
    await b.start()
    for f in CHECKS:
        if ONLY and f.__name__ not in ONLY:
            continue
        print(f"--- {f.__name__}", file=sys.stderr, flush=True)
        try:
            await asyncio.wait_for(f(b), 90)
        except Exception:
            report(f.__name__, False, error=traceback.format_exc()[-1500:])
        if not b.ui.alive and f is not CHECKS[-1]:
            report("the_face_is_alive", False, after=f.__name__)
            await b.greet()
    await b.ui.stop()
    if not ONLY:
        report("without_us", None, usage=await usage(0, 8))
    b.other.stdin.close()
    report("all", not FAILED, failed=FAILED[:])
    return bool(FAILED)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
