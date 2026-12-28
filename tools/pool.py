"""Asks 60,000 times in a thread that does not end, with the pool and without it, and tells how much memory each has cost."""
import contextlib
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, ".")
from khubin.driver.mac import session  # noqa: E402


def memory():
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(os.getpid())], capture_output=True, text=True).stdout) / 1024


class Without:
    autorelease_pool = staticmethod(contextlib.nullcontext)


def ask(name, n=60_000):
    def work():
        for _ in range(2000):
            session.is_locked()
        before, t = memory(), time.monotonic()
        for _ in range(n):
            session.is_locked()
        print(f"{name}: {before:.1f} -> {memory():.1f} MB after {n} questions, {1000 * (time.monotonic() - t) / n:.3f} ms each, locked: {session.is_locked()}", flush=True)
    t = threading.Thread(target=work)
    t.start()
    t.join()


real = session.objc
ask("with the pool   ")
session.objc = Without
ask("without it      ")
session.objc = real
ask("with the pool   ")
