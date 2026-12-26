"""How long the pieces take, inside one process."""
import json, os, sys, threading, time, subprocess, faulthandler
faulthandler.dump_traceback_later(80, exit=True)
import numpy as np
def say(what_, **k): print(json.dumps({"probe": what_, **k}, default=str), flush=True)
def spread(ts):
    s = sorted(1000*t for t in ts); return [round(s[len(s)//2],2), round(s[int(len(s)*.95)],2), round(s[-1],2)]
def many(f, n=40):
    out=[]
    for _ in range(n):
        t=time.perf_counter(); f(); out.append(time.perf_counter()-t); time.sleep(0.01)
    return spread(out)
t=time.perf_counter()
from khubin.driver.mac import system, windows, skylight, whose, session, rights, quartz, hotkey, carbon, mainloop, monitors
say("import", s=round(time.perf_counter()-t,2))
from tests.real.mac.core import Window
def work():
    w = Window()
    system.prepare(lambda on: None)
    say("monitors", all=monitors.monitors()); say("allowed", **rights.allowed())
    say("on_screen", ms=many(windows.on_screen), count=len(windows.on_screen()))
    say("list", all=[(s.number, whose.program(s.pid).id, s.layer, s.rect, s.title, s.alpha) for s in windows.on_screen()])
    say("active", ms=many(windows.active), id=windows.active(), window=w.now["id"], front=skylight.front_pid(), key=skylight.key_pid())
    x,y = w.now["pad_at"][0]+40, w.now["pad_at"][1]+40
    say("top_at", ms=many(lambda: windows.top_at(x,y)), id=windows.top_at(x,y), desktop=windows.top_at(1000,500), menu=windows.top_at(300,5), dock=windows.on_dock(512,745), close=windows.closed_by(75,768-230-380-14))
    say("locked", ms=many(session.is_locked), locked=session.is_locked())
    say("about", **system.about())
    s = system.Screen(); s.where()
    t=time.perf_counter(); p=s.grab(); say("first picture", s=round(time.perf_counter()-t,2), shape=p.shape)
    say("grab", ms=many(s.grab)); say("part", ms=many(lambda: s.part((100,100,50,50)), 20))
    c = s._camera()._stream
    time.sleep(2); n0, w0 = c.n, c.words; time.sleep(3); say("silence", pictures=c.n-n0, words=c.words-w0, last_word_ago=round(time.monotonic()-c.heard_at,2))
    px, py = round(x)+100, round(y)+100
    late=[]
    for i in range(40):
        want=(20+(i*5)%200, 200-(i*4)%180, (i*37)%255)
        w.tell("paint:%d,%d,%d"%want); painted=[e for e in w.got() if e["event"]=="painted"][-1]["at"]
        end=time.monotonic()+1
        while time.monotonic()<end:
            v=int(s.grab()[py,px]); got=(v>>16&255,v>>8&255,v&255)
            if all(abs(a-b)<4 for a,b in zip(got,want)): late.append(time.monotonic()-painted); break
            time.sleep(0.001)
        time.sleep(0.05)
    say("from drawing to picture", came=len(late), ms=spread(late) if late else None, last=got, want=want)
    H=quartz.Hands()
    say("naps 2 ms", ms=many(lambda: quartz.nap(0.002))); say("sleep 2 ms", ms=many(lambda: time.sleep(0.002)))
    import Quartz as Q
    say("counter", before=Q.CGEventSourceCounterForEventType(0,10), after=(H.key(0x5A,True,0),H.key(0x5A,False,0),time.sleep(.05),Q.CGEventSourceCounterForEventType(0,10))[-1])
    t=time.perf_counter(); single=s._camera()._single(s._camera()._filter(c.display)[0],1024,768); say("single", s=round(time.perf_counter()-t,3), shape=single.shape)
    d2=[]; a=s.grab().copy(); begun=time.monotonic()
    while time.monotonic()-begun<4:
        b=s.grab(); 
        if not np.array_equal(a,b):
            ys,xs=np.nonzero(a!=b); d2.append((round(time.monotonic()-begun,2),int(xs.min()),int(ys.min()),int(xs.max()),int(ys.max()))); a=b.copy()
        time.sleep(.02)
    say("what moves by itself", count=len(d2), first=d2[:12])
    before={x.number for x in windows.on_screen()}
    H.key(0x37,True,1<<20|8); H.key(0x31,True,1<<20|8); H.key(0x31,False,1<<20|8); H.key(0x37,False,0); time.sleep(1.5)
    say("Spotlight", new=[(x.number,x.pid,whose.program(x.pid),x.layer,x.rect,x.title) for x in windows.on_screen() if x.number not in before], front=(skylight.front_pid(),whose.path(skylight.front_pid())), key=(skylight.key_pid(),whose.path(skylight.key_pid())), overview=session.overview_is_open())
    begun=time.monotonic(); session.leave_overview(); say("left", s=round(time.monotonic()-begun,2), overview=session.overview_is_open())
    w.tell("quit"); system._awake.set(False)
system.run(work); print("run is over", flush=True); sys.exit(7)
