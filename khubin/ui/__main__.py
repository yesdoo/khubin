"""The face of Khubin, started by the core as `python -m khubin.ui`: the bar, the drawings, the settings window."""
from __future__ import annotations

import os
import threading
from functools import partial

from .. import wire
from .app import App
from .system import Kit, load, log


def listen(conn: wire.Conn, kit: Kit, app: App) -> None:
    try:
        for m, _data in conn.messages():
            kit.soon(partial(app.from_core, m))
    except ValueError as e:
        log(f"the core's messages broke off: {e}")
    kit.quit()                              # the core is gone, and so are we


def main() -> int:
    conn = wire.Conn()                      # first of all: from here on nothing else can write to the core's pipe
    system = load()
    try:
        kit = system.Kit()
    except RuntimeError as e:
        log(str(e))
        return 1

    def begin() -> None:
        app = App(conn, kit, system)
        threading.Thread(target=listen, args=(conn, kit, app), daemon=True, name="wire").start()

    return kit.run(begin)


if __name__ == "__main__":
    # Not sys.exit: the thread that listens to the core may still wait for it, and Python would then end with a crash report.
    os._exit(main())
