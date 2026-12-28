"""The microphone goes with the lock screen of a real Mac or Windows (the one of Ubuntu: tests/driver/linux/test_lock.py). Nobody can unlock a Windows from
here, so there it has to be the last thing that is done."""
import subprocess
import sys

import pytest

from tests.test_app import running  # noqa: F401  (a fixture)
from tests.test_locked import follows


def screen_saver():
    subprocess.run(["open", "-a", "ScreenSaverEngine"], check=True, timeout=20)


def end_of_it():
    subprocess.run(["killall", "ScreenSaverEngine"], check=True, timeout=20)


def dark():
    subprocess.run(["pmset", "displaysleepnow"], check=True, timeout=20)


def bright():
    subprocess.run(["caffeinate", "-u", "-t", "2"], check=True, timeout=20)


def windows():
    import ctypes
    assert ctypes.windll.user32.LockWorkStation()


WAYS = {"darwin": [(screen_saver, end_of_it), (dark, bright)], "win32": [(windows, None)]}


@pytest.mark.parametrize("lock, unlock", WAYS.get(sys.platform, []), ids=lambda f: f.__name__ if f else "")
async def test_the_microphone_goes_with_the_screen(running, monkeypatch, lock, unlock):  # noqa: F811
    took = await follows(running, monkeypatch, [sys.executable, "-m", "khubin.driver"], lock, unlock)
    print(f"\n{lock.__name__}: a question takes {took[0]} ms, and {took[1]} ms while it is locked")
    assert max(took) < 50
