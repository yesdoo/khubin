"""The things a request consists of."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from .actions import Action
from .prompt import Said, Screen, Step

IDLE, LISTENING, THINKING, ACTING, PAUSED, CONFIRM, ASK, DONE, ERROR = (
    "idle", "listening", "thinking", "acting", "paused", "confirm", "ask", "done", "error")
SHOWN = 40                      # letters of a sentence that are sure to fit into the bar
ANSWER = "(answer to your question) "           # for the AI: these words are no new request


@dataclass
class Frame:
    """One picture of the screen and what the driver told with it."""
    n: int
    k: float                                            # screen px per image px
    scale: float                                        # screen px per css px
    jpeg: bytes
    screen: Screen

    @property
    def factor(self) -> float:
        """css px per image px"""
        return self.k / self.scale

    def css(self, x: float, y: float) -> tuple[int, int]:
        return round(x * self.factor), round(y * self.factor)


@dataclass
class Card:
    """Something the person has to answer before the work goes on."""
    id: str
    kind: str                                           # confirm | ask | guide
    answer: asyncio.Future
    shown: dict                                         # what the bar was told, for a bar or page that joins later
    opened: float
    own: str = ""                                       # what our own recogniser has heard instead of the answer, when that is from a service


@dataclass
class Task:
    """One request, from the first word until done, fail or stop."""
    said: list[Said]
    n: int = 0
    steps: list[Step] = field(default_factory=list)     # everything carried out so far
    results: list[Step] = field(default_factory=list)   # what became of the last answer, not yet told to the AI
    notes: list[str] = field(default_factory=list)      # other things the AI has to know next
    crop: bytes | None = None                           # an enlarged part it asked for
    last: Action | None = None                          # the last step, as long as the screen may still be reacting to it
    last_at: float = 0.0
    committed: asyncio.Event = field(default_factory=asyncio.Event)     # the person has finished the sentence
    outcome: tuple[str, str] | None = None              # ("done" | "fail" | "stopped", sentence)
    started: float = field(default_factory=lambda: time.monotonic())      # looked up anew each time: in the tests that play with time the clock is another one
    first_action: float | None = None
    gen: int = 0                                        # generation of the turn that is running
    turns: int = 0
    actions: int = 0
    asked_at: int = 0                                   # the turn in which the person was asked last whether to go on
    empty_answers: int = 0
    failures: int = 0                                   # answers in a row in which a line failed
    same: int = 0
    last_lines: list[str] = field(default_factory=list)
    confirmed: dict[str, int] = field(default_factory=dict)     # how often each kind was confirmed in this request
    told_end: bool = False
    pressed: Action | None = None                       # the last step, when it pressed a button like "save", which does it twice when pressed twice
    pressed_in: int = 0                                 # the turn in which that was
    answered: bool = True                               # whether anything on the screen has moved since then

    @property
    def unseen(self) -> str:
        """Words that only a service has heard, until the AI has begun with them, when they are longer than what the bar shows of them: their end. So the
        beginning stands below while the AI thinks. Otherwise nobody would notice that a service has put a wish of its own in front."""
        return next((text for s in self.said if s.own and not s.told and len(text := s.text.removeprefix(ANSWER)) > SHOWN), "")


@dataclass
class Line:
    """A line of the AI on its way to being carried out."""
    text: str
    action: Action | None = None
    broken: str = ""
    aim: tuple[int, int, bool] | None = None            # no line yet, but the place of the click it will be, and whether it is marked
