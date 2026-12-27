"""What lies over the next field after something was typed?"""
import json, os, socketserver, subprocess, threading, time
import Quartz as Q
from khubin.driver.mac import skylight, whose
from .core import Core
from .driver import _Fields, _page_at, _pid
from .probe_arrival import state
def say(**k): print(json.dumps(k, ensure_ascii=False, default=str), flush=True)
def cover(x, y):
    f = skylight.window_at(x, y); w = []
    for i in Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID):
        b = i["kCGWindowBounds"]
        if b["X"] <= x < b["X"] + b["Width"] and b["Y"] <= y < b["Y"] + b["Height"]:
            (i.get("kCGWindowOwnerName") not in ("Dock", "Finder")) and w.append((i["kCGWindowNumber"], i.get("kCGWindowOwnerName"), i["kCGWindowLayer"], round(i["kCGWindowAlpha"], 2), [b["X"], b["Y"], b["Width"], b["Height"]]))
    return f, w[:4]
s = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Fields); threading.Thread(target=s.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{s.server_address[1]}/"; d = Core(); d.cast("awake", on=True)
for name, id_, cmd in (("Google Chrome", "com.google.Chrome", ["open", "-a", "Google Chrome", "--args", "--no-first-run", "--no-default-browser-check", "--user-data-dir=/tmp/cov", url]), ("Safari", "com.apple.Safari", ["open", "-a", "Safari", url])):
    subprocess.Popen(cmd); at = None
    for _ in range(40):
        time.sleep(1); d.new_gen(); r = d.look()
        if r["active"] and "Fields" in r["active"]["title"] and (at := _page_at(_pid(id_))): break
    time.sleep(1); pid = _pid(id_)
    names = ["plain", "phone", "five", "area", "rich"]
    texts = ["สวัสดี hello", "0812345678", "abcdefgh", "Größe “2” 👍🏽", "rich text"]
    for order, pause in (((0, 1, 2, 3, 4), 0.6), ((0, 1, 2, 3, 4), 0.6), ((0, 2, 1, 3), 0.6), ((0, 1, 2, 3, 4), 2.5)):
        for i in order:
            log = []; stop = []
            def watch():
                l = None
                while not stop:
                    st = state(pid); p = Q.CGEventGetLocation(Q.CGEventCreate(None))
                    c = [Q.CGEventSourceButtonState(0, 0), round(p.x), round(p.y), st.get("role"), st.get("at"), st.get("sel"), st.get("v"), st.get("no")]
                    if c != l: log.append((round(1000 * (time.monotonic() - t0)), c)); l = c
                    time.sleep(0.003)
            d.new_gen(); d.look()
            t0 = time.monotonic(); th = threading.Thread(target=watch); th.start(); marks = []
            r = d.act("click", **d.at(at[0] + 150, at[1] + 25 + 40 * i)); marks.append(("clicked", round(1000 * (time.monotonic() - t0)), r.get("at"), d.at(at[0] + 150, at[1] + 25 + 40 * i)))
            r = d.call("settle", gen=d.gen, after="click"); marks.append(("settled", round(1000 * (time.monotonic() - t0)), dict(r)))
            words = ""
            try: d.act("type", text=texts[i])
            except Exception as e: words = str(e)
            marks.append(("typed", round(1000 * (time.monotonic() - t0)), words)); time.sleep(pause); stop.append(1); th.join()
            ok = any(e[1][4] and abs(e[1][4][1] - (at[1] + 10 + 40 * i)) < 2 for e in log[-1:])
            say(browser=name, field=names[i], pause=pause, ok=ok, marks=marks, log=log, there=dict(_Fields.there))
        d.act("key", text="cmd+r"); time.sleep(2)
    subprocess.run(["pkill", "-x", name]); time.sleep(1)
os._exit(0)
