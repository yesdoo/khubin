"""The first run on a real Mac: tries what the dossier could not find out, and prints one JSON line for each experiment.

    python probe.py [names of experiments]        (nothing: all of them)

It moves the mouse, clicks and types, mostly into a window of its own, so nobody should work on that Mac meanwhile. `ok` is true, false or
null (nothing to judge, only something to read). It never prints what is on the screen, in the clipboard or in the session of the person.
"""
from __future__ import annotations

import ctypes as C
import json
import os
import platform
import statistics
import subprocess
import sys
import threading
import time
import traceback
from contextlib import nullcontext
from pathlib import Path

import Quartz as Q

from tandem.driver.mac import carbon, hotkey, keyboard, keymap, mainloop, mouse, paste, quartz, rights, session, watch
from tandem.driver.stop import Refused, Stop

HERE = Path(__file__).resolve().parent
SAMPLE = "สวัสดีครับ น้ำผึ้ง ๑๒๓ — “quoted” 日本語 한국어 👨‍👩‍👧‍👦👍🏽🇹🇭 é\tTab\nsecond line."
F20, HARMLESS = keymap.NAMED["F20"], 31                 # a key that no keyboard has any more, and a button that no mouse has
TESTS: list = []


def test(function):
    TESTS.append(function)
    return function


def out(name: str, ok: bool | None, **more) -> None:
    print(json.dumps({"test": name, "ok": ok, **more}, ensure_ascii=False, default=str), flush=True)


