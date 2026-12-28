"""python -m khubin.driver.mac.watcher: the watch over the person, see driver/lookout.py."""
from ..lookout import main
from . import system

if __name__ == "__main__":
    raise SystemExit(main(system))
