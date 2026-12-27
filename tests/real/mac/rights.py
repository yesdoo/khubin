"""python -m tests.real.mac.rights: a driver that macOS has not allowed anything yet, and what happens when the person allows it while it runs. It writes into the
list of permissions of this throw-away machine (system protection is off there, and sudo asks for nothing)."""
from __future__ import annotations

import faulthandler
import os
import subprocess
import sys
import time
from typing import Any

from .core import HERE, Core, Lines, Window
from .driver import ESC, OUT, middle, say

SERVICES = {"control": ("kTCCServiceAccessibility", "kTCCServicePostEvent", "kTCCServiceListenEvent"), "screen": ("kTCCServiceScreenCapture",)}
DB = "/Library/Application Support/com.apple.TCC/TCC.db"


def sql(line: str) -> str:
    r = subprocess.run(["sudo", "sqlite3", "-cmd", ".timeout 5000", DB, line], capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


def switch(what: str, on: bool, who: list[tuple[str, int]], tries: int = 4) -> None:
    for service in SERVICES[what]:
        for client, kind in who:
            print(sql(f"DELETE FROM access WHERE service='{service}' AND client='{client}';"), end="")
            if on:
                print(sql(f"INSERT INTO access(service, client, client_type, auth_value, auth_reason, auth_version, indirect_object_identifier, flags) "
                          f"VALUES('{service}','{client}',{kind},2,4,1,'UNUSED',0);"), end="")
    subprocess.run(["sudo", "pkill", "-x", "tccd"], check=False)
    time.sleep(1)
    left = sql(f"SELECT count(*) FROM access WHERE service='{SERVICES[what][0]}' AND auth_value=2 AND client IN ({','.join(repr(c) for c, _ in who)});")
    if (left != "0") != on and tries:                                   # tccd has written down what it still knew
        switch(what, on, who, tries - 1)
        return
    subprocess.run(["notifyutil", "-p", "com.apple.tcc.access.changed"], check=False)
    time.sleep(0.5)


def on_top() -> list[dict]:
    import Quartz as Q
    return [w for w in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID) if w["kCGWindowLayer"] > 0]


def second_question(core: Core, hand: Lines) -> None:
    """With the first picture macOS asks once more, and until the person has answered the screen does not count as allowed."""
    from khubin.driver.mac import a11y_api as ax
    until = time.monotonic() + 15
    while time.monotonic() < until:
        time.sleep(0.5)
        if core.call("allowed")["screen"]:      # as the page about it does: that finds out about the switch, and takes the first picture
            return
        for w in on_top():
            waiting = [ax.app(w["kCGWindowOwnerPID"])] if w.get("kCGWindowOwnerName") == "UserNotificationCenter" else []
            while waiting:
                about = ax.several(waiting.pop(0), ("AXRole", "AXTitle", "AXPosition", "AXSize", "AXChildren"))
                waiting += about.get("AXChildren") or []
                if about.get("AXRole") == "AXButton" and about.get("AXTitle") == "Allow":
                    (x, y), (wide, high) = about["AXPosition"], about["AXSize"]
                    hand.ask(f"click {x + wide / 2} {y + high / 2}")
                    print("the second question was there, and is answered")      # another may come: this test takes pictures of its own


def until_allowed(core: Core, what: str, wanted: bool) -> float | None:
    begun = time.monotonic()
    while time.monotonic() - begun < 15:
        if core.call("allowed")[what] == wanted:
            return round(time.monotonic() - begun, 2)
        time.sleep(0.5)
    return None


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    faulthandler.dump_traceback_later(150, exit=True)
    window, hand = Window(), Lines("hand")
    core = Core((sys.executable, str(HERE / "alone.py"), sys.executable, "-m", "khubin.driver"))
    path = subprocess.run(["ps", "-o", "comm=", "-p", str(core.process.pid)], capture_output=True, text=True).stdout.strip()
    who = [(path, 1), (os.path.realpath(sys.executable), 1), ("org.python.python", 0)]
    allowed = core.call("allowed")
    say("a program of its own may nothing", allowed == {"screen": False, "control": False}, allowed=allowed, path=path)
    say("look is refused", core.refusal(core.look) == "not_allowed")
    say("act is refused", core.refusal(lambda: core.act("move", x=100, y=100, frame=None)) == "not_allowed")
    core.cast("awake", on=True)
    core.cast("arm", on=True)
    time.sleep(0.5)
    since = time.monotonic()
    hand.ask("esc2")
    say("Esc twice before we may listen", core.until("esc2", since) is not None, events=[e for t, e, _ in core.events if t >= since],
        reached_the_window=[e["event"] for e in window.got(since) if e.get("code") == ESC])
    core.cast("arm", on=False)
    time.sleep(1.5)
    since = time.monotonic()
    hand.ask(f"key {ESC}")
    time.sleep(0.3)
    say("after that Esc belongs to the program", any(e.get("code") == ESC for e in window.got(since)))
    for what in ("control", "screen"):
        core.call("allow", what=what)
        time.sleep(4)
        subprocess.run(["screencapture", "-x", str(OUT / f"asked-{what}.png")], check=False)
        for asks in ("universalAccessAuthWarn", "UserNotificationCenter"):
            subprocess.run(["sudo", "pkill", "-x", asks], check=False)
        time.sleep(1)
    subprocess.run(["osascript", "-e", 'quit app "System Settings"'], check=False, timeout=10)
    time.sleep(1)
    switch("control", True, who)
    took = until_allowed(core, "control", True)
    say("control is allowed while we run", took is not None, seconds=took)
    core.new_gen()
    core.cast("arm", on=True)
    begun = time.monotonic()                                            # the process of the watch finds out by itself
    noticed = None
    while not noticed and time.monotonic() - begun < 20:
        hand.ask("move")
        noticed = core.until("takeover", begun, 0.5)
    say("and the person is noticed", noticed is not None, seconds=noticed and round(noticed[0] - begun, 2))
    switch("screen", True, who)
    second_question(core, hand)
    took = until_allowed(core, "screen", True)
    if took is None:
        print(core.call("allowed"), "asks:", [w.get("kCGWindowOwnerName") for w in on_top()])
        subprocess.run(["screencapture", "-x", str(OUT / "not-allowed.png")], check=False)
    say("the screen is allowed while we run", took is not None, seconds=took)
    errors: list[Any] = []
    for _ in range(8):
        try:
            core.look(save=str(OUT / "after-the-yes.jpg"))
            break
        except Exception as e:
            errors.append(repr(e))
            time.sleep(1)
            subprocess.run(["screencapture", "-x", str(OUT / "no-picture-yet.png")], check=False)
    say("and pictures come without a new start", len(errors) < 8, errors=errors)
    core.new_gen()
    window.tell("front")
    since = time.monotonic()
    x, y = middle(window.tell("read")["pad_at"])
    refused = core.refusal(lambda: core.act("key", text="a", frame=None))
    time.sleep(0.3)
    say("and it works without a new start", not refused and any(e["event"] == "key_down" for e in window.got(since)), refused=refused)
    switch("control", False, who)
    took = until_allowed(core, "control", False)
    core.new_gen()
    if took is None:
        print(sql("SELECT service, client, client_type, auth_value FROM access WHERE client LIKE '%ython%';"))
    say("taken away again", took is not None and core.refusal(lambda: core.act("key", text="a", frame=None)) == "not_allowed", seconds=took)
    code, took = core.close()
    say("the driver leaves", code == 0, code=code, seconds=round(took, 2))
    window.tell("quit")
    os._exit(0)


if __name__ == "__main__":
    main()
