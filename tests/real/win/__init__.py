"""The driver on a real Windows, as the core uses it. Moves the mouse, types and opens windows: only for a throw-away machine.

    set KHUBIN_REAL_DESKTOP=yes
    python -m tests.real.win.driver out [names of checks]      the whole driver process: hello, look, act
    python -m tests.real.win.hands out                         how quickly the hands stop while the driver computes
"""
import os

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    raise SystemExit("this drives the real mouse and keyboard: only on a throw-away machine, with KHUBIN_REAL_DESKTOP=yes")
