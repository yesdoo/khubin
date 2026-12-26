"""What our own side of the reading costs, without a program: the time per element that is unpacked. python3 -B cost.py"""
import time
from fake_windows import Control
import uia
from uia import T
import uia_tree

kids = [Control(T.BUTTON, f"button number {i}", (i, i, 90, 20)) for i in range(400)]
top = type("Top", (), {"rect": (0, 0, 9999, 9999), "cls": "", "scale": 1.0, "popup": False, "hwnd": 1})()
elements = [uia.Element(k.lend()) for k in kids]
t = time.perf_counter()
nodes = [uia_tree.Node(e, None, top) for e in elements]
a = time.perf_counter()
details = [uia.detail(e) for e in elements]
b = time.perf_counter()
print(f"shape {1e6 * (a - t) / len(kids):.0f} us, detail {1e6 * (b - a) / len(kids):.0f} us per element (both ends are Python here, so Windows will need about half)")