class Window:
    """window.py, which says what arrives in a program."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        self._new = threading.Condition()
        self.process = subprocess.Popen([sys.executable, str(HERE / "window.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()
        self.info = self.wait("ready", 15)

    def _read(self) -> None:
        for line in self.process.stdout:
            with self._new:
                self.events.append(json.loads(line))
                self._new.notify_all()

    def wait(self, name: str, seconds: float = 2.0) -> dict:
        with self._new:
            if not self._new.wait_for(lambda: any(e["event"] == name for e in self.events), seconds):
                raise TimeoutError(f"the window never said {name}")
            i = next(i for i, e in enumerate(self.events) if e["event"] == name)
            return self.events.pop(i)

    def ask(self, word: str) -> dict:
        self.process.stdin.write(word + "\n")
        self.process.stdin.flush()
        did = self.wait("did")
        if word == "read":
            self.info = self.wait("ready")
        return did

    def take(self, seconds: float = 0.3) -> list[dict]:
        time.sleep(seconds)
        with self._new:
            taken, self.events = self.events, []
        return taken

    def middle(self, part: str) -> tuple[float, float]:
        x, y, w, h = self.info[part]
        return round(x + w / 2), round(y + h / 2)


class Rig:
    def __init__(self) -> None:
        self.told: list[tuple] = []
        self.stop, self.echo = Stop(), quartz.Echo()
        self.stop.newer(1)
        self.hands = quartz.Hands(self.echo)
        self.watcher = watch.Watcher(self.echo, self.stop, lambda e, **p: self.told.append((time.monotonic(), e, p)), lambda x, y: False, lambda: False)
        self.layout = keymap.Layout(lambda: mainloop.on_main(lambda: carbon.translate_layout(keymap.STATES, keymap.TYPING)))
        self.keyboard = keyboard.Keyboard(self.hands, self.stop, self.layout, lambda: self.watcher.modifier_at, lambda: False)
        self.mouse = mouse.Mouse(self.hands, self.stop, self.keyboard, self)
        self.watcher.start()
        self.watcher.ready.wait(5)
        self._window: Window | None = None

    def aside(self, x, y): return nullcontext()
    def bring_forward(self, x, y): pass

    @property
    def window(self) -> Window:
        if not self._window:
            self._window = Window()
            self.click("pad")                           # it may have come up without being the program in front
            time.sleep(0.5)
            self._window.ask("read")
        return self._window

    def click(self, part: str) -> None:
        self.mouse.click(*self.window.middle(part), "left", 1, [], "fast", 1)


def listen(where: int, how: int, kinds, seconds: float, act) -> tuple[bool, list[tuple[int, object]]]:
    """A tap of its own for one experiment: was it made, and what did it see while `act` ran."""
    seen, made, over = [], threading.Event(), threading.Event()
    box: dict = {}

    def run() -> None:
        tap = Q.CGEventTapCreate(where, Q.kCGHeadInsertEventTap, how, sum(1 << k for k in kinds), lambda p, k, e, r: (seen.append((k, Q.CGEventCreateCopy(e) if k < 64 else None, time.monotonic())), e)[1], None)
        box["tap"] = tap
        if tap is not None:
            Q.CFRunLoopAddSource(Q.CFRunLoopGetCurrent(), Q.CFMachPortCreateRunLoopSource(None, tap, 0), Q.kCFRunLoopCommonModes)
        made.set()
        while tap is not None and not over.is_set():
            Q.CFRunLoopRunInMode(Q.kCFRunLoopDefaultMode, 0.05, False)
        if tap is not None:
            Q.CFMachPortInvalidate(tap)

    t = threading.Thread(target=run)
    t.start()
    made.wait(3)
    act()
    time.sleep(seconds)
    over.set()
    t.join(3)
    return box["tap"] is not None, seen


def field(e, name: str) -> int:
    return Q.CGEventGetIntegerValueField(e, getattr(Q, name))


# ------------------------------------------------------------------ 1 to 7: rights, taps, marks, hidden keys


@test
def rights_(rig: Rig) -> None:
    kit = C.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
    works = rights.works(rig.hands)
    out("rights", works, python=platform.python_version(), machine=platform.machine(), system=platform.mac_ver()[0], says={k: v for k, v in rights.state().items()},
        hid_post=kit.IOHIDCheckAccess(0), hid_listen=kit.IOHIDCheckAccess(1), really_works=works, note="hid: 0 granted, 1 denied, 2 unknown")


@test
def taps(rig: Rig) -> None:
    places = {"hid": Q.kCGHIDEventTap, "session": Q.kCGSessionEventTap, "annotated": Q.kCGAnnotatedSessionEventTap}
    kinds = (Q.kCGEventOtherMouseUp, Q.kCGEventKeyUp)
    for name, where in places.items():
        for how, option in (("listens", Q.kCGEventTapOptionListenOnly), ("may change", Q.kCGEventTapOptionDefault)):
            def act() -> None:
                rig.hands.mouse(Q.kCGEventOtherMouseUp, quartz.pointer(), HARMLESS)
                rig.hands.key(F20, False, 0)
            made, seen = listen(where, option, kinds, 0.3, act)
            out(f"tap {name}, {how}", None, made=made, saw_mouse=any(k == Q.kCGEventOtherMouseUp for k, *_ in seen), saw_key=any(k == Q.kCGEventKeyUp for k, *_ in seen),
                target_pid=[field(e, "kCGEventTargetUnixProcessID") for _, e, _ in seen if e is not None])


@test
def marks(rig: Rig) -> None:
    """Which source and which place write what on an event, and which of them count as hardware."""
    states = {"none": None, "combined": Q.kCGEventSourceStateCombinedSessionState, "hid": Q.kCGEventSourceStateHIDSystemState, "private": Q.kCGEventSourceStatePrivate}
    for place, where in (("session", Q.kCGSessionEventTap), ("hid", Q.kCGHIDEventTap)):
        for name, state in states.items():
            source = None if state is None else Q.CGEventSourceCreate(state)
            before = quartz.hardware_count(Q.kCGEventKeyDown)

            def act() -> None:
                for down in (True, False):
                    Q.CGEventPost(where, Q.CGEventCreateKeyboardEvent(source, F20, down))
            _, seen = listen(Q.kCGSessionEventTap, Q.kCGEventTapOptionListenOnly, (Q.kCGEventKeyDown,), 0.3, act)
            e = next((e for _, e, _ in seen if field(e, "kCGKeyboardEventKeycode") == F20), None)
            counted = quartz.hardware_count(Q.kCGEventKeyDown) - before
            out(f"mark: source {name}, posted into {place}", None if e is None else field(e, "kCGEventSourceUnixProcessID") == os.getpid(), seen=e is not None,
                pid_is_ours=e is not None and field(e, "kCGEventSourceUnixProcessID") == os.getpid(), state=e and field(e, "kCGEventSourceStateID"),
                flags=e and hex(Q.CGEventGetFlags(e)), counted_as_hardware=counted)
    e = Q.CGEventCreateMouseEvent(None, Q.kCGEventLeftMouseDown, (1, 1), 0)
    out("new event without a number", None, number=field(e, "kCGMouseEventNumber"), clicks=field(e, "kCGMouseEventClickState"), pressure=Q.CGEventGetDoubleValueField(e, Q.kCGMouseEventPressure))


@test
def latency(rig: Rig) -> None:
    """How long until our own events come back through the watcher, also while Python is busy with something else."""
    def measure() -> dict:
        times = []
        for _ in range(100):
            t = time.perf_counter()
            rig.hands.mouse(Q.kCGEventOtherMouseUp, quartz.pointer(), HARMLESS)
            if rig.echo.wait("button", 0.5):
                times.append((time.perf_counter() - t) * 1000)
            time.sleep(0.005)
        times.sort()
        return {"came_back": len(times), **({"half_ms": round(statistics.median(times), 2), "p95_ms": round(times[int(len(times) * 0.95)], 2), "worst_ms": round(times[-1], 2)} if times else {})}
    quiet, over = measure(), threading.Event()

    def burn() -> None:
        while not over.is_set():
            sum(range(20000))
    for _ in range(3):
        threading.Thread(target=burn, daemon=True).start()
    busy = measure()
    over.set()
    out("latency", quiet["came_back"] == 100 and busy.get("p95_ms", 999) < 50, quiet=quiet, busy=busy)


@test
def person(rig: Rig) -> None:
    """Another program moves the mouse and clicks, as a remote desktop does: is it noticed as the person?"""
    code = ("import Quartz as Q, time, sys\n"
            "p = Q.CGEventGetLocation(Q.CGEventCreate(None))\n"
            "for i in range(8):\n    Q.CGEventPost(0, Q.CGEventCreateMouseEvent(None, 5, (p.x + 6 * i, p.y), 0)); time.sleep(0.01)\n")
    del rig.told[:]
    rig.watcher.arm(True)
    began = time.monotonic()
    subprocess.run([sys.executable, "-c", code], check=True, timeout=20)
    time.sleep(0.3)
    out("somebody on a remote desktop", bool(rig.told) and rig.told[0][1] == "takeover", told=[(round(t - began, 3), e, p) for t, e, p in rig.told[:3]])
    rig.watcher.arm(False)
    rig.stop._person = -1       # forgotten: all other experiments belong to generation 1


@test
def hidden(rig: Rig) -> None:
    """Secure event input: which signs of a key remain? The posted key stands for the person's; real ones need a real keyboard (see the dossier)."""
    before = [quartz.hardware_count(k) for k in (Q.kCGEventKeyDown, Q.kCGEventFlagsChanged)]
    mainloop.on_main(carbon.lib().EnableSecureEventInput)
    try:
        def act() -> None:
            for where in (Q.kCGSessionEventTap, Q.kCGHIDEventTap):
                for down in (True, False):
                    Q.CGEventPost(where, Q.CGEventCreateKeyboardEvent(None, F20, down))
            for down, flags in ((True, Q.kCGEventFlagMaskShift), (False, 0)):
                rig.hands.key(0x38, down, flags)
            rig.hands.mouse(Q.kCGEventOtherMouseUp, quartz.pointer(), HARMLESS)
        _, seen = listen(Q.kCGSessionEventTap, Q.kCGEventTapOptionListenOnly, (*watch.KEYS, Q.kCGEventOtherMouseUp), 0.4, act)
        d = Q.CGSessionCopyCurrentDictionary() or {}
        out("hidden keys", None, told=carbon.secure_input(), saw_keys=sum(k == Q.kCGEventKeyDown for k, *_ in seen), saw_modifiers=sum(k == Q.kCGEventFlagsChanged for k, *_ in seen),
            saw_mouse=any(k == Q.kCGEventOtherMouseUp for k, *_ in seen), counters_went_up=[quartz.hardware_count(k) - b for k, b in zip((Q.kCGEventKeyDown, Q.kCGEventFlagsChanged), before)],
            holder_is_us=d.get("kCGSSessionSecureInputPID") == os.getpid())
    finally:
        mainloop.on_main(carbon.lib().DisableSecureEventInput)
    out("hidden keys are over", not carbon.secure_input())


