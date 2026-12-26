"""Raw answers of UI Automation, for the questions that are open."""
import json, os, sys, time, threading, subprocess, tempfile, faulthandler, statistics
from pathlib import Path
faulthandler.enable()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from tests.real import names_desk as desk
from khubin.driver.win import names_com as com, names_uia as uia, names_windows as windows, programs, programs_list, reader, names_tree as tree
from khubin.driver import a11y
windows.real_pixels(); com.begin()
from khubin.driver.win.names_api import winmm; winmm.timeBeginPeriod(1)
T0=time.monotonic()
def say(*a): print(f"[{time.monotonic()-T0:6.1f}]", *a, flush=True)
TYPES={v:k for k,v in vars(uia.T).items() if k.isupper()}
c=uia.Client()
def ms(f, n=5):
    out=[]; r=None
    for _ in range(n):
        t=time.perf_counter()
        try: r=f()
        except Exception as e: r=repr(e)
        out.append(round((time.perf_counter()-t)*1000,1))
    return r, out
def dump(h, most=6, top=None, limit=90):
    count=[0]
    def go(e, d):
        if count[0]>limit: return
        count[0]+=1
        try: x=uia.detail(c.again(e))
        except Exception as ex: say("  "*d, repr(ex)); return
        say("  "*d, TYPES.get(x.type,x.type), repr(x.name[:50]), x.box, "off" if x.offscreen else "", x.cls, x.framework, x.aria, "foc" if x.focusable else "")
        if d<most:
            t=time.perf_counter()
            try: kids=c.children(e)
            except Exception as ex: say("  "*d, "CHILDREN", repr(ex), round((time.perf_counter()-t)*1000)); return
            for k in kids: go(k, d+1)
    t=time.perf_counter()
    try: e=c.window(h)
    except Exception as ex: say("WINDOW", repr(ex), round((time.perf_counter()-t)*1000)); return
    go(e,0)
def limited(name, f, seconds):
    say("=====", name)
    err=[]
    def run():
        com.begin()
        try: f()
        except BaseException:
            import traceback; err.append(traceback.format_exc())
    t=threading.Thread(target=run, daemon=True); t.start(); t.join(seconds)
    if t.is_alive(): say(name, "NOT FINISHED"); faulthandler.dump_traceback(file=sys.stdout, all_threads=True)
    for e in err: say(e)

def menus():
    for argv, a, b in ((["explorer.exe", r"C:\Windows"], .6,.6), (["notepad.exe"], .5,.5)):
        h=desk.opened(argv); time.sleep(2); x,y,w_,h_=windows.visible_rect(h)
        desk.click(x+a*w_, y+b*h_, right=True); time.sleep(1.5)
        for p,r in windows.popups(h):
            say("POPUP", windows.class_of(p), r); dump(p)
        desk.press(0x1b); time.sleep(.3); desk.press(0x1b); desk.close(h)
def explorer_menu():
    h=desk.opened(["explorer.exe", r"C:\Windows"]); time.sleep(3); x,y,w_,h_=windows.visible_rect(h)
    desk.click(x+.62*w_, y+.6*h_, right=True); time.sleep(2)
    for p,r in windows.popups(h): say("POPUP", windows.class_of(p), r); dump(p, 9)
    desk.press(0x1b); time.sleep(.3); desk.press(0x1b); desk.close(h)
def open_page(exe, n, extra=()):
    from tests.real.names_pages import PAGES
    folder=Path(tempfile.mkdtemp()); (folder/f"{n}.html").write_text(PAGES[n],"utf-8"); opts=["--no-first-run",f"--user-data-dir={folder/'p'}"]
    if "firefox" in exe:
        (folder/"p").mkdir(); (folder/"p"/"user.js").write_text('user_pref("termsofuse.bypassNotification", true);user_pref("browser.preonboarding.enabled", false);user_pref("browser.aboutwelcome.enabled", false);user_pref("datareporting.policy.dataSubmissionPolicyBypassNotification", true);user_pref("browser.shell.checkDefaultBrowser", false);')
        opts=["-no-remote","-profile",str(folder/"p")]
    h=desk.opened([exe,*opts,(folder/f"{n}.html").as_uri()]); t=time.monotonic()
    while "Khubin" not in windows.title_of(h) and time.monotonic()-t<20: time.sleep(.1)
    return h
