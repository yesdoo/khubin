"""What accessibility says about a field before, while and after our typing arrives. Prints JSON lines."""
import http.server, json, os, socketserver, subprocess, sys, threading, time, traceback
import HIServices as HI
import Quartz as Q
from khubin.driver.mac import a11y_api as ax
from .core import Core
OUT = "seen"; os.makedirs(OUT, exist_ok=True)

PAGE = """<!doctype html><meta charset=utf-8><title>Arrival</title>
<style>input,textarea,.box{position:absolute;left:40px;width:360px;height:30px;font-size:16px;border:1px solid #888;box-sizing:border-box}</style>
<input id=plain style="top:20px"><input id=phone style="top:60px"><input id=max maxlength=5 style="top:100px">
<textarea id=area style="top:140px;height:60px"></textarea>
<div class=box id=rich contenteditable style="top:210px;height:60px"></div>
<div class=box id=mirror style="top:280px;height:60px">mirror<textarea id=hidden style="width:1px;height:16px;left:3px;top:3px;border:0;opacity:0;padding:0"></textarea></div>
<input id=number type=number style="top:350px"><input id=combo list=l style="top:390px"><datalist id=l><option>Bangkok<option>Berlin</datalist>
<input id=pass type=password style="top:430px"><input id=ro readonly value=fixed style="top:470px">
<button id=freeze style="position:absolute;left:500px;top:20px;height:40px">freeze 2 s</button>
<script>
const all = {}; const say = () => fetch("/said", {method:"POST", body: JSON.stringify(all)});
for (const e of document.querySelectorAll("input,textarea,.box")) { e.addEventListener("input", () => { all[e.id] = e.value ?? e.innerText; say() }) }
phone.addEventListener("input", () => { const n = phone.value.replace(/\\D/g, ""); phone.value = n.slice(0,3) + (n.length > 3 ? "-" + n.slice(3,6) : "") + (n.length > 6 ? "-" + n.slice(6) : "") });
mirror.addEventListener("mousedown", e => { e.preventDefault(); hidden.focus() });
hidden.addEventListener("input", () => { mirror.firstChild.data += hidden.value; hidden.value = "" });
freeze.addEventListener("click", () => setTimeout(() => { const t = Date.now(); while (Date.now() - t < 2000); }, 50));
</script>"""
said = {}

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers(); self.wfile.write(PAGE.encode())
    def do_POST(self):
        global said
        said = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200); self.end_headers()
    def log_message(self, *a): ...

class S(socketserver.ThreadingTCPServer):
    allow_reuse_address = daemon_threads = True

def say(**k): print(json.dumps(k, ensure_ascii=False, default=str), flush=True)

def pid_of(app):
    from AppKit import NSRunningApplication
    f = NSRunningApplication.runningApplicationsWithBundleIdentifier_(app)
    return f[0].processIdentifier() if f else 0

def state(pid):
    t = time.monotonic()
    try:
        el = ax.get(ax.app(pid), "AXFocusedUIElement")
        if el is None: return {"el": None, "ms": round(1000*(time.monotonic()-t),1)}
        s = ax.several(el, ("AXRole", "AXSubrole", "AXSelectedTextRange", "AXNumberOfCharacters", "AXPosition", "AXSize", "AXValue"))
        n = s.get("AXNumberOfCharacters")
        r = {"role": s.get("AXRole"), "sub": s.get("AXSubrole"), "sel": s.get("AXSelectedTextRange"), "n": n, "at": s.get("AXPosition"), "size": s.get("AXSize"), "v": str(s.get("AXValue"))[-50:]}
        if n: r["letters"] = ax.letters(el, 0, int(n))[-50:]
        r["ms"] = round(1000*(time.monotonic()-t),1)
        return r
    except (ax.NoAnswer, ax.NotAllowed) as e:
        return {"no": type(e).__name__, "ms": round(1000*(time.monotonic()-t),1)}

def under(pid):
    p = Q.CGEventGetLocation(Q.CGEventCreate(None)); t = time.monotonic()
    try:
        el = ax.at(ax.app(pid), p.x, p.y)
        r = ax.several(el, ("AXRole", "AXSubrole", "AXPosition", "AXSize")) if el is not None else {}
        r["settable"] = ax.settable(el, "AXValue") if el is not None else None
    except (ax.NoAnswer, ax.NotAllowed) as e:
        r = {"no": type(e).__name__}
    r["ms"] = round(1000*(time.monotonic()-t),1)
    return r

def short(s): return {k: v for k, v in s.items() if k not in ("at", "size", "sub") and v is not None}

