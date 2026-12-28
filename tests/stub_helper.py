"""Plays the driver, the bar or the ears for tests of core/app.py: answers like the real one and does nothing.

Events it receives are written, one JSON line each, to the file named in STUB_LOG.
It dies when told {"e": "die"}.
"""
import json
import os
import sys

from khubin.wire import Conn

name = sys.argv[1]
conn = Conn()
log = open(os.environ["STUB_LOG"] + "." + name, "a", buffering=1)
HELLO = {"driver": {"screen": [3840, 2160], "scale": 2, "wm": "stub", "a11y": False, "layouts": ["us", "th"]}, "ui": {},
         "ears": {"ready": False, "engine": "stub", "mics": [], "error": None}}
HEADSET = os.environ["STUB_LOG"] + ".headset"           # there is a microphone as long as this file exists; "denied" in it: it may not be used
WHERE = os.environ["STUB_LOG"] + ".where"               # the monitor with the program in front; "hang" in it: nobody ever says
LOCKED = os.environ["STUB_LOG"] + ".locked"             # what the lock screen is; "hang" as well, "old": a driver that does not know this question
frame = 0
for m, _ in conn.messages():
    if "e" in m:
        log.write(json.dumps([m["e"], m.get("p")]) + "\n")
        if m["e"] == "die":
            os._exit(9)
        if m["e"] == "aside":
            conn.event("aside_done", n=m["p"]["n"])
        continue
    log.write(json.dumps([m["m"], m.get("p")]) + "\n")
    if m["m"] == "hello":
        if name == "ears":
            denied = os.path.exists(HEADSET) and open(HEADSET).read() == "denied"
            HELLO["ears"] |= {"mics": [{"id": "m1", "name": "Stub"}] if os.path.exists(HEADSET) and not denied else [], "denied": denied}
        conn.answer(m["id"], HELLO[name])
        if name == "ui":
            conn.event("ready", bar=11, overlay=12)
    elif m["m"] == "look":
        frame += 1
        conn.answer(m["id"], {"frame": frame, "size": [1920, 1080], "k": 2, "pointer": [1, 1], "active": None, "windows": [], "elements": []}, b"jpeg")
    elif m["m"] == "hotkey" and m["p"]["open"] == "ctrl+space":
        conn.fail(m["id"], "taken")
    elif m["m"] == "where" and os.path.exists(WHERE):
        if (where := open(WHERE).read()) != "hang":
            conn.answer(m["id"], json.loads(where))
    elif m["m"] == "locked":
        by = open(LOCKED).read() if os.path.exists(LOCKED) else ""
        if by == "old":
            conn.fail(m["id"], "bad", "unknown request locked")
        elif by != "hang":
            conn.answer(m["id"], {"by": by})
    elif m["m"] == "focused":
        conn.answer(m["id"], {"app": "Google-chrome", "window": "x"})
    else:
        conn.answer(m["id"], {})