# ------------------------------------------------------------------ 8 to 13: mouse


@test
def arrival(rig: Rig) -> None:
    times = []
    for i in range(30):
        x, y = 300 + 20 * (i % 7), 400 + 15 * (i % 5)
        t = time.perf_counter()
        rig.hands.mouse(Q.kCGEventMouseMoved, (x, y))
        while time.perf_counter() - t < 0.2:
            p = quartz.pointer()
            if abs(p[0] - x) < 1 and abs(p[1] - y) < 1:
                times.append((time.perf_counter() - t) * 1000)
                break
        time.sleep(0.01)
    out("the pointer arrives", len(times) == 30, times=len(times), half_ms=round(statistics.median(times), 2) if times else None, worst_ms=round(max(times), 2) if times else None)


@test
def clicks(rig: Rig) -> None:
    w = rig.window
    out("window", w.info["key"] and w.info["active"], **{k: w.info[k] for k in ("key", "active", "window")})
    for name, button, times, mods in (("click", "left", 1, []), ("double", "left", 2, []), ("triple", "left", 3, []), ("right", "right", 1, []), ("middle", "middle", 1, []), ("cmd+click", "left", 1, ["Super_L"])):
        time.sleep(0.7)
        w.take(0)
        rig.mouse.click(*w.middle("pad"), button, times, mods, "normal", 1)
        got = [e for e in w.take() if e["event"] != "flags"]
        downs = [e for e in got if e["event"].endswith("down")]
        out(name, len(got) == 2 * times and [e["clicks"] for e in downs] == list(range(1, times + 1)) and len({e["number"] for e in downs}) == times, got=got)


