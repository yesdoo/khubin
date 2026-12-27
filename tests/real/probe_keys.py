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
for rest in (.12, 0):
  for language in ("th", "en"):
    ui.tell("language", code=language); time.sleep(.6)
    result = collections.Counter()
    for n in range(glides if rest else glides // 3):
        program.come(); time.sleep(random.uniform(.05, .3)); ui.heard.clear(); at = look.field()
        d.mouse(*at); time.sleep(rest); d.mouse(*at, d.LEFT_DOWN); time.sleep(.07); d.mouse(*at, d.LEFT_UP)
        ok = got(1.5); result["keyboard" if ok else "NO KEYBOARD"] += 1
        if not ok: print("MISS", rest, language, n, [m["e"] for _, m in ui.heard], flush=True)
        else: back()
    print("REST", rest, language, dict(result), flush=True)
print("\n".join(map(str, collections.Counter(x.split("ui:")[-1] for x in ui.log).items())), flush=True)
sys.stdout.flush(); os._exit(0)