CHROME=r"C:\Program Files\Google\Chrome\Application\chrome.exe"; EDGE=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"; FF=r"C:\Program Files\Mozilla Firefox\firefox.exe"
def lengths():
    from khubin.driver.win.names_com import method, PTR
    class Walk(uia.TreeWalker):
        __slots__=()
        GetLastChildElementBuildCache = method(11, PTR, PTR, gives=lambda: uia.Element)
        GetFirstChildElementBuildCache = method(10, PTR, PTR, gives=lambda: uia.Element)
    c.walker=c.walker.query(Walk)
    def what(e): return e and (TYPES.get(e.get_CachedControlType()), e.get_CachedName()[:20], e.get_CachedBoundingRectangle(), "off" if e.get_CachedIsOffscreen() else "")
    for exe in (CHROME, EDGE, FF):
        for n in ("small","boxes","huge"):
            h=open_page(exe, n); say("==", os.path.basename(exe), n)
            # the first questions wake it, then only small ones
            def doc():
                level=[c.window(h)]
                for _ in range(12):
                    nxt=[]
                    for e in level:
                        for k in c.children(e):
                            if k.get_CachedControlType()==uia.T.DOCUMENT and not k.get_CachedIsOffscreen(): return k
                            nxt.append(k)
                    level=nxt
            for wait in (0, 1.5, 3):
                time.sleep(wait)
                d,m=ms(doc,1)
                if not d or isinstance(d,str): say("no doc", d, m); continue
                last,ml=ms(lambda: c.walker.GetLastChildElementBuildCache(d,c.all),2)
                say("  doc",what(d),m,"view",ms(lambda: c.again(d,c.length).value(uia.P.VIEW_SIZE),1),"last",what(last) if not isinstance(last,str) else last,ml)
                if last and not isinstance(last,str):
                    l2,m2=ms(lambda: c.walker.GetLastChildElementBuildCache(last,c.all),1); say("     its last", what(l2) if not isinstance(l2,str) else l2, m2)
            first,mf=ms(lambda: c.walker.GetFirstChildElementBuildCache(d,c.all),1)
            def steps():
                e=first; k=0
                while e and k<40: e=c.next(e); k+=1
                return k
            say("  40 steps", ms(steps,3))
            def par():
                from concurrent.futures import ThreadPoolExecutor
                x,y,w_,h_=d.get_CachedBoundingRectangle()
                with ThreadPoolExecutor(8,initializer=com.begin) as ex: return len(list(ex.map(lambda i: c.at(x+60,y+20+i*14), range(40))))
            def seq():
                x,y,w_,h_=d.get_CachedBoundingRectangle(); return len([c.at(x+60,y+20+i*14) for i in range(40)])
            say("  40 points one by one", ms(seq,3), "eight at a time", ms(par,3))
            node=tree.Node(d,None,tree.Top(h,windows.visible_rect(h),1.0)); node.web=node.long=True; node.up=None
            def sight():
                r=tree.Reader(c,tree.Hands(),[],time.monotonic()+3); r.count=0; return len(r._in_sight(node))
            say("  in sight", ms(sight,4))
            desk.close(h)
