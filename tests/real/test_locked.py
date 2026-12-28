"""The microphone goes with the lock screen of a real Mac or Windows; for that of Ubuntu see tests/driver/linux/test_lock.py.

    KHUBIN_REAL_DESKTOP=yes python -m pytest -s tests/real/test_locked.py

On Windows it has to be the last thing that is done: nobody can unlock it from there."""
import subprocess
import sys
import time

import pytest

from tests.test_app import running  # noqa: F401  (a fixture)
from tests.test_locked import follows


def run(*command):
    subprocess.run(command, check=True, timeout=20)


def screen_saver():
    run("open", "-a", "ScreenSaverEngine")


def a_key():
    import Quartz as Q
    for down in (True, False):
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateKeyboardEvent(None, 56, down))         # Shift


def dark():
    run("pmset", "displaysleepnow")


def bright():
    run("caffeinate", "-u", "-t", "2")


def saver_of_windows():
    import ctypes
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as desktop:
        winreg.SetValueEx(desktop, "SCRNSAVE.EXE", 0, winreg.REG_SZ, r"C:\Windows\System32\scrnsave.scr")
    user32 = ctypes.windll.user32
    user32.SystemParametersInfoW(0x11, 1, None, 3)      # SPI_SETSCREENSAVEACTIVE
    user32.PostMessageW(user32.GetForegroundWindow() or 0xFFFF, 0x112, 0xF140, 0)           # WM_SYSCOMMAND, SC_SCREENSAVE


def its_end():
    run("taskkill", "/F", "/IM", "scrnsave.scr")


def windows():
    import ctypes
    assert ctypes.windll.user32.LockWorkStation()
    time.sleep(3)
    from khubin.driver.win import reach
    if not reach.locked():
        pytest.skip("this account opens again by itself, as on GitHub's Windows 11")


WAYS = {"darwin": [(screen_saver, a_key), (dark, bright)], "win32": [(saver_of_windows, its_end), (windows, None)]}


@pytest.mark.parametrize("lock, unlock", WAYS.get(sys.platform, []), ids=lambda f: f.__name__ if f else "")
async def test_the_microphone_goes_with_the_screen(running, monkeypatch, lock, unlock):  # noqa: F811
    took = await follows(running, monkeypatch, [sys.executable, "-m", "khubin.driver"], lock, unlock)
    print(f"\n{lock.__name__}: a question takes {took[0]} ms, and {took[1]} ms while it is locked")
    assert took[0] < 50 and took[1] < 500, "on GitHub's machines the processor also draws the screen saver"
