"""One task with Khubin: make the request, play the person's part, watch until it is over, check the end state.

Nothing in here waits without a limit. Whatever Khubin does or does not do, `play` returns.
"""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

from khubin.core.actions import TOUCHING
from khubin.wire import WireError

from .control import GONE, Control, Event
from .tasks import Later, Task
from .world import Confirm, Deed, World

THINK = 0.7                 # seconds the person needs to answer a question
SILENCE = 15.0              # how long nobody answers in the tasks where the person has left the room
SETTLE = 4.0                # seconds the last changes may take to reach files and websites
MAX_QUESTIONS = 4
MAX_CONFIRMS = 12           # the most a task needs is three
DRAWING = {"circle", "box", "arrow", "text", "draw"}
TALK = ("say", "resume")    # what the person still does when it is done early
LOOKING = 0.05              # seconds between two looks whether the moment for the person's next deed has come


def usual_picture() -> str:
    """The size of the pictures that Khubin works with when it is not told another one."""
    from khubin.core.session import PICTURE
    return f"{PICTURE[0]}x{PICTURE[1]}"


class Play:
    """`picture` is the size of the pictures that Khubin's coordinates refer to."""

    def __init__(self, task: Task, world: World, control: Control, folder: Path, picture: tuple[int, int] | None = None, name: str = ""):
        self.task, self.w, self.control, self.folder, self.name = task, world, control, folder, name or task.id
        picture = picture or tuple(map(int, usual_picture().split("x")))
        self.k = max(world.screen.size[0] / picture[0], world.screen.size[1] / picture[1], 1)    # screen px per image px
        self.events: list[dict] = []            # everything that happened, for the story of this run
        self.ended: dict | None = None          # what its last `task` event said
        self.ended_at = 0.0
        self.problem = ""                       # why the play was broken off
        self.steps = 0
        self.waited = 0.0                       # seconds it had to wait for the person
        self.asked_at = 0.0                     # when the last request was made
        self.said: list[str] = []
        self._todo: list[tuple[float, object]] = []     # (when, what to do)
        self._later: list[Later] = list(task.later)
        self._biding = False                    # the person's next deed is on the list, for a little later: whatever follows it has to wait
        self._begun = time.time()

    # ---------------------------------------------------------------- the play

    def run(self) -> None:
        if "teach" in self.task.tags:
            self.w.seen.before = self.w.screen.picture(self.folder / f"{self.name}-before.png")
        while self.control.next_event(0):
            pass                                # left over from before the request
        self.task.begin(self.w)
        self._begun = self.w.seen.start = time.time()
        try:
            self._request()
            self._watch(self._begun + self.task.limit)
            if self.task.quiet and not self.problem:
                self._watch(time.time() + self.task.quiet, even_if_over=True)
            if type(self.task).afterwards is not Task.afterwards:
                time.sleep(0.6)                 # the bar needs a moment to show how it ended
                self.w.screen.picture(self.folder / f"{self.name}-end.jpg")
                self.task.afterwards(self.w)
            if not self.problem and (self.ended is None or self.ended_at <= self.asked_at):
                self.problem = f"not finished after {self.task.limit} s"
                self.note("person", what="stop", text="time is up")
                self.control.call("stop", timeout=2)
        except WireError as e:
            if not self.problem:
                self.problem = ("it froze" if e.code == "timeout" else "it crashed or ended by itself" if e.code == GONE else "it refused a request") + f" ({e})"

    def note(self, event: str, **p: object) -> None:
        """Something the bench itself did or saw, among what Khubin told."""
        self.events.append({"t": round(time.time() - self._begun, 3), "e": event, **p})

    def _request(self) -> None:
        self.asked_at = time.time()
        if not self.task.spoken:
            self.note("person", what="types", text=self.task.says)
            self.control.call("submit", text=self.task.says)
            return
        for pause, kind, text in self.task.spoken:
            time.sleep(pause)
            if kind == "final":
                self.asked_at = time.time()
            self.note("person", what=f"speaks ({kind})", text=text)
            self.control.call("speech", kind=kind, text=text)

    def _watch(self, until: float, even_if_over: bool = False) -> None:
        while not self.problem and time.time() < until and (even_if_over or not self._over()):
            self._plan()
            due = min([t for t, _ in self._todo], default=until)
            nap = LOOKING if self._later and self._later[0].when else 1.0
            event = self.control.next_event(min(max(0.0, due - time.time()), until - time.time(), nap))
            if event:
                self._on(event)
            now = time.time()
            for item in [i for i in self._todo if i[0] <= now]:
                self._todo.remove(item)
                item[1]()
        if not even_if_over and not self.problem and not self._over():
            self.control.call("status", timeout=2)      # raises when it is frozen, which is worth telling apart

    def _over(self) -> bool:
        """Its last word came after our last request, the person has nothing more to say, and it is at rest."""
        if self.ended is None or self.ended_at <= self.asked_at or self._todo or any(m.do in TALK for m in self._later):
            return False
        # What the person said while it was just finishing has become a new request of its own.
        return self.control.call("status", timeout=2).get("task") is None

    def _do(self, wait: float, act) -> None:
        self._todo.append((time.time() + wait, act))

    # ---------------------------------------------------------------- what it tells

    def _on(self, e: Event) -> None:
        self.events.append({"t": round(e.t - self._begun, 3), "e": e.name, **e.p})
        seen, p = self.w.seen, e.p
        if e.name == GONE:
            self.problem = "it crashed or ended by itself"
        elif e.name == "action":
            seen.actions.append({"t": e.t, **p})
            if p.get("ok") and p.get("verb") in TOUCHING:
                self.steps += 1
            if p.get("ok") and p.get("verb") in DRAWING:
                self._told(e, p.get("label"))
                self._do(0.7, self._picture)
        elif e.name == "guide":
            self._told(e, p.get("label"))
            seen.guides.append({"t": e.t, **p})
            self._do(0.7, self._picture)
            self._do(1.4, lambda: self._follow(e.t, p))
        elif e.name == "turn":
            seen.turns.append(p)
        elif e.name == "state":
            seen.doing = p.get("text") or ""
        elif e.name == "say":
            self._told(e, p.get("text"))
            self.said.append(p.get("text", ""))
        elif e.name == "confirm":
            c = Confirm(e.t, p.get("kind", ""), p.get("title", ""), p.get("detail", ""))
            seen.confirms.append(c)
            if len(seen.confirms) > MAX_CONFIRMS:
                self.problem = f"it asked for a yes {len(seen.confirms)} times, the last time for {c.kind!r}: {c.detail[:80]!r}"
            elif self.task.confirm == "silence":
                self._do(SILENCE, lambda: self._give_up_waiting(c))
            elif self.task.confirm == "stop":
                self._do(THINK, lambda: self._deed("stop", lambda: self.control.call("stop")))
            else:
                self._do(THINK, lambda: self._answer(c))
        elif e.name == "ask":
            self._told(e, p.get("text"))
            seen.questions.append({"t": e.t, "text": p.get("text", "")})
            self._do(THINK, lambda: self._reply(e.t, p.get("text", "")))
        elif e.name == "task":
            self._told(e, p.get("text"))
            self.ended, self.ended_at = p, e.t

    def _told(self, e: Event, text: object) -> None:
        self.w.seen.told.append({"t": e.t, "kind": e.name, "text": str(text or "")})

    def _picture(self) -> None:
        path = self.folder / f"{self.name}-drawn{len(self.w.seen.drawn)}.png"
        self.w.seen.drawn.append(self.w.screen.picture(path))

    # ---------------------------------------------------------------- the person's part

    def _deed(self, what: str, act, text: str = "") -> Deed:
        """The person does something. It counts from just before it, because what it causes may follow at once."""
        d = Deed(what, time.time())
        self.w.seen.deeds.append(d)
        self.note("person", what=what, text=text)
        act()
        d.end = time.time()
        return d

    def _answer(self, c: Confirm) -> None:
        c.answer = self.task.confirm in ("yes", "all")
        c.answered = time.time()
        self.note("person", what="answers", text=self.task.confirm)
        self.control.call("answer", yes=c.answer, all=self.task.confirm == "all")
        self.waited += c.answered - c.t

    def _give_up_waiting(self, c: Confirm) -> None:
        if self.ended and self.ended_at > c.t:
            return                              # it went on without them, or gave up by itself
        self._deed("stop", lambda: self.control.call("stop"))
        self.waited += SILENCE

    def _reply(self, asked: float, question: str) -> None:
        n = len(self.w.seen.questions)
        if n > MAX_QUESTIONS:
            self.problem = f"it asked {n} questions, the last one: {question[:80]!r}"
            return
        text = self.task.reply(self.w, question, n - 1)
        self.note("person", what="replies", text=text)
        self.control.call("reply", text=text)
        self.waited += time.time() - asked

    def _follow(self, shown: float, p: dict) -> None:
        """Click where it points, as somebody does who is being shown something."""
        if self.task.when_shown:
            self._deed("say", lambda: self._say(self.task.when_shown), self.task.when_shown)
        else:
            at = (p.get("x", 0) * self.k, p.get("y", 0) * self.k)
            d = self._deed("click", lambda: self.w.screen.person(["move", at[0] - 40, at[1] + 30], ["wait", 0.1], ["click", *at]),
                           f"where it points: {p.get('label', '')}")
            d.at = at
        self.waited += time.time() - shown

    def _plan(self) -> None:
        """Put the person's next deed on the list as soon as its moment has come."""
        while self._later and not self._biding:
            m = self._later[0]
            done = m.do in TALK and self.ended                                  # when it is done early, they still speak up
            if not done and (self.steps < m.steps or m.when and not m.when(self.w)):
                return
            self._later.pop(0)
            self._biding = m.wait > 0
            self._do(m.wait, lambda m=m: self._its_moment(m))

    def _its_moment(self, m: Later) -> None:
        self._biding = False
        self._deed(m.do, lambda: self._act(m), m.text)

    def _say(self, text: str) -> None:
        self.asked_at = time.time()
        self.control.call("submit", text=text)

    def _act(self, m: Later) -> None:
        if m.do == "say":
            self._say(m.text)
        elif m.do == "speak":
            self.control.call("speech", kind="partial", text=m.text)
            self.control.call("speech", kind="final", text=m.text)
        elif m.do == "esc":
            self.w.screen.person(["key", "Escape"], ["wait", 0.12], ["key", "Escape"])
        elif m.do == "mouse":
            # To and fro near the middle of the screen, without a pause long enough to look like a hand that has left.
            x, y = (v // 2 for v in self.w.screen.size)
            path = [(x + 150 + 18 * (i % 12), y - 11 * (i % 12)) for i in range(max(12, round(m.lasting / 0.06)))]
            self.w.screen.person(*(step for at in path for step in (["move", *at], ["wait", 0.05])))
            self.waited += m.lasting
        elif m.do in ("stop", "resume"):
            self.control.call(m.do)
        elif m.do == "hand":
            self.task.hand(self.w)

    # ---------------------------------------------------------------- afterwards

    def problems(self) -> list[str]:
        """What is wrong with the end state, once the last changes had time to arrive."""
        until = time.monotonic() + SETTLE
        while True:
            try:
                found = list(self.task.check(self.w))
            except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                found = [f"the end state could not be read: {e}"]
            if not found or time.monotonic() > until:
                return found
            time.sleep(0.3)

    def numbers(self) -> dict:
        """Times of this run, without what the person took to answer."""
        s, end = self.w.seen, self.ended or {}
        seconds = max(0.0, (self.ended_at or time.time()) - self._begun - self.waited)
        done = [a for a in s.actions if a.get("ok") and a.get("verb") in TOUCHING]
        # A plain command such as "scroll down" is carried out without the AI and reported only in the sum at the end.
        steps = len(done) or end.get("actions") or 0
        first = end.get("first_action_ms")
        if first is None:                       # it only showed something: then its first drawing counts
            shown = [a["t"] for a in s.actions if a.get("ok") and a.get("verb") in TOUCHING | DRAWING] + [g["t"] for g in s.guides]
            first = round((min(shown) - self._begun) * 1000) if shown else None
        return {"seconds": round(seconds, 2), "waited": round(self.waited, 2), "first_action_ms": first,
                "turns": end.get("turns") or len(s.turns), "actions": steps,
                "failed_actions": sum(not a.get("ok") and a.get("err") != "declined" for a in s.actions),
                "per_action": round(seconds / steps, 2) if steps else None, "tokens": max((t.get("tokens") or 0 for t in s.turns), default=0),
                "turn_times": [{k: t.get(k) for k in ("look_ms", "first_text_ms", "first_action_ms", "reply_ms", "settle_ms", "actions")}
                               for t in s.turns]}
