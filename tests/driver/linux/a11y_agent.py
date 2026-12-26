"""Runs on the virtual desktop and does what the tests ask: one JSON line in, one out. {"do": "at", "x": 5, "y": 5}"""
import json
import os
import sys
import time

from khubin.driver import apps
from khubin.driver.a11y import A11y
from khubin.driver.linux import system, windows
from khubin.driver.linux.x11 import Display

out = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)
d, reader, programs = Display(), A11y([sys.executable, "-m", system.READER]), apps.Apps(system)


def window(title):
    """The topmost window with this in its title, as the driver describes it to the reader."""
    w = next((w for w in windows.windows(d) if title.lower() in w.title.lower()), None)
    return w and {"xid": w.xid, "title": w.title, "app": w.cls or w.instance, "pid": w.pid, "rect": list(w.rect)}


def timed(call, *a, **k):
    t = time.perf_counter()
    value = call(*a, **k)
    return {"value": value, "ms": (time.perf_counter() - t) * 1000}


def activate(title, wait=3.0):
    until = time.monotonic() + wait
    while not (w := window(title)):
        if time.monotonic() > until:
            return None
        time.sleep(0.05)
    windows.activate(d, w["xid"])
    return window(title)


def app(call, what):
    try:
        return getattr(programs, call)(what)
    except apps.NoApp as e:
        return {"no_app": e.suggestions}
    except apps.BadAddress as e:
        return {"bad": str(e)}


def state(xid):
    """Whether a window is minimised, its workspace, and the one that is shown."""
    return {"hidden": d.atom("_NET_WM_STATE_HIDDEN") in d.numbers(xid, "_NET_WM_STATE"), "workspace": d.numbers(xid, "_NET_WM_DESKTOP"),
            "shown": d.numbers(d.root, "_NET_CURRENT_DESKTOP"), "active": windows.active(d)}


DO = {
    "start": lambda: (reader.start(), reader.wait_ready(8))[1], "stop": reader.stop, "available": lambda: reader.available,
    "snapshot": lambda title="", budget=1000, limit=60: timed(reader.snapshot, window(title) if title else None, budget, limit),
    "snapshot_of": lambda active, budget=1000, limit=60: timed(reader.snapshot, active, budget, limit),
    "at": lambda x, y, budget=1000: timed(reader.at, x, y, budget), "focused": lambda budget=1000: timed(reader.focused, budget),
    "ignore": reader.ignore, "worker": lambda: reader._worker and reader._worker.proc.pid,
    "window": window, "windows": lambda: [w._asdict() for w in windows.windows(d)], "activate": activate, "state": state,
    "message": lambda xid, name, data: d.message(xid, name, *data), "launch": lambda what: timed(app, "launch", what),
    "open_url": lambda what: timed(app, "open_url", what),
}
for line in sys.stdin:
    m = json.loads(line)
    try:
        answer = {"ok": DO[m.pop("do")](**m)}
    except Exception as e:
        import traceback
        answer = {"error": traceback.format_exc()[-1500:] or repr(e)}
    out.write(json.dumps(answer, ensure_ascii=False) + "\n")
reader.stop()