@test
def drags(rig: Rig) -> None:
    """Does a window follow its title bar? With and without the numbers and distances that macOS 27 is said to want."""
    w = rig.window
    x, y = w.middle("pad")
    w.take(0)
    rig.mouse.drag(x - 100, y, x + 100, y + 40, "normal", 1, lambda: lambda seconds: None)
    got = [e for e in w.take() if e["event"] == "dragged"]
    out("drag inside a window", len(got) > 3 and abs(sum(e["dx"] for e in got) - 200) < 15, events=len(got), dx=sum(e["dx"] for e in got), dy=sum(e["dy"] for e in got))
    real = rig.hands.mouse

    def without(what: str):
        def post(kind, at, button=0, number=0, clicks=0, way=(0, 0)):
            if what == "numbers": number = 0
            if what == "other numbers" and kind in quartz.MOVES: number = 0
            if what == "distances": way = (0, 0)
            real(kind, at, button, number, clicks, way)
        return post
    for what in ("nothing", "numbers", "other numbers", "distances"):
        w.ask("read")
        x, y, width, _ = w.info["window"]
        rig.hands.mouse = without(what)
        try:
            rig.mouse.drag(x + width / 2, y + 12, x + width / 2 + 60, y + 52, "normal", 1, lambda: lambda seconds: None)
        finally:
            rig.hands.mouse = real
        time.sleep(0.5)
        w.ask("read")
        x2, y2, *_ = w.info["window"]
        out(f"drag a window, without {what}", abs(x2 - x - 60) < 12 and abs(y2 - y - 40) < 12 if what == "nothing" else None, moved=[x2 - x, y2 - y])


