#!/usr/bin/env python3
"""The short film of the front pages: the real Khubin on a virtual desktop, in real time. Only the AI is played: it answers from a list, after as long as
a quick one takes. The web page and the shops on it are made up. Look at the film before you commit it.

    python -m bench.demo docs/images/demo.gif [--language th] [--desk NAME]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageChops

from .control import Control
from .desk import Options, start
from .ui_gallery import close_overview

PROJECT = Path(__file__).resolve().parents[1]
FPS, SIZE = 10, (1152, 648)
THINKS = 1.4                        # seconds until the first line of an answer
WORDS = {"en": dict(asks="Find a coffee shop near me that is open now", page="Town map", field="Search the map", types="coffee", shops=("Slow Drip", "Blue Cup", "Rainy Day Coffee"),
                    closed="Closed, opens at 7:00", open="Open all night", away="{0} m away", mark="Open now",
                    done="Blue Cup is open all night, 350 metres from you"),
         "th": dict(asks="หาร้านกาแฟใกล้ ๆ ที่เปิดอยู่ตอนนี้", page="แผนที่ในเมือง", field="ค้นหาในแผนที่", types="ร้านกาแฟ", shops=("ค่อยหยด", "แก้วสีฟ้า", "กาแฟวันฝนตก"),
                    closed="ปิดอยู่ เปิด 7:00", open="เปิดทั้งคืน", away="ห่าง {0} เมตร", mark="เปิดอยู่ตอนนี้",
                    done="ร้านแก้วสีฟ้าเปิดทั้งคืน ห่างจากคุณ 350 เมตรครับ")}

PAGE = """<!doctype html><meta charset="utf-8"><title>{page}</title><style>
body{{margin:0;font:16px "IBM Plex Sans Thai","Noto Sans Thai",sans-serif;color:#23303a;height:100vh;overflow:hidden;background:#e9efe4}}
svg{{position:absolute;inset:0;width:100%;height:100%}} form{{position:absolute;left:24px;top:64px}}
input{{width:330px;height:46px;border:0;border-radius:23px;padding:0 20px;font:inherit;box-shadow:0 2px 10px #0003;outline:0}}
#found{{position:absolute;left:24px;top:124px;width:370px;background:#fff;border-radius:14px;box-shadow:0 2px 10px #0003;overflow:hidden}}
#found button{{display:block;width:100%;border:0;border-top:1px solid #e6eaec;background:#fff;text-align:left;padding:13px 20px;font:inherit}} b{{display:block;font-size:17px}}
i{{font-style:normal;font-size:14px;color:#6c7780}} .open{{color:#177a43}}</style>
<svg viewBox="0 0 1200 640" preserveAspectRatio="xMidYMid slice"><path d="M0 470C300 380 520 610 1200 480V640H0z" fill="#b9d7ea"/><path d="M820 40h260v170H820z" fill="#cbe3bd"/>
<g stroke="#fff" stroke-width="16" fill="none"><path d="M0 250L1200 330M520 0L640 640M860 0L760 640M0 120L1200 60M1010 0L1100 640"/></g>
<g stroke="#f6d98b" stroke-width="20" fill="none"><path d="M430 640L700 0"/></g><g id="pins" fill="#d2542b"></g></svg>
<form><input aria-label="{field}" placeholder="{field}" autocomplete="off"></form><div id="found" hidden></div><script>
const shops = {shops}, box = document.querySelector("#found");
document.querySelector("form").onsubmit = (e) => {{ e.preventDefault(); if (!document.querySelector("input").value.trim()) return;
  box.innerHTML = shops.map(([n, o, a, open]) => `<button><b>${{n}}</b><i class="${{open ? "open" : ""}}">${{o}}</i><i> · ${{a}}</i></button>`).join(""); box.hidden = false;
  document.querySelector("#pins").innerHTML = [[600, 200], [835, 250], [700, 430]].map(([x, y]) => `<path d="M${{x}} ${{y}}c-26-34-22-60 0-60s26 26 0 60z"/><circle cx="${{x}}" cy="${{y - 40}}" r="7" fill="#fff"/>`).join(""); }};
</script>"""

# The played AI. It finds everything in the list of controls that Khubin sends with the picture, as a real one may.
BRAIN = '''
import re
from khubin.core.brain import ScriptedBrain
W, URL = {words!r}, {url!r}
def place(text, name):
    m = re.search(r'^\\S.*? "' + re.escape(name) + r'[^"]*".*? (\\d+) (\\d+)$', text, re.M)
    return m and (int(m[1]), int(m[2]))
def answer(text):
    if at := place(text, W["shops"][1]):
        return f'box {{at[0] - 226}} {{at[1] - 44}} 452 88 "{{W["mark"]}}"\\ndone "{{W["done"]}}"\\n'
    if at := place(text, W["field"]):
        return f'click {{at[0]}} {{at[1]}} "{{W["field"]}}"\\ntype "{{W["types"]}}"\\nkey enter\\nlook\\n'
    return f'url "{{URL}}"\\nlook\\n'
class Brain(ScriptedBrain):
    def __init__(self, system, model="standard", **k):
        super().__init__(answer, first_delay={thinks}, per_line=0.25)
'''


def page(words: dict) -> ThreadingHTTPServer:
    shops = [(n, words["open" if i == 1 else "closed"], words["away"].format(m), i == 1) for i, (n, m) in enumerate(zip(words["shops"], (180, 350, 600)))]
    html = PAGE.format(page=words["page"], field=words["field"], shops=json.dumps(shops, ensure_ascii=False)).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *a: object) -> None:
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def film(desk, folder: Path) -> subprocess.Popen:
    w, h = SIZE
    return subprocess.Popen(["gst-launch-1.0", "-e", "-q", "ximagesrc", "use-damage=false", "show-pointer=true", "!", f"video/x-raw,framerate={FPS}/1", "!", "videoconvert", "!",
                             "videoscale", "method=lanczos", "!", f"video/x-raw,width={w},height={h}", "!", "pngenc", "compression-level=1", "!", "multifilesink", f"location={folder}/%05d.png"],
                            env=desk.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, start_new_session=True)


def gif(folder: Path, out: Path) -> float:
    """One palette for all, and a picture only where something has changed. Returns its length in seconds."""
    names = sorted(folder.glob("*.png"))[:-1]
    some = [Image.open(n).convert("RGB") for n in names[::max(1, len(names) // 8)]]
    strip = Image.new("RGB", (SIZE[0], SIZE[1] * len(some)))
    for i, im in enumerate(some):
        strip.paste(im, (0, SIZE[1] * i))
    palette = strip.quantize(255, dither=Image.Dither.NONE)
    frames, times, before = [], [], None
    for n in names:
        im = Image.open(n).convert("RGB")
        if before is not None and not ImageChops.difference(im, before).getbbox():
            times[-1] += 1000 // FPS
            continue
        before = im
        frames.append(im.quantize(palette=palette, dither=Image.Dither.NONE))
        times.append(1000 // FPS)
    times[-1] += 2500                                   # time to read how it ended, before it begins anew
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=times, loop=0, optimize=False)
    return sum(times) / 1000


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", type=Path)
    ap.add_argument("--language", choices=list(WORDS), default="en")
    ap.add_argument("--desk", default="demo")
    a = ap.parse_args()
    words, server = WORDS[a.language], page(WORDS[a.language])
    desk, _ = start(a.desk, Options(size="2304x1296", scale=2, animations=True, wallpaper="#33475b"))
    app = None
    try:
        close_overview(desk)
        folder = desk.home / ".config/khubin"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "settings.json").write_text(json.dumps({"language": a.language, "listen_on_open": False, "fetch_speech": False, "updates": False,
                                                          "first": {"agreed": 1, "past": [], "done": True}}))
        (folder / "brain.py").write_text(BRAIN.format(words=words, url=f"http://map.localhost:{server.server_port}/", thinks=THINKS))
        desk.spawn(["google-chrome", "about:blank"])                      # its first start on a new desk is slow
        time.sleep(6)
        desk.end([pid for pid, name in desk.processes() if name.startswith("chrome")])
        app = desk.spawn([sys.executable, "-m", "khubin", "run"], log="app", cwd=PROJECT, env={"PYTHONPATH": str(PROJECT)})
        control = None
        for _ in range(300):
            time.sleep(0.1)
            try:
                control = control or Control(desk.dir / "run/khubin/control.sock")
                if control.call("status").get("ready"):
                    break
            except Exception:
                control = None
        assert control, "Khubin did not start"
        control.call("show")
        desk.probe("person", json.dumps([["move", 1500, 900]]))
        time.sleep(2)
        with tempfile.TemporaryDirectory() as t:
            camera = film(desk, Path(t))
            time.sleep(1.2)
            asks = words["asks"]
            for n in range(0, len(asks), 4):                    # pasted piece by piece: the same for every keyboard
                desk.probe("setclip", input=asks[n:n + 4])
                desk.probe("person", json.dumps([["key", "ctrl+v"]]))
            time.sleep(0.5)
            control.call("watch")
            desk.probe("person", json.dumps([["key", "Return"]]))
            until = time.monotonic() + 40
            while time.monotonic() < until and not ((e := control.next_event(1)) and e.name == "task" and e.p.get("state") != "begin"):
                pass
            time.sleep(2.5)
            camera.terminate() if camera.poll() is not None else camera.send_signal(2)
            camera.wait(20)
            long = gif(Path(t), a.out)
        print(f"{a.out}, {a.out.stat().st_size / 1e6:.1f} MB, {long:.0f} s")
    finally:
        if app:
            app.terminate()
        desk.stop()
        server.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
