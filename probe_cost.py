"""What the watch costs with a quick mouse, both ways of reading; and the eye of Edge in a field for a key."""
import sys, time, threading
from khubin.driver.own import Own
from khubin.driver.person import Person
from khubin.driver.stop import Stop
from khubin.driver.win import watch as W, send
from khubin.driver.win.ledger import Ledger
from khubin.driver.win.screen import Screen
send.MARK = 0
s = send.Sender(Ledger())
p = Person(Screen(), Stop(), Own(), 1.0, lambda *a, **k: None)
w = W.Watch(p, Own(), lambda: None); w.start(); time.sleep(1)
clock = lambda: (time.thread_time(), time.perf_counter())
for round_ in range(3):
    for name, many in (("one by one", 10**9), ("in one go after the first", 1), ("as it is", 32)):
        W.MANY = many
        count = [0]; real = p.moved
        p.moved = lambda way: (count.__setitem__(0, count[0] + 1), real(way))
        w._inside(lambda: time.sleep(0.8)); time.sleep(0.05)
        for i in range(40): s.send(*[send.mouse(1, 0, 1 if (i + k) % 2 else -1, 0) for k in range(100)])
        a = w._inside(clock).result(5); time.sleep(1.2); b = w._inside(clock).result(5)
        print(f"{name}: {count[0]} moves, processor {1e6 * (b[0] - a[0]) / max(1, count[0]):.1f} us each", flush=True)
        p.moved = real
w.end()