@test
def wheel(rig: Rig) -> None:
    w = rig.window
    natural = subprocess.run(["defaults", "read", "-g", "com.apple.swipescrolldirection"], capture_output=True, text=True).stdout.strip() or "not set (on)"
    rig.mouse.go(*w.middle("pad"), "fast", 1)
    for direction in ("down", "up", "left", "right"):
        w.take(0.2)
        rig.mouse.scroll(direction, 2, "normal", 1)
        got = [e for e in w.take(0.6) if e["event"] == "wheel"]
        dx, dy = sum(e["dx"] for e in got), sum(e["dy"] for e in got)
        out(f"wheel {direction}", {"down": dy < 0, "up": dy > 0, "right": dx < 0, "left": dx > 0}[direction], natural=natural, dx=dx, dy=dy, got=got[:3])
    w.take(0)
    Q.CGEventPost(quartz.WHERE, Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 1, -3))
    out("wheel, 3 lines", None, got=[e for e in w.take(0.6) if e["event"] == "wheel"])


# ------------------------------------------------------------------ 14 to 22: keyboard


@test
def text(rig: Rig) -> None:
    w = rig.window
    for speed in ("slow", "normal", "fast"):
        rig.click("text")
        w.ask("clear")
        t = time.monotonic()
        rig.keyboard.type(SAMPLE, speed, 1, lambda: None)
        took = time.monotonic() - t
        time.sleep(0.4)
        got = w.ask("read")["content"]
        out(f"text, {speed}", got == SAMPLE, seconds=round(took, 2), **({} if got == SAMPLE else {"got": got}))
    w.ask("clear")
    long = "The quick brown fox. ก็ได้ " * 80
    t = time.monotonic()
    rig.keyboard.type(long, "fast", 1, lambda: None)
    took = time.monotonic() - t
    time.sleep(1)
    got = w.ask("read")["content"]
    out("long text, fast", got == long, characters=len(long), seconds=round(took, 2), arrived=len(got))


@test
def units(rig: Rig) -> None:
    """How many UTF-16 units does one stroke carry, and what do new lines inside do?"""
    w = rig.window
    rig.click("text")
    found = {}
    for n in (1, 16, 20, 21, 32, 64):
        w.ask("clear")
        rig.hands.text(("0123456789" * 7)[:n])
        time.sleep(0.2)
        found[n] = len(w.ask("read")["content"])
    raw = {}
    for name, piece in (("a new line first", "\nab"), ("a new line inside", "a\nb"), ("a tab first", "\tab")):
        w.ask("clear")
        rig.hands.text(piece)
        time.sleep(0.2)
        raw[name] = w.ask("read")["content"]
    out("units in one stroke", found[16] == 16, arrived=found, raw=raw)


@test
def shortcuts(rig: Rig) -> None:
    w = rig.window
    w.ask("pad")
    for name in ("cmd+c", "cmd+shift+t", "ctrl+a", "alt+left", "shift+tab", "f5", "delete", "home", "a", "?"):
        w.take(0)
        combo, = keymap.parse(name)
        rig.keyboard.press(combo, 1)
        got = w.take(0.25)
        out(f"key {name}", any(e["event"] in ("key_down", "equivalent") for e in got), got=[{k: e.get(k) for k in ("event", "code", "text", "flags")} for e in got])
    rig.click("text")
    w.ask("clear")
    rig.keyboard.type("abc", "normal", 1, lambda: None)
    for name in ("cmd+a", "x"):
        rig.keyboard.press(keymap.parse(name)[0], 1)
    time.sleep(0.3)
    got = w.ask("read")["content"]
    out("select all and write over it", got == "x", got=got)


