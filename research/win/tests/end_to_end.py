"""The driver's own side (driver/a11y.py, unchanged) with the new worker behind it: python3 -B end_to_end.py <folder that holds the package>."""
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, sys.argv[1])
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
from tandem.driver import a11y                              # noqa: E402

a11y.COMMAND = [sys.executable, "-B", str(Path(__file__).with_name("fake_worker.py")), sys.argv[1]]
a = a11y.A11y()
a.start()
print("available:", a.available)
ms = []
for _ in range(50):
    t = time.perf_counter()
    found = a.snapshot({"xid": 0x100}, 140, 60)
    ms.append((time.perf_counter() - t) * 1000)
print(len(found), "controls;", "first three:", found[:3])
print(f"snapshot: median {statistics.median(ms):.1f} ms, slowest {max(ms):.1f} ms (with a program that answers at once)")
print("at:", a.at(520, 20), "\nfocused:", a.focused())
t = time.perf_counter()
print("at a place where the program hangs:", a.at(950, 50), f"{(time.perf_counter() - t) * 1000:.0f} ms")
print("and the others go on:", a.at(520, 20).get("name"))
for _ in range(6):
    a.at(950, 50)                                           # all threads of the worker are stuck now
time.sleep(2.5)
print("after it was replaced:", a.at(520, 20).get("name"), a.available)
a.stop()
