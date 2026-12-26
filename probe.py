import os, sys, time
sys.path.insert(0, os.getcwd())
from khubin.driver.win import windows as W, programs
from khubin.driver.win.api import user32
from tests.real import win_desk as d
from PIL import ImageGrab, ImageChops
os.makedirs("out", exist_ok=True)
d.w.SetProcessDpiAwarenessContext(d.w.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
import webbrowser
os.startfile("https://example.com/"); time.sleep(12)
for n in range(3):
    for h in W.stack():
        if W.class_of(h)=="CabinetWClass": d.w.PostMessageW(h,0x10,0,0)
    time.sleep(3)
    before={h for h in W.clients()}; pic=ImageGrab.grab(); t0=time.monotonic(); os.startfile("explorer.exe"); last=None; k=0
    while (t:=time.monotonic()-t0)<7:
        a=W.active(); new=a if a and a not in before else 0
        if not new: new=next((h for h in W.stack() if W.class_of(h)=="CabinetWClass"),0)
        if new:
            r=W.visible_rect(new); now=(W.class_of(new),bool(user32.IsWindowVisible(new)),W.cloaked(new),a==new,new in W.clients(),W.title_of(new),r)
            g=ImageGrab.grab(); diff=ImageChops.difference(g.convert("L"),pic.convert("L")).crop((max(0,r[0]),max(0,r[1]),r[0]+r[2],r[1]+r[3])).getbbox() if r else None
            now+=(diff,)
            if now!=last: print(f"{n} {t:.3f} {now}",flush=True); last=now; g.save(f"out/{n}-{k:02}-{t:.2f}.jpg"); k+=1
        time.sleep(0.004)