def types(d, pid, what, text, x=None, y=None, wait=True):
    """click (screen points), settle as the core does, type, then follow what is said for two seconds"""
    global said
    refused = ""
    if x is not None:
        d.look()
        refused = d.refusal(lambda: d.act("click", **d.at(x, y)))
        if wait: d.call("settle", gen=d.gen, after="click")
    before, below = state(pid), under(pid)
    t = time.monotonic()
    refused2 = d.refusal(lambda: d.act("type", text=text))
    done = time.monotonic(); seen = []; last = None
    while time.monotonic() - done < 2.5:
        s = state(pid); k = {a: b for a, b in s.items() if a != "ms"}
        if k != last: seen.append((round(1000*(time.monotonic()-done)), short(s))); last = k
        time.sleep(0.005)
    say(what=what, refused=[refused, refused2], typing_ms=round(1000*(done-t)), before=before, below=below, after=seen, page=said.get(what.split()[-1]))

FIELDS = {"plain": ("สวัสดี hello", 35), "phone": ("0812345678", 75), "max": ("abcdefgh", 115), "area": ("ab ำผึ้ง 👍🏽", 160), "rich": ("rich text", 230), "mirror": ("captured", 310),
          "number": ("12abc", 365), "combo": ("ban", 405), "ro": ("zzz", 485)}

def web(d, name, id_, command, url):
    subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    begun = time.monotonic()
    for _ in range(200):
        time.sleep(0.1); d.new_gen(); r = d.look(elements=True)
        w = next((w for w in r["windows"] if "Arrival" in w["title"]), None)
        els = [e for e in r["elements"] if e.get("role") in ("text field", "text area", "entry", "field")]
        if w and r["active"] and "Arrival" in r["active"]["title"]: break
    pid = pid_of(id_); say(browser=name, came=round(time.monotonic()-begun, 1), elements=r["elements"][:12])
    # where the page begins: ask the web area
    def area():
        todo = [ax.get(ax.app(pid), "AXFocusedWindow")]
        while todo:
            e = todo.pop(0)
            if e is None: continue
            s = ax.several(e, ("AXRole", "AXPosition", "AXSize"))
            if s.get("AXRole") == "AXWebArea" and s["AXSize"][0] > 300: return s["AXPosition"]
            todo += ax.some(e, "AXChildren", 0, 50) or []
    at = None
    for _ in range(50):
        try: at = area()
        except Exception as e: say(area=repr(e))
        if at: break
        time.sleep(0.1)
    say(area=at, after=round(time.monotonic()-begun, 1))
    if not at: return pid, None
    return pid, at

def cold(d, url, n):
    global said
    said = {}
    subprocess.run(["pkill", "-x", "Google Chrome"]); time.sleep(1.5)
    pid, at = web(d, f"cold {n}", "com.google.Chrome", ["open", "-na", "Google Chrome", "--args", "--no-first-run", "--no-default-browser-check", f"--user-data-dir=/tmp/cold-{n}", url], url)
    if at:
        types(d, pid, "cold plain", "สวัสดี hello", at[0]+150, at[1]+35)
        types(d, pid, "cold area", "second one", at[0]+150, at[1]+160)
    d.look(save=f"{OUT}/cold-{n}.jpg")

def main():
    server = S(("127.0.0.1", 0), H); threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    d = Core(); d.cast("awake", on=True)
    for n in range(4):
        try: cold(d, url, n)
        except Exception: traceback.print_exc()
    subprocess.run(["pkill", "-x", "Google Chrome"]); time.sleep(1.5)
    for name, id_, cmd in (("Chrome", "com.google.Chrome", ["open", "-na", "Google Chrome", "--args", "--no-first-run", "--no-default-browser-check", "--user-data-dir=/tmp/cold-0", url]),
                           ("Safari", "com.apple.Safari", ["open", "-a", "Safari", url])):
        try:
            pid, at = web(d, name, id_, cmd, url)
            if not at: continue
            time.sleep(3)
            for round_ in ("first", "again"):
                for f, (text, y) in FIELDS.items():
                    d.new_gen(); types(d, pid, f"{round_} {f}", text, at[0]+150, at[1]+y)
            d.look(save=f"{OUT}/{name}.jpg")
            for f in ("plain", "area"):                     # the page does not answer for two seconds
                d.new_gen(); d.look(); d.act("click", **d.at(at[0]+540, at[1]+40)); time.sleep(0.15)
                types(d, pid, f"frozen {f}", " late", at[0]+150, at[1]+FIELDS[f][1], wait=False)
        except Exception: traceback.print_exc()
    page = f"{os.getcwd()}/{OUT}/page.txt"; open(page, "w").close()
    subprocess.run(["open", "-a", "TextEdit", page]); time.sleep(4); d.new_gen(); d.look()
    pid = pid_of("com.apple.TextEdit")
    r = d.frame["active"]
    for text in ("สวัสดี “quoted” it's", " more -- text", " teh"):
        types(d, pid, "TextEdit", text, d.frame and 300, 300)
    subprocess.run(["open", "-a", "System Settings"]); time.sleep(6); d.new_gen(); d.look()
    types(d, pid_of("com.apple.systempreferences"), "Settings", "wifi")
    d.act("key", text="cmd+f"); time.sleep(.5)
    types(d, pid_of("com.apple.systempreferences"), "Settings", "wifi")
    d.look(save=f"{OUT}/settings.jpg")
    os._exit(0)
if __name__ == "__main__": main()
