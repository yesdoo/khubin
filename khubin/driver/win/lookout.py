"""python -m khubin.driver.win.lookout: watches the person in a process of its own, see driver/lookout.py."""
from __future__ import annotations

from ..lookout import main
from . import system

if __name__ == "__main__":
    raise SystemExit(main(system))
