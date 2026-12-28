"""Checks that drive the real desktop of a throw-away machine: they click, type and take pictures. Never on a computer that somebody uses."""
import os

if os.environ.get("KHUBIN_REAL_DESKTOP") != "yes":
    raise SystemExit("this drives the mouse and the keyboard of this computer. On a machine that nobody uses: KHUBIN_REAL_DESKTOP=yes")
