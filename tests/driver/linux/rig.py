"""A driver on a private virtual desktop, a page that reports every mouse and key event, and somebody else at the mouse."""
from __future__ import annotations

import asyncio
import http.server
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from bench import desk as desks
from khubin.wire import Child, WireError

PROJECT = Path(__file__).resolve().parents[3]
NAME = os.environ.get("KHUBIN_TEST_DESK", "drvtest")

PAGE = """<!doctype html><meta charset=utf-8><title>driver test</title>
<style>*{box-sizing:border-box}body{margin:0;font:16px sans-serif;background:#fff;height:3000px}
button,input,textarea,div{position:absolute}button{background:#e8eaed;border:1px solid #888;border-radius:6px}button:hover{background:#d2d6dc}
#menu{display:none;background:#333;color:#fff;padding:20px}</style>
<button id=a style="left:40px;top:40px;width:120px;height:40px">Alpha</button>
<button id=b style="left:240px;top:40px;width:16px;height:16px"></button>
<button id=c style="left:340px;top:40px;width:120px;height:40px">Gamma</button>
<input id=t style="left:40px;top:120px;width:420px;height:36px" autocomplete=off>
<textarea id=m style="left:40px;top:180px;width:420px;height:120px"></textarea>
<div id=box style="left:40px;top:340px;width:90px;height:60px;background:#39c">box</div>
<div id=drop style="left:300px;top:330px;width:180px;height:120px;border:3px dashed #888">drop</div>
<div id=spin style="left:520px;top:40px;width:30px;height:30px;background:#c33"></div>
<div id=late style="left:520px;top:120px;width:300px;height:200px"></div>
<script>
let n=0;const say=(k,d={})=>fetch('/e',{method:'POST',body:JSON.stringify({n:++n,k,t:Date.now(),...d})});
for(const id of ['a','b','c']){const e=document.getElementById(id);
 for(const k of ['click','dblclick','contextmenu','mousedown','mouseup'])e.addEventListener(k,v=>{if(k=='contextmenu')v.preventDefault();say(k,{id,ctrl:v.ctrlKey,shift:v.shiftKey,detail:v.detail})})}
for(const id of ['t','m'])document.getElementById(id).oninput=e=>say('input',{id,v:e.target.value});
addEventListener('scroll',()=>say('scroll',{y:scrollY}));
addEventListener('keydown',e=>{if(e.ctrlKey||e.altKey||e.key.length>1)say('key',{key:e.key,ctrl:e.ctrlKey,shift:e.shiftKey,alt:e.altKey})});
let g=null;box.onmousedown=e=>{g=[e.clientX-box.offsetLeft,e.clientY-box.offsetTop];say('grab')};
addEventListener('mousemove',e=>{if(g){box.style.left=e.clientX-g[0]+'px';box.style.top=e.clientY-g[1]+'px'}});
addEventListener('mouseup',e=>{if(g){g=null;say('dropped',{x:box.offsetLeft,y:box.offsetTop})}});
const es=new EventSource('/c');es.onmessage=e=>{const r=eval(e.data);say('did',{r:String(r)})};
const place=()=>say('ready',{w:innerWidth,h:innerHeight,sx:screenX,sy:screenY,oh:outerHeight,dpr:devicePixelRatio});
addEventListener('load',()=>setTimeout(place,300));
</script>"""


class Page:
    """Serves PAGE, collects what happens on it, and can run a script in it."""

    def __init__(self) -> None:
        page = self
        self.events: list[dict] = []
        self._orders: list[str] = []
        self._more = threading.Condition()

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                if self.path == "/c":
                    self.send_header("content-type", "text/event-stream")
                    self.end_headers()
                    sent = len(page._orders)
                    try:
                        while True:
                            with page._more:
                                page._more.wait_for(lambda: len(page._orders) > sent, 1)
                            while sent < len(page._orders):
                                self.wfile.write(f"data: {page._orders[sent]}\n\n".encode())
                                sent += 1
                            self.wfile.write(b": still here\n\n")
                            self.wfile.flush()
                    except OSError:
                        return
                self.send_header("content-type", "text/html")
                self.end_headers()
                self.wfile.write(PAGE.encode())

            def do_POST(self):
                e = json.loads(self.rfile.read(int(self.headers["content-length"])))
                e["at"] = time.monotonic()
                page.events.append(e)
                self.send_response(204)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"

    def run(self, js: str) -> None:
        with self._more:
            self._orders.append(js)
            self._more.notify_all()

    def of(self, *kinds: str) -> list[dict]:
        return sorted((e for e in self.events if e["k"] in kinds), key=lambda e: e["n"])

    def value(self, id_: str) -> str:
        """What stands in a field now (events can overtake each other on their way here)."""
        got = [e for e in self.of("input") if e["id"] == id_]
        return got[-1]["v"] if got else ""

    async def until(self, what, seconds: float = 5.0):
        end = time.monotonic() + seconds
        while not (got := what()):
            if time.monotonic() > end:
                raise AssertionError(f"waited too long; last events {str(self.events[-5:])[-1500:]}")
            await asyncio.sleep(0.01)
        return got