def at2022():
    a=a11y.A11y([sys.executable,"-m","khubin.driver.win.reader"]); a.start(); a.wait_ready(10); a.in_use(True)
    h=open_page(CHROME,"small"); time.sleep(3)
    for _ in range(3): got=a.snapshot({"xid":h},3000); time.sleep(.3)
    for e in got:
        if e["name"] in ("Delete account","I agree","Password","A link"): say(e, ms(lambda: a.at(e["x"]+e["w"]//2,e["y"]+e["h"]//2),3), "window", windows.top_at(e["x"]+e["w"]//2,e["y"]+e["h"]//2)==h)
    d=next((e for e in got if e["name"]=="Delete account"),None)
    if d:
        x=c.at(d["x"]+d["w"]//2,d["y"]+d["h"]//2); time.sleep(.05); x=c.at(d["x"]+d["w"]//2,d["y"]+d["h"]//2); say(uia.detail(x))
    desk.close(h)
def hang():
    from tests.real.test_win_names import HEAD
    a=a11y.A11y([sys.executable,"-X","faulthandler","-m","khubin.driver.win.reader"]); a.start(); a.wait_ready(10); a.in_use(True)
    calm=desk.opened(["notepad.exe"]); f=Path(tempfile.mkdtemp())/"it.py"
    f.write_text(HEAD+'h = top("It hangs"); part("BUTTON", "OK", 0, 20, 20, 100, 28, h); u.UpdateWindow(h); time.sleep(20)',"utf-8")
    h=desk.opened([sys.executable,str(f)],"It hangs"); T=time.monotonic(); x,y,w_,h_=windows.visible_rect(h)
    for i in range(14):
        say(round(time.monotonic()-T,1), "hangs", windows.hangs(h), "pid", a._worker and a._worker.proc.pid, "it", ms(lambda: len(a.snapshot({"xid":h})),1), "at", ms(lambda: a.at(x+60,y+60),1), "focused", ms(lambda: a.focused(),1), "calm", ms(lambda: len(a.snapshot({"xid":calm})),2)); time.sleep(.5)
    desk.close(calm)
def profile():
    hands=tree.Hands()
    for argv in (["explorer.exe", r"C:\Windows"],):
        h=desk.opened(argv); time.sleep(4)
        for round_ in range(3):
            r=tree.Reader(c,hands,[tree.Top(h,windows.visible_rect(h),1.0)],time.monotonic()+3); log=[]; real=r._below; t0=time.perf_counter()
            def below(n):
                a=time.perf_counter(); k=real(n); log.append((round((a-t0)*1000,1),round((time.perf_counter()-t0)*1000,1),TYPES.get(n.type),n.name[:22],n.ref.get_CachedClassName()[:24],len(k))); return k
            r._below=below; r.read(); total=round((time.perf_counter()-t0)*1000)
            say("round",round_,"nodes",len(r.nodes),"questions",len(log),"ms",total)
        for x in sorted(log): say("  ",x)
        # one at a time: what each costs by itself
        import collections
        cost=collections.Counter(); n_=collections.Counter()
        for n in r.nodes:
            t=time.perf_counter()
            try: c.children(n.ref)
            except Exception: continue
            cost[TYPES.get(n.type)+" "+n.ref.get_CachedClassName()[:20]]+=(time.perf_counter()-t)*1000; n_[TYPES.get(n.type)+" "+n.ref.get_CachedClassName()[:20]]+=1
        say("alone", [(k,round(v,1),n_[k]) for k,v in cost.most_common(25)])
        desk.close(h)
ELECTRON = """const { app, BrowserWindow } = require('electron')
const say = (text) => require('fs').appendFileSync(process.env.PROBE_LOG, text + '\\n')
app.on('accessibility-support-changed', (_, on) => say('changed to ' + on))
app.whenReady().then(() => {
  new BrowserWindow({ width: 900, height: 700 }).loadFile('page.html')
  say('begins with ' + app.accessibilitySupportEnabled)
})
"""
OLD = """
import ctypes as C, sys, time, faulthandler
faulthandler.enable()
from khubin.driver.win import names_com as com, names_uia as uia, names_tree as tree, names_windows as windows
from khubin.driver.win.names_com import FUNC, INT, PTR, VARIANT, IUnknown
which = sys.argv[1]; windows.real_pixels(); com.begin()
def call_as(index, takes, gives, keep):
    kind = FUNC(INT, PTR, *takes, PTR); place = index * 8
    def call(self, *args):
        f = kind(PTR.from_address(PTR.from_address(self.ptr).value + place).value)
        if keep: given = [a.ptr if isinstance(a, IUnknown) else a for a in args]
        else: args = given = [a.ptr if isinstance(a, IUnknown) else a for a in args]
        box = PTR(); hr = f(self.ptr, *given, C.byref(box))
        if hr < 0: raise com.ComError(hr, str(index))
        return gives()(box.value) if box.value else None
    return call
u = com.create(uia.CUIAutomation8, uia.IUIAutomation2)
by_value = call_as(23, (INT, VARIANT), lambda: uia.Condition, True)
both = call_as(25, (PTR, PTR), lambda: uia.Condition, which != "given back too early")
windows_ = [h for h in windows.clients() if windows.is_shown(h)]
print("windows", len(windows_), flush=True)
for n in range(400):
    make = (lambda p, v: by_value(u, p, v)) if which == "by value" else (lambda p, v: u.CreatePropertyCondition(p, C.byref(v)))
    a = u.CreateTrueCondition()
    c = both(u, a, make(uia.P.OFFSCREEN, com.variant(False)))
    e = u.ElementFromHandleBuildCache(windows_[n % len(windows_)], REQ) if n else None
    if not n:
        REQ = u.CreateCacheRequest(); REQ.AddProperty(uia.P.NAME); continue
    found = e.FindAllBuildCache(4, c, REQ); k = found.get_Length() if found else 0
    if n in (1, 2, 5, 20, 100, 399): print("round", n, "found", k, flush=True)
print("FINE", flush=True)
"""
def lifetimes():
    f=Path("old_way.py"); f.write_text(OLD,"utf-8")
    calm=desk.opened(["notepad.exe"]); 
    for which in ("given back too early","by value","as it is now"):
        r=subprocess.run([sys.executable,"-X","faulthandler",str(f),which],capture_output=True,text=True,timeout=120,env={**os.environ,"PYTHONPATH":os.getcwd()})
        say("===", which, "code", hex(r.returncode&0xffffffff)); say(r.stdout[-300:].replace("\n"," | ")); say(r.stderr[:1200])
    desk.close(calm)
def electron():
    import shutil
    from tests.real.names_pages import PAGES
    folder=Path(tempfile.mkdtemp()); (folder/"package.json").write_text('{"name": "probe", "main": "main.js"}'); (folder/"main.js").write_text(ELECTRON); (folder/"page.html").write_text(PAGES["small"],"utf-8")
    a=a11y.A11y([sys.executable,"-m","khubin.driver.win.reader"]); a.start(); a.wait_ready(10); a.in_use(True)
    for version in ("38.8.6","43.10.1"):
        log=folder/f"{version}.txt"; before=set(windows.clients())
        proc=subprocess.Popen([shutil.which("npx") or "npx","--yes",f"electron@{version}",str(folder)],env={**os.environ,"PROBE_LOG":str(log)},stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x08000000)
        h=desk.comes(before,240)
        if not h: say(version,"no window"); continue
        time.sleep(2); desk.activate(h); t=time.monotonic(); got=[]
        while time.monotonic()-t<10:
            got=a.snapshot({"xid":h},450)
            if any(e["name"]=="A link" for e in got): break
            time.sleep(.05)
        for _ in range(10):
            got=a.snapshot({"xid":h},450); time.sleep(.2)
            e=next((e for e in got if e["name"]=="Name"),None)
            if e: a.at(e["x"]+9,e["y"]+9)
            a.focused()
        say(version,"after s",round(time.monotonic()-t,1),windows.title_of(h),len(got),"; ".join(f"{e['role']}:{e['name']}[{e['state']}]" for e in got)); time.sleep(3)
        say("  it says", log.read_text().splitlines() if log.exists() else None)
        desk.close(h)

def tabs():
    from khubin.driver.win import names_terminals as nt
    h=desk.here(); P=h.programs(); cmd=next(p for p in P.values() if p.english=="Command Prompt")
    for i in range(12):
        before=set(windows.clients()); h.start(cmd); w=desk.comes(before,10); T=time.monotonic(); seen=None
        while time.monotonic()-T<3:
            s=[(x,os.path.basename(programs_list.path_of(x))) for x in nt.shells_of(w)]
            if s!=seen: say(i, round((time.monotonic()-T)*1000), windows.title_of(w), s, h.owners(desk.describe(w),P) if desk.describe(w) else None); seen=s
            time.sleep(.02)
        all_=nt.processes(); 
        if seen and seen[0][1].lower()!="cmd.exe":
            for pid,q in all_.items():
                if q.name in("cmd","openconsole","conhost","windowsterminal") : say("    ",pid,q)
            say("   join", nt.join(seen[0][0]))
        desk.close(w)

def hours():
    import psutil
    a=a11y.A11y([sys.executable,"-m","khubin.driver.win.reader"]); a.start(); a.wait_ready(10); a.in_use(True)
    n=desk.opened(["notepad.exe"]); b=open_page(CHROME,"small"); q=psutil.Process(a._worker.proc.pid); T=time.monotonic(); k=0
    while time.monotonic()-T<240:
        for h in (n,b): a.snapshot({"xid":h},400); a.at(400,300); a.focused()
        k+=1
        if k%100==0: say(k, "rounds", round(q.memory_info().private/1e6,1),"MB",q.num_handles(),"handles",q.num_threads(),"threads, cpu s",round(sum(q.cpu_times()[:2]),1))
    a.in_use(False); time.sleep(1); c0=sum(q.cpu_times()[:2]); time.sleep(10); say("at rest: cpu ms in 10 s", round((sum(q.cpu_times()[:2])-c0)*1000)); a.in_use(True); time.sleep(1); c0=sum(q.cpu_times()[:2]); time.sleep(10); say("in use, nobody asks: cpu ms in 10 s", round((sum(q.cpu_times()[:2])-c0)*1000))
    say("same process", q.is_running()); desk.close(n); desk.close(b)

def ffs():
    a=a11y.A11y([sys.executable,"-m","khubin.driver.win.reader"]); a.start(); a.wait_ready(10); a.in_use(True)
    for i in range(7):
        h=open_page(FF,"boxes"); T=time.monotonic(); last=None; ok=None
        while time.monotonic()-T<40:
            t0=time.monotonic(); got=a.snapshot({"xid":h},450); d=time.monotonic()-t0
            k=(len(got), any(e["name"]=="A link" for e in got), a._worker and a._worker.proc.pid)
            if k!=last: say(i, round(t0-T,1), k, round(d*1000), "front", desk.user32.GetForegroundWindow()==h, "hangs", windows.hangs(h)); last=k
            if k[1]: ok=ok or t0-T
            if ok and time.monotonic()-T>ok+3: break
            time.sleep(.05)
        if not ok:
            for r_ in range(2):
                r=tree.Reader(c,tree.Hands(),[tree.Top(h,windows.visible_rect(h),1.0)],time.monotonic()+3).read()
                say("   mine", len(r.nodes), [(n.name[:20],n.box,len(n.kids)) for n in r.nodes if n.type==uia.T.DOCUMENT]); time.sleep(1)
        desk.close(h)
for n,(f,s) in {"ffs":(ffs,400)}.items():
    if not sys.argv[1:] or n in sys.argv[1:]: limited(n,f,s)
os._exit(0)
