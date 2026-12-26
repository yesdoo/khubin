"""Somebody else's hand, without our mark: that is how a remote desktop comes in. python -m tests.real.win.person, then one line for each deed. It
answers when it has done it, on the clock that all processes share."""
from __future__ import annotations

import json
import sys
import time

from khubin.driver.win import send
from khubin.driver.win.ledger import Ledger
from khubin.driver.win.strokes import NAMED

send.MARK = 0
F24 = NAMED["F24"]


def main() -> None:
    s = send.Sender(Ledger())
    tap = lambda *names: (*(send.key(NAMED[n] if n in NAMED else send.Stroke(ord(n), 0), True) for n in names), *(send.key(NAMED[n] if n in NAMED else send.Stroke(ord(n), 0), False) for n in reversed(names)))
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        m = json.loads(line)
        what = m["do"]
        events = {"move": lambda: [send.mouse(1, 0, 40, 0)], "tremble": lambda: [send.mouse(1, 0, 1, 0)], "button": lambda: [send.mouse(0x20), send.mouse(0x40)],
                  "click": lambda: [send.moved(*m["at"]), send.mouse(2), send.mouse(4)], "wheel": lambda: [send.mouse(0x800, 120)], "key": lambda: tap("F24"),
                  "escape": lambda: tap("Escape"), "keys": lambda: tap(*m["keys"]), "down": lambda: [send.key(NAMED[m["key"]], True)],
                  "up": lambda: [send.key(NAMED[m["key"]], False)]}[what]()
        before = time.monotonic()
        s.send(*events)
        print(json.dumps({"did": what, "at": before}), flush=True)


if __name__ == "__main__":
    main()
