"""Who is in front, and with which windows, when the program in front is killed, the display sleeps, the saver runs, the screen is locked?"""
import json, subprocess, time
import Quartz as Q
from khubin.driver.mac import session, skylight, whose
def now(what):
    pid = skylight.front_pid(); s = Q.CGSessionCopyCurrentDictionary() or {}
    all_ = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID)
    w = [(i["kCGWindowLayer"], round(i["kCGWindowAlpha"], 2), [int(i["kCGWindowBounds"][k]) for k in ("X", "Y", "Width", "Height")]) for i in all_ if i["kCGWindowOwnerPID"] == pid]
    print(json.dumps({"what": what, "locked": session.is_locked(), "flag": bool(s.get("CGSSessionScreenIsLocked")), "front": whose.path(pid)[-60:], "key": whose.path(skylight.key_pid())[-40:], "windows": w[:6],
                      "asleep": bool(Q.CGDisplayIsAsleep(Q.CGMainDisplayID())), "owners": sorted({i.get("kCGWindowOwnerName", "?") for i in all_})}), flush=True)
sh = lambda *a: subprocess.run(a, capture_output=True, text=True)
now("start")
for n in range(4):
    app = "TextEdit" if n % 2 else "Calculator"
    sh("open", "-a", app); time.sleep(3); now("open " + app)
    sh("killall", "-9", app)
    for t in (0.1, 0.5, 1, 3): time.sleep(t); now(f"killed, +{t}")
sh("open", "-a", "System Settings"); time.sleep(5); sh("killall", "-9", "System Settings"); time.sleep(1); now("settings killed")
sh("open", "-a", "TextEdit"); time.sleep(2)
sh("pmset", "displaysleepnow"); time.sleep(6); now("dark"); sh("caffeinate", "-u", "-t", "2"); time.sleep(3); now("light again")
sh("open", "-a", "ScreenSaverEngine"); time.sleep(5); now("saver"); sh("killall", "ScreenSaverEngine"); time.sleep(3); now("saver ended")
for down in (True, False):
    e = Q.CGEventCreateKeyboardEvent(None, 0x0C, down); Q.CGEventSetFlags(e, Q.kCGEventFlagMaskCommand | Q.kCGEventFlagMaskControl); Q.CGEventPost(Q.kCGHIDEventTap, e); time.sleep(0.05)
for t in (0.2, 1, 3): time.sleep(t); now(f"locked, +{t}")
