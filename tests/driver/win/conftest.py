"""The folder of Windows, tried on every computer against the imitation in fake.py. A real one is asked in tests/real/win."""
import time

import pytest

from khubin.driver.mouse import Mouse
from khubin.driver.own import Own
from khubin.driver.person import Person
from khubin.driver.stop import Stop
from khubin.driver.system import Monitor
from khubin.driver.win import reach, screen, send, strokes
from khubin.driver.win.hand import Hand
from khubin.driver.win.keyboard import Keyboard
from khubin.driver.win.ledger import Ledger
from khubin.driver.win.watch import Watch

from . import fake


class Desk:
    """Hands and eyes as the driver has them, with the page of memory between them. person_... of `w` is somebody else."""

    def __init__(self, w: fake.Windows) -> None:
        self.w, self.ledger, self.stop, self.own, self.told = w, Ledger(), Stop(), Own(), []
        self.screen = screen.Screen()
        self.screen.use(Monitor(0, 0, 0, 1920, 1080, 1.0))
        self.person = Person(screen.Screen(), self.stop, self.own, 1.0, lambda what, **p: self.told.append((what, *p.values())))
        self.watch = Watch(self.person, self.own, lambda: None, self.ledger)
        self.keyboard = Keyboard(self.screen, self.stop, lambda: self.person.modifier_at)
        self.hand = Hand(self.screen)
        self.mouse = Mouse(self.screen, self.hand, self.stop, self.keyboard, self.own)
        self.g = 0

    def new(self, moves: bool = True) -> int:
        self.g += 1
        self.stop.newer(self.g)
        self.person.arm(True, moves)
        self.person._armed_at -= 1              # what comes next comes well after it
        return self.g

    def after(self, seconds: float = 0.06) -> list[tuple]:
        """What has been told since the last time."""
        time.sleep(seconds)
        told, self.told[:] = self.told[:], []
        return told

    def program(self, *a, **more) -> int:
        self.w.front = self.w.window(0, 0, 1900, 1000, **more)
        return self.w.front

    def typed(self) -> str:
        """The text that has gone out, put together again."""
        out = b""
        for e in (e for batch in self.w.sent for e in batch):
            assert e["mark"] & 0xFFFF0000 == send.MARK
            if e.get("flags", 0) & 4 and not e["up"]:
                out += e["scan"].to_bytes(2, "little")
            elif e.get("vk") in (0x0D, 0x09) and not e["up"]:
                out += {0x0D: "\n", 0x09: "\t"}[e["vk"]].encode("utf-16-le")
        return out.decode("utf-16-le")

    def keys(self) -> list[str]:
        name = {s.vk: n for n, s in strokes.NAMED.items() if n not in ("XF86AudioPause", "KP_Enter")} | {s.vk: c for c, s in strokes.US.items() if not s.shift}
        return [("-" if e["up"] else "+") + name.get(e["vk"], hex(e["vk"])) for batch in self.w.sent for e in batch if e.get("vk")]

    def buttons(self) -> list[int]:
        return [e["mouse"] & 0x7E for b in self.w.sent for e in b if e.get("mouse", 0) & 0x7E]


@pytest.fixture
def d(monkeypatch):
    w = fake.install(monkeypatch)
    for cached in (send.sender, reach.our_level):
        cached.cache_clear()
    reach._known.clear()
    reach._session = -1e9, False
    monkeypatch.setattr(screen, "_our_ui", None)
    monkeypatch.setattr(screen, "_used", None)
    desk = Desk(w)
    monkeypatch.setattr(send, "ledger_of", lambda pid: desk.ledger)
    desk.watch.start()
    assert desk.watch._ready.wait(2) and desk.watch.sees()
    desk.new()
    yield desk
    desk.watch.end()
    desk.watch.join(2)
    assert not desk.watch.is_alive()
    send.sender.cache_clear()
    reach.our_level.cache_clear()