class Rig:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict, float]] = []
        self.logs: list[str] = []
        self.gen = 1

    async def start(self, scale: int = 2, size: str = "3840x2160") -> "Rig":
        self.desk, _ = await asyncio.to_thread(desks.start, NAME, desks.Options(size=size, scale=scale))
        await asyncio.to_thread(self.show_windows)      # a new GNOME session begins with the overview, in which every window is drawn small
        await self.start_driver()
        return self

    def show_windows(self) -> None:
        """Close the overview."""
        subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell", "--object-path", "/org/gnome/Shell", "--method",
                        "org.freedesktop.DBus.Properties.Set", "org.gnome.Shell", "OverviewActive", "<false>"],
                       env=self.desk.env, capture_output=True, timeout=15)

    async def start_driver(self) -> None:
        env = {"PYTHONPATH": str(PROJECT), "PYTHONDONTWRITEBYTECODE": "1"}
        self.driver = Child("driver", self.desk.command([sys.executable, "-m", "khubin.driver"], env), on_log=self.logs.append,
                            on_event=lambda e, p, d: self.events.append((e, {**p, **({"data": d} if d else {})}, time.monotonic())))
        await self.driver.start()
        self.hello = await self.driver.call("hello", timeout=30)

    async def stop(self) -> None:
        await self.driver.stop(4)

    async def browser(self, page: Page, *flags: str) -> dict:
        """Open the page, maximised; returns what it says about its place."""
        self.desk.spawn(["google-chrome", "--start-maximized", *flags, page.url])
        await page.until(lambda: page.of("ready"), 25)
        for _ in range(3):                      # the window is still being maximised when the page is ready
            await self.driver.call("settle", gen=self.gen, after="open", final=True, timeout=20)
        n = len(page.of("ready"))
        page.run("place()")
        self.place = (await page.until(lambda: len(page.of("ready")) > n and page.of("ready")))[-1]
        return self.place

    async def look(self, **p) -> dict:
        self.frame = await self.driver.call("look", **p)
        return self.frame

    async def act(self, verb: str, *, timeout: float = 20, speed: str = "normal", check: bool = True, gen: int | None = None, aimed: bool = False, **a) -> dict:
        a = {"verb": verb, "x": None, "y": None, "x2": None, "y2": None, "n": 1, "text": "", "direction": "", "mods": [], **a}
        return await self.driver.call("act", gen=self.gen if gen is None else gen, frame=getattr(self, "frame", {}).get("frame"), a=a, speed=speed, check=check, aimed=aimed, timeout=timeout)

    def at(self, css_x: float, css_y: float) -> dict:
        """A place on the page, in the pixels of the last picture."""
        p, k = self.place, self.frame["k"]
        top = p["sy"] + p["oh"] - p["h"]
        return {"x": round((p["sx"] + css_x) * p["dpr"] / k), "y": round((top + css_y) * p["dpr"] / k)}

    async def show(self, page: Page, js: str) -> None:
        """Run a script in the page, and wait until the screen shows what it did. A busy machine takes its time."""
        n = len(page.of("painted"))
        page.run(f"{js};requestAnimationFrame(()=>requestAnimationFrame(()=>say('painted')));1")
        await page.until(lambda: len(page.of("painted")) > n, 15)
        await asyncio.sleep(0.1)
        await self.driver.call("settle", gen=self.gen, after="click", final=True, person=True, timeout=20)

    async def new_gen(self) -> None:
        self.gen += 1
        self.driver.cast("gen", n=self.gen)

    def of(self, event: str) -> list[dict]:
        return [p for e, p, _ in self.events if e == event]

    async def fails(self, code: str, coro) -> None:
        try:
            await coro
        except WireError as e:
            assert e.code == code, f"{e.code}: {e}"
        else:
            raise AssertionError(f"expected {code}")

    def person(self, *what: str) -> subprocess.Popen:
        """Somebody else at mouse and keyboard, through XTEST like a remote desktop: move:dx,dy  goto:x,y  press:KEYCODE  button:N  sleep:ms"""
        return subprocess.Popen(self.desk.command([sys.executable, str(Path(__file__).with_name("person.py")), *what]))
