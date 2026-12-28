"""Only for this trial: what a Mac says of its screen while the saver comes and goes and while the display sleeps, and what ends that."""
import subprocess, time, sys
import Quartz as Q
from khubin.driver.mac import session, skylight, whose, windows

def state():
    d = Q.CGSessionCopyCurrentDictionary() or {}
    front = skylight.front_pid()
    shown = [s for s in windows.look() if s.pid == front]
    return {"locked": session.is_locked(), "flag": d.get("CGSSessionScreenIsLocked"), "dark": bool(Q.CGDisplayIsAsleep(Q.CGMainDisplayID())), "front": whose.path(front).rsplit("/", 1)[-1], "windows": len(shown),
            "saver": subprocess.run(["pgrep", "-fl", "ScreenSaver"], capture_output=True, text=True).stdout.split("\n")[:3]}

def watch(what, seconds=5):
    print("==", what, flush=True)
    last, t = None, time.monotonic()
    while time.monotonic() - t < seconds:
        now = state()
        if now != last: print(f"  {time.monotonic() - t:5.1f}", now, flush=True)
        last = now; time.sleep(0.2)
    return last["locked"]

def run(*a): r = subprocess.run(a, capture_output=True, text=True, timeout=20); print("  ran", a[0], r.returncode, (r.stdout + r.stderr).strip()[:200], flush=True)
def move(x=300):
    for i in range(5):
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, (x + 9 * i, 300), 0)); time.sleep(0.05)
def key():
    for down in (True, False): Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateKeyboardEvent(None, 56, down)); time.sleep(0.05)
ENDS = {"a hand on the mouse": move, "a key": key, "caffeinate": lambda: run("caffeinate", "-u", "-t", "3"), "killall": lambda: run("killall", "ScreenSaverEngine"), "a hand on the mouse again": lambda: move(600)}
def ends():
    for name, do in ENDS.items():
        do()
        if not watch(name): return
print(sys.version, flush=True); run("sw_vers", "-productVersion"); run("sysadminctl", "-screenLock", "status")
watch("at first", 2)
run("open", "-a", "ScreenSaverEngine"); watch("saver", 6); run("screencapture", "-x", "out/saver.png"); ends(); run("screencapture", "-x", "out/after-saver.png")
run("pmset", "displaysleepnow"); watch("display sleeps", 6); ends(); run("screencapture", "-x", "out/after-sleep.png")