@test
def held(rig: Rig) -> None:
    """Does macOS repeat a key that a program holds down? And does ours, which repeats by itself, come to the right number?"""
    w = rig.window
    w.ask("pad")
    w.take(0)
    rig.hands.key(keymap.NAMED["Down"], True, 0, keymap.OWN[keymap.NAMED["Down"]])
    time.sleep(1.5)
    rig.hands.key(keymap.NAMED["Down"], False, 0)
    alone = sum(e["event"] == "key_down" for e in w.take())
    rig.keyboard.hold_for(keymap.parse("down")[0], 1.0, 1)
    ours = sum(e["event"] == "key_down" for e in w.take())
    out("a key that is held", alone == 1 and 12 <= ours <= 22, macos_alone=alone, with_our_repeats=ours)

    def down() -> list[bool]:
        states = Q.kCGEventSourceStateCombinedSessionState, Q.kCGEventSourceStateHIDSystemState
        return [bool(Q.CGEventSourceButtonState(s, 0)) for s in states] + [bool(Q.CGEventSourceFlagsState(s) & Q.kCGEventFlagMaskCommand) for s in states]
    rig.hands.key(0x37, True, Q.kCGEventFlagMaskCommand)            # as if we had crashed in the middle of a drag with Cmd
    rig.hands.mouse(quartz.DOWN[0], w.middle("pad"), 0, rig.hands.next_number(), 1)
    time.sleep(0.2)
    crashed = down()
    quartz.let_go_of_leftovers(rig.hands)
    time.sleep(0.2)
    out("leftovers of a crash", crashed == [True, False, True, False] and not any(down()), button_and_cmd_session_then_hardware=crashed, afterwards=down())


@test
def password(rig: Rig) -> None:
    w = rig.window
    w.ask("clear")
    rig.click("secret")
    time.sleep(0.3)
    secure = carbon.secure_input()
    rig.hands.text("abc")
    came_back = rig.echo.wait("key", 0.3)
    time.sleep(0.2)
    out("password field", secure, secure_input=secure, letters_arrived=w.ask("read")["secret"], our_keys_came_back=came_back)
    rig.click("pad")
    time.sleep(0.2)
    out("after the password field", not carbon.secure_input())


@test
def layout(rig: Rig) -> None:
    found = mainloop.on_main(lambda: carbon.translate_layout(keymap.STATES, keymap.TYPING))
    out("keyboard layout", bool(found and found["plain"]), keys={k: len(v) for k, v in (found or {}).items()}, a=rig.layout.find("a", ("Super_L",)), c=rig.layout.find("c", ("Control_L",)))
    for name in ("Thai", "Thai-PattaChote", "French", "Russian"):
        found = mainloop.on_main(lambda: carbon.translate_layout(keymap.STATES, keymap.TYPING, f"com.apple.keylayout.{name}"))
        there = keymap.Layout(lambda: found)
        out(f"keyboard layout {name}", None, installed=bool(found), cmd_a=there.find("a", ("Super_L",)), cmd_c=there.find("c", ("Super_L",)), ctrl_c=there.find("c", ("Control_L",)),
            plain=(found or {}).get("plain"), command=(found or {}).get("command"))


@test
def clipboard(rig: Rig) -> None:
    import AppKit
    w = rig.window
    rig.click("text")
    w.ask("clear")
    board = AppKit.NSPasteboard.generalPasteboard()

    def put() -> None:
        board.clearContents()
        board.setString_forType_("before", AppKit.NSPasteboardTypeString)
    mainloop.on_main(put)
    t = time.monotonic()
    done = paste.paste(SAMPLE, lambda: rig.keyboard.press(keymap.parse("cmd+v")[0], 1), time.sleep)
    took = time.monotonic() - t
    got, after = w.ask("read")["content"], mainloop.on_main(lambda: board.stringForType_(AppKit.NSPasteboardTypeString))
    out("paste", done and got == SAMPLE and after == "before", was_fetched=done, right=got == SAMPLE, put_back=after == "before", seconds=round(took, 2),
        behaviour=board.accessBehavior() if board.respondsToSelector_("accessBehavior") else "unknown")


