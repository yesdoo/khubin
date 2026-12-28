"""The core's end of a Service that runs in this process, on the desktop of pretend.py."""
from __future__ import annotations

import io
import json
import os
import threading
import time
from typing import Any, Callable

from PIL import Image

from khubin.driver.service import Service
from khubin.wire import Conn, Reply, WireError, encode

from .pretend import Desk


class Talk:
    """call() asks and waits for the answer, begin() only asks. Our own ui lets the mouse through when it is told to, as long as `ui_answers`."""

    def __init__(self, desk: Desk):
        self.desk, self.gen, self.frame = desk, 0, {}
        self.events: list[tuple[str, dict]] = []
        self.ui_answers = True
        self._news = threading.Condition()
        self._answers: dict[int, dict] = {}
        self._n = 0
        ours_in, theirs_out = os.pipe()
        theirs_in, ours_out = os.pipe()
        self._in, self._out = os.fdopen(ours_in, "rb"), os.fdopen(ours_out, "wb", buffering=0)
        self._its_out = os.fdopen(theirs_out, "wb", buffering=0)
        self.service = Service(Conn(os.fdopen(theirs_in, "rb"), self._its_out), desk.system)
        self._runs, self._listens = (threading.Thread(target=f, daemon=True) for f in (lambda: desk.system.run(self.service.run), self._listen))
        self._runs.start()
        self._listens.start()
        self.hello = self.call("hello", timeout=30)
        self.new_gen()

    def _listen(self) -> None:
        while line := self._in.readline():
            m = json.loads(line)
            m["data"] = self._in.read(m["bin"]) if m.get("bin") else None
            if m.get("e") == "aside" and self.ui_answers:
                self.ui_does(**m["p"])
            with self._news:
                if "e" in m:
                    self.events.append((m["e"], {**m["p"], **({"data": m["data"]} if m["data"] else {})}))
                else:
                    self._answers[m["id"]] = m
                self._news.notify_all()

    def ui_does(self, n: int, on: bool) -> None:
        """What khubin.ui does with this event."""
        self.desk.passing.append(on)
        for w in self.desk.wins:
            if w.kind == "ours":
                w.passes = on
                if on and self.desk.keys_at == w.id:    # it gives the keyboard back as well
                    self.desk.keys_at = self.desk.front_program()
                    self.cast("keyboard", on=False)
        self.cast("aside_done", n=n)

    def _send(self, m: dict) -> None:
        self._out.write(encode(m))

    def cast(self, event: str, **p: Any) -> None:
        self._send({"e": event, "p": p})

    def own(self, *bars: Any, settings: Any = None, glass: Any = None, **more: Any) -> None:
        """These windows are ours. It is known when this returns."""
        self.cast("own", windows=[w.id for w in (*bars, settings, glass) if w], bar=[w.id for w in bars], overlay=glass.id if glass else 0, **more)
        self.call("hello")

    def begin(self, method: str, **p: Any) -> Callable[..., Reply]:
        """Ask. What comes back waits for the answer."""
        self._n += 1
        n = self._n
        self._send({"id": n, "m": method, "p": p})

        def answer(timeout: float = 15) -> Reply:
            with self._news:
                assert self._news.wait_for(lambda: n in self._answers, timeout), f"no answer to {method}"
                m = self._answers.pop(n)
            if not m["ok"]:
                raise WireError(m["err"], m["msg"], m.get("details"))
            r = Reply(m["r"])
            r.data = m["data"]
            return r
        return answer

    def call(self, method: str, timeout: float = 15, **p: Any) -> Reply:
        return self.begin(method, **p)(timeout)

    # ---- as the core does it

    def look(self, **p: Any) -> Reply:
        self.frame = self.call("look", **{"elements": False, **p})
        return self.frame

    def picture(self) -> Image.Image:
        return Image.open(io.BytesIO(self.frame.data)).convert("RGB")

    def at(self, place: tuple[int, int]) -> dict:
        """px of the screen in pixels of the last picture."""
        return {"x": round(place[0] / self.frame["k"]), "y": round(place[1] / self.frame["k"])}

    def _action(self, verb: str, speed: str = "normal", check: bool = True, aimed: bool = False, gen: int | None = None, frame: Any = "last", **a: Any) -> dict:
        a = {"verb": verb, "x": None, "y": None, "x2": None, "y2": None, "n": 1, "text": "", "direction": "", "mods": [], **a}
        return {"gen": self.gen if gen is None else gen, "frame": self.frame.get("frame") if frame == "last" else frame, "a": a, "speed": speed, "check": check, "aimed": aimed}

    def act(self, verb: str, **a: Any) -> Reply:
        return self.call("act", timeout=30, **self._action(verb, **a))

    def acting(self, verb: str, **a: Any) -> Callable[..., Reply]:
        return self.begin("act", **self._action(verb, **a))

    def settle(self, after: str = "click", final: bool = True, **p: Any) -> Reply:
        return self.call("settle", timeout=30, gen=self.gen, after=after, final=final, **p)

    def new_gen(self) -> None:
        self.gen += 1
        self.cast("gen", n=self.gen)

    def of(self, event: str) -> list[dict]:
        with self._news:
            return [p for e, p in self.events if e == event]

    def until(self, what: Callable[[], Any], seconds: float = 5) -> Any:
        with self._news:
            assert self._news.wait_for(what, seconds), f"waited too long; events {[e for e, _ in self.events][-10:]}"
            return what()

    def refusal(self, answer: Callable[[], Any]) -> str:
        """Its code, "" when it was done."""
        try:
            answer()
        except WireError as e:
            return e.code
        return ""

    def quiet(self) -> None:
        """Until all that the person has done so far is judged and told."""
        for w in self.desk.watches:
            w.settled()
        time.sleep(0.05)

    def close(self) -> None:
        """The core goes away, and the driver with it."""
        self._out.close()
        self._runs.join(10)
        assert not self._runs.is_alive(), "the driver does not end"
        self._its_out.close()
        self._listens.join(10)
        self._in.close()
