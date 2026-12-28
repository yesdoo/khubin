"""Only for this trial: this Windows opens again by itself after it was locked. What does the driver say meanwhile?"""
import ctypes, time
from khubin.driver.win import reach, windows
def watch(seconds):
    t, last = time.monotonic(), None
    while time.monotonic() - t < seconds:
        now = reach.locked(), windows.class_of(windows.front())
        if now != last: print(f"  {time.monotonic() - t:6.2f}", now, flush=True)
        last = now; time.sleep(0.03)
print("at first"); watch(1)
for i in range(3):
    print("LockWorkStation", ctypes.windll.user32.LockWorkStation(), flush=True); watch(12)