@test
def shortcut(rig: Rig) -> None:
    pressed = []
    key = mainloop.on_main(lambda: hotkey.HotKey(lambda: pressed.append(time.monotonic()), rig.layout))
    system = mainloop.on_main(hotkey.system_shortcuts)
    wrong, code = mainloop.on_main(lambda: key.set(hotkey.DEFAULT))
    combo, = keymap.parse(hotkey.DEFAULT)
    t = time.monotonic()
    rig.keyboard.press(combo, 1)
    time.sleep(0.4)
    again = mainloop.on_main(lambda: hotkey.HotKey(lambda: None, rig.layout).set(hotkey.DEFAULT))
    out("our shortcut", not wrong and len(pressed) == 1, answer=wrong or "ours", code=code, came_after_ms=round((pressed[0] - t) * 1000) if pressed else None,
        a_second_time=again[0], spotlight_is_taken=mainloop.on_main(lambda: key.set("cmd+space"))[0], system_has=len(system), ctrl_space=(0x31, carbon.CTRL) in system)


# ------------------------------------------------------------------ 23 to 26: the system


@test
def overview(rig: Rig) -> None:
    def layers() -> dict:
        names = {session._pid(b): b for b in ("com.apple.dock", "com.apple.WindowManager", "com.apple.Spotlight")}
        return {b: sorted({w.get(Q.kCGWindowLayer) for w in session._windows() if w.get(Q.kCGWindowOwnerPID) == p}) for p, b in names.items() if p}
    before = layers()
    for name, combo, open_ in (("Mission Control", "ctrl+up", session.overview_is_open), ("Spotlight", "cmd+space", session.spotlight_is_open)):
        rig.keyboard.press(keymap.parse(combo)[0], 1)
        time.sleep(1.2)
        there, now = open_(), layers()
        rig.keyboard.press(keymap.parse("escape")[0], 1)
        time.sleep(1.0)
        out(name, there and not open_(), opened=there, closed=not open_(), layers_before=before, layers_open=now)


@test
def sleep(rig: Rig) -> None:
    def measure() -> dict:
        found = {}
        for ms in (2, 8, 28):
            times = []
            for _ in range(40):
                t = time.perf_counter()
                time.sleep(ms / 1000)
                times.append((time.perf_counter() - t) * 1000)
            found[ms] = round(statistics.median(times), 1)
        return found
    awake = session.Awake()
    plain = measure()
    awake.set(True)
    wished = measure()
    assertions = subprocess.run(["pmset", "-g", "assertions"], capture_output=True, text=True).stdout
    awake.set(False)
    out("short waits", None, asked_ms=[2, 8, 28], plain=plain, while_awake=wished, keeps_the_display_on="Tandem is working for you" in assertions)


@test
def lock(rig: Rig) -> None:
    d = Q.CGSessionCopyCurrentDictionary() or {}
    out("locked", not session.is_locked(), keys=sorted(str(k) for k in d), front=session.front_app(), displays=[[b.origin.x, b.origin.y, b.size.width, b.size.height] for b in
        (Q.CGDisplayBounds(i) for i in Q.CGGetActiveDisplayList(16, None, None)[1])])


def main() -> None:
    sys.setswitchinterval(0.001)                        # as the driver does: else the watcher waits for whatever thread computes
    wanted = [a for a in sys.argv[1:] if not a.startswith("-")]

    def work() -> None:
        try:
            rig = Rig()
            for t in TESTS:
                name = t.__name__.rstrip("_")
                if wanted and name not in wanted:
                    continue
                try:
                    t(rig)
                except (Exception, Refused) as e:
                    out(name, False, error=f"{type(e).__name__}: {e}", where=traceback.format_exc().splitlines()[-3:])
            if rig._window:
                rig._window.process.stdin.close()
            rig.watcher.end()
        finally:
            mainloop.stop()

    mainloop.run(lambda: threading.Thread(target=work, daemon=True).start(), app=True)        # as an application, because of the shortcut


if __name__ == "__main__":
    main()
