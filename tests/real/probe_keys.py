"""Does the bar get the keyboard, however and whenever one asks for it?"""
import random, subprocess, sys, time, collections, os
from . import win_desk as d, win_setup as setup, win_ui as u
from .win_desk import shape_of, until, screen
from khubin.ui.win import front
from khubin.ui.win import win32 as w

setup.OUT = d.OUT; d.OUT.mkdir(parents=True, exist_ok=True)
d.make_ready(); setup.clear_the_screen()
random.seed(7)
program = d.Program(); print("program", program.come(), flush=True)
ui = u.Ui(); ready = ui.wait("ready", 60); ui.fill()
look = u.Look(program, ui, ready); bar = ready["bar"]
time.sleep(4)
ui.tell("show", focus=False); time.sleep(1)
glides, opens = int(sys.argv[1]), int(sys.argv[2])
def got(s=2): return bool(until(s, lambda: front.in_front() == bar))
def back():
    d.press("escape"); time.sleep(.15)
    if front.in_front() == bar: d.press("escape")
    until(1, lambda: front.in_front() != bar)
for language in ("th", "en"):
    ui.tell("language", code=language); time.sleep(.5)
    result = collections.Counter()
    for n in range(glides):
        phase = ("before", "in it", "at rest")[n % 3]
        home = look.capsule().x
        ui.tell("mark", ops=[{"op": "circle", "x": screen().w / d.scale() / 2, "y": 60, "r": 40, "label": ""}])
        until(3, lambda: abs(look.capsule().x - home) > 100); time.sleep(.5)
        ui.heard.clear(); ui.tell("unmark"); start = time.monotonic()
        there, at = look.capsule().x, look.field(); d.mouse(*at)
        if phase == "before": time.sleep(max(0, start + 3.0 - random.uniform(0, .06) - time.monotonic()))
        elif phase == "in it": until(6, lambda: look.capsule().x != there); time.sleep(random.uniform(0, .05))
        d.mouse(*at, d.LEFT_DOWN); time.sleep(.07); d.mouse(*at, d.LEFT_UP)
        ok, dragged = got(1.5), bool(ui.wait("set", .3)); result[phase, "keyboard" if ok else "NO KEYBOARD", "dragged" if dragged else ""] += 1
        if ok: back()
        else: program.come()
        time.sleep(.3 if phase != "at rest" else 3.4); ui.settings(position="left"); time.sleep(.1); ui.settings(position="center"); time.sleep(.3)
    print("GLIDE", language, dict(result), flush=True)
if opens:
    before = {h for h, *_ in setup.windows()}
    for cmd in (["notepad.exe"], ["explorer.exe", "C:\\"], ["cmd.exe", "/c", "start", "msedge", "--no-first-run", "about:blank"], ["cmd.exe", "/c", "start", "chrome", "--no-first-run", "about:blank"], ["cmd.exe", "/c", "start", "wt", "-w", "new", "cmd.exe"]):
        subprocess.Popen(cmd); time.sleep(5)
    others = {}
    for h, cls, t in setup.windows():
        if h not in before and t and cls in ("Notepad", "CabinetWClass", "Chrome_WidgetWin_1", "CASCADIA_HOSTING_WINDOW_CLASS"): others.setdefault((cls, t[-22:]), h)
    others["ours", ""] = program.id
    print(others, flush=True)
    for language in ("th", "en"):
        ui.tell("language", code=language); result, times = collections.Counter(), []
        for n in range(opens):
            name, h = list(others.items())[n % len(others)]
            ui.tell("hide"); until(2, lambda: not d.shown(bar))
            front.to_front(h); time.sleep(.05); ui.heard.clear(); lines = len(ui.log)
            d.press("win+shift+j")
            if not ui.wait("hotkey", 2): result["no shortcut heard"] += 1; continue
            t = time.monotonic(); ui.tell("show", focus=True, age=0.01); ok = got(); times.append(time.monotonic() - t)
            time.sleep(random.uniform(0, .3)); still = front.in_front() == bar
            if not (ok and still): print("LOST", n, name, ok, still, ui.log[lines:], u.class_of(front.in_front()), flush=True)
            result[(name[0], ok, still)] += 1
            back()
        times.sort(); print("OPEN", language, dict(result), f"half {times[len(times)//2]*1000:.0f} worst {times[-1]*1000:.0f} ms", flush=True)
print("\n".join(map(str, collections.Counter(x.split("ui:")[-1] for x in ui.log).items())), flush=True)
sys.stdout.flush(); os._exit(0)
