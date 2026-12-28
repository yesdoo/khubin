"""One turn: a picture of the screen for the AI, and its answer carried out line by line while it is still being written.

A turn may be cancelled at any await. It undoes nothing by itself: whoever breaks it off has already told the driver to
drop what is queued and to let go of every key and button.
"""
from __future__ import annotations

import asyncio
import math
import re
import time
from typing import TYPE_CHECKING, Callable

from ..wire import WireError
from .actions import Action, BadLine, LineReader, parse_line
from .brain import BrainError
from .guard import Ask, Refuse, Spot, same_words
from .hands import CLICKS
from .prompt import WHY, Step, full_text, turn_text
from .show import shape
from .state import ACTING, THINKING, Frame, Line, Task
from .words import KEEPS_NOTHING, counts_twice, only_books, what_matters

if TYPE_CHECKING:
    from .session import Session

# Steps that may run while the person is still talking: each can be undone by simply going back.
EARLY = {"open", "url", "focus", "scroll", "move", "wait", "say", "look"}
MOST_FAILURES = 6               # answers in a row that could not be carried out
LONG_WAIT = 2500                # ms; a longer wait is meant as it is written, a shorter one means "until it is there"
ANSWERS = 1500                  # ms more for a button like "save", when nothing at all has moved, before the AI gets its next picture
PRESS_AGAIN = 2500              # and before it is pressed once more
# The place of a click is known before the AI has written what it is called. That is when the mouse sets off.
FIRST_CLICK = re.compile(r"[\s`]*(!?)\s*(?:click|double|triple|right|middle)\s+(\d{1,4})\s+(\d{1,4})\s")
STILL_GOOD = 0.4                # seconds; what was read on a button longer ago is read again before the click
STILL_COMING = 1.5              # seconds after a step in which its effect may not be on the screen yet
MOVED = 4                       # image px; a thing that has moved further than that is read again where it is now
CROP = "First picture: the part you asked to see enlarged. Second picture: the whole screen now; coordinates always refer to the whole screen."


class Approach:
    """On the way to a click: the mouse travels to its place while the button there is being read."""

    def __init__(self, turn: Turn, x: int, y: int, marked: bool = False):
        self.at, self._turn = (x, y), turn
        # The card for a marked step shows what stands around the button.
        self._question = marked or turn.s.guard.wants_question
        self.read()
        self.aim = asyncio.create_task(turn.s.hands.aim(x, y, turn.frame, turn.t.gen))
        self.aim.add_done_callback(_nobody_waits)

    def read(self) -> None:
        """Find out what stands there now."""
        t = self._turn
        self.read_at = time.monotonic()
        self.spot = asyncio.create_task(t.s.hands.spot(*self.at, t.frame, self._question))
        self.spot.add_done_callback(_nobody_waits)

    def cancel(self) -> None:
        self.spot.cancel()
        self.aim.cancel()


def _presses(a: Action) -> bool:
    """Does this press a button that saves, sends or makes something, with the mouse or with Enter?"""
    return a.verb == "click" and counts_twice(a.label) or a.verb == "key" and a.text in ("enter", "return") and (not a.label or counts_twice(a.label))


def what_stops(e: WireError) -> str:
    """The problem (a key of texts.TEXTS) when this answer of the driver ends the whole request, because no other step can help.
    Empty when only this step has failed, and the AI may try something else."""
    if e.code == "not_allowed":
        return "not_allowed_control" if e.details.get("what") == "control" else "not_allowed_screen"
    if e.code == "locked" and e.details.get("by") == "uac":
        return "locked_uac"
    return {"gone": "driver_dead", "timeout": "driver_dead", "locked": "locked", "out_of_reach": "out_of_reach", "blind": "blind"}.get(e.code, "")


def _nobody_waits(job: asyncio.Task) -> None:
    """Take note of how it ended, so that asyncio does not complain when the approach was given up."""
    job.cancelled() or job.exception()


class Turn:
    def __init__(self, session: Session, task: Task):
        self.s, self.t = session, task
        task.gen = session.gen
        self.frame: Frame | None = None
        self._lines: asyncio.Queue[Line | BrainError | None] = asyncio.Queue()
        self._approach: Approach | None = None
        self._clock: dict[str, int] = {}
        self._t0 = time.monotonic()

    @property
    def last(self) -> Action | None:
        return self.t.last

    @last.setter
    def last(self, a: Action | None) -> None:
        self.t.last, self.t.last_at = a, time.monotonic()

    def _stamp(self, what: str, since: float | None = None) -> None:
        """Remember when something happened for the first time, in ms since the turn began."""
        self._clock.setdefault(what, round((time.monotonic() - (since or self._t0)) * 1000))

    async def run(self) -> None:
        s, t = self.s, self.t
        t.turns += 1
        s.arm(moves=False)
        s.show(THINKING, s.tr("looking" if t.turns == 1 else "thinking"), t.unseen)
        if self.last and time.monotonic() - t.last_at < STILL_COMING:
            # The turn before was broken off right after this step. A picture that does not show yet what the step has done makes
            # the AI take it a second time.
            await s.hands.settle(self.last, t.gen, final=True)
        self.last = None
        self.frame = await s.hands.look()
        s.guard.looked()
        self._stamp("look_ms")
        writer = asyncio.create_task(self._hear(*self._message()), name="hear")
        try:
            failed = await self._carry_out()
        finally:
            writer.cancel()
            if self._approach:
                self._approach.cancel()
        if t.outcome is None and (failed or self.last):
            since = time.monotonic()
            r = await s.hands.settle(self.last or Action("click"), self.t.gen, final=True)
            if self.last and self.last is t.pressed and r.get("changed") is False:
                r = await s.hands.settle(self.last, self.t.gen, final=True, limit_ms=ANSWERS)
            self._stamp("settle_ms", since)
            if self.last and self.last is t.pressed:
                t.answered = r.get("changed") is not False
            self.last = None
        usage = s.mind.usage
        s.emit("turn", n=t.turns, actions=len(t.results), pictures=usage.pictures, tokens=usage.tokens,
               **{k: self._clock.get(k) for k in ("look_ms", "first_text_ms", "first_action_ms", "reply_ms", "settle_ms")})

    # ---------------------------------------------------------------- the question to the AI, and its answer

    def _message(self) -> tuple[Callable[[], str], Callable[[], str], list[bytes], Callable[[], None]]:
        """What the AI has to hear with this picture, for a session that knows the request and for one that does not.
        The last part is called once an answer has begun: only then does it count as told."""
        s, t, frame = self.s, self.t, self.frame
        new = [said for said in t.said if not said.told]
        notes, results, crop = list(t.notes), list(t.results), t.crop
        heard = notes + [CROP] if crop else notes

        def told() -> None:
            for said in new:
                said.told = True
            del t.notes[:len(notes)]
            del t.results[:len(results)]                # not all: word of a step that was broken off may have come since
            t.crop = None
            s.aside.clear()

        return (lambda: turn_text(new, frame.screen, results, heard),
                lambda: full_text(t.said, s.history, t.steps, frame.screen, results, heard),
                [crop, frame.jpeg] if crop else [frame.jpeg], told)

    async def _hear(self, short: Callable[[], str], full: Callable[[], str], pictures: list[bytes], told: Callable[[], None]) -> None:
        """Read the AI's answer and hand over each line the moment it is complete."""
        reader, first, mind = LineReader(), True, self.s.mind
        try:
            async for piece in mind.ask(short, full, pictures):
                if "first_text_ms" not in self._clock:
                    self._stamp("first_text_ms")
                    told()
                for text in reader.feed(piece):
                    first = False
                    self._pass_on(text)
                if first and (m := FIRST_CLICK.match(reader.rest)):
                    first = False
                    self._lines.put_nowait(Line("", aim=(int(m[2]), int(m[3]), bool(m[1]))))
            if not mind.cut_short:                      # otherwise the last line may be half a line: click 910 6
                for text in reader.finish():
                    self._pass_on(text)
            self._stamp("reply_ms")
            self._lines.put_nowait(None)
        except BrainError as e:
            self._lines.put_nowait(e)
        except Exception as e:                          # whoever waits for lines must always get an end
            self.s.trace(f"reading the answer failed: {e!r}")
            self._lines.put_nowait(BrainError("unknown", repr(e)))

    def _pass_on(self, text: str) -> None:
        line = Line(text)
        try:
            line.action = parse_line(text)
        except BadLine as e:
            line.broken = str(e)
        self._lines.put_nowait(line)

    # ---------------------------------------------------------------- line by line

    async def _carry_out(self) -> bool:
        """Carry out the lines in order. Returns whether one failed; the rest of the answer is dropped then."""
        written: list[str] = []
        remarks: list[str] = []
        failed = False
        while not failed:
            line = await self._lines.get()
            if isinstance(line, BrainError):
                raise line
            if line is None:
                break
            if line.aim:
                await self.s.hands_off()
                if self._pressed_here(*line.aim[:2]):
                    continue                            # first it has to be known which button that is, see _answered_late
                self.s.arm(moves=True)
                self._approach = Approach(self, *line.aim)
                continue
            a = line.action
            if a is None and not line.broken:
                if line.text.strip(" `"):
                    remarks.append(line.text.strip())
                continue
            if a:
                written.append(a.raw)
            why = line.broken or await self._step(a)
            self._note(Step(a.raw if a else line.text, not why, why))
            failed = bool(why)
            if a and a.ends_reply:
                break
        self.s.arm(moves=False)
        if remarks and not written and not failed:
            await self.t.committed.wait()               # an answer in plain words ends the request, as `done` does: not before they have finished speaking
        self._judge(written, remarks, failed)
        return failed

    def _judge(self, written: list[str], remarks: list[str], failed: bool) -> None:
        """After an answer: did it get us anywhere?"""
        s, t = self.s, self.t
        if t.outcome:
            return
        if not written and not failed:
            t.empty_answers += 1
            if remarks and t.empty_answers == 1 and not t.steps:
                t.outcome = ("done", " ".join(remarks)[:600])       # it simply answered in words
            elif t.empty_answers >= 2:
                t.outcome = ("done", " ".join(remarks)[:600]) if remarks else ("fail", s.tr("unknown"))
            else:
                t.notes.append("Your last answer had no action line. Answer with action lines only, for example done \"...\".")
            return
        t.empty_answers = 0
        t.failures = t.failures + 1 if failed else 0
        if t.failures >= MOST_FAILURES:
            t.outcome = ("fail", s.tr("same_thing"))
            return
        lines = [w for w in written if w != "look"]
        t.same = t.same + 1 if lines and lines == t.last_lines else 0
        t.last_lines = lines
        if t.same == 2:
            t.notes.append("You have now written the same lines three times. Try a different way, or say with fail why it does not work.")
        elif t.same >= 4:
            t.outcome = ("fail", s.tr("same_thing"))

    async def _step(self, a: Action) -> str:
        """Carry out one line. Returns "" or the reason why not (a key of prompt.WHY or a sentence)."""
        s, t = self.s, self.t
        if a.verb not in EARLY:
            await t.committed.wait()                    # they may still be talking, and this step could not be taken back
        self._stamp("first_action_ms")
        if a.touches:
            await s.hands_off()
            s.arm(moves=True)
            if self.last:
                await s.hands.settle(self.last, self.t.gen)
        since, more = time.monotonic(), ""
        try:
            why = await self._do(a)
        except WireError as e:
            if what_stops(e):
                if e.code in ("not_allowed", "out_of_reach", "blind") or e.details.get("by") == "uac":       # when they try again, the AI has to know
                    self._note(Step(a.raw, False, e.code))
                raise
            why, more = e.code, str(e)
            if near := e.details.get("suggestions"):
                t.notes.append(f"Installed programs with a name like that: {', '.join(near)}.")
        now = time.monotonic()
        s.emit("action", n=t.actions, verb=a.verb, label=a.label or a.text[:80], x=a.x, y=a.y, ok=not why, err=why,
               ms=round((now - since) * 1000), at_ms=round((now - t.started) * 1000))
        if a.touches and not why:
            self.last = a
        return why if why in WHY else more or why       # "bad" alone tells the AI nothing: it has to hear that there is no key fn

    async def _do(self, a: Action) -> str:
        s, t, v = self.s, self.t, a.verb
        if a.touches:
            return await self._touch(a)
        if v == "wait":
            await self._wait(a.n)
        elif v == "say":
            s.ui.cast("say", text=a.text)
            s.emit("say", text=a.text)
        elif v in ("done", "fail"):
            t.outcome = (v, a.text.strip())
        elif v == "ask":
            await s.question(t, a.text)
        elif v == "guide":
            await s.guide(t, a, self.frame)
        elif v in ("circle", "box", "arrow", "text", "draw"):
            s.mark([shape(a, self.frame)])
        elif v == "clear":
            s.unmark()
        elif v == "style":
            s.recolour(a.text)
        elif v == "mute":
            s.mic(False)
        elif v == "speed":
            s.settings.set("speed", a.text)
            s.ui.cast("settings", values=s.settings.all(), open=False)
        elif v == "zoom":
            r = await s.driver.call("zoom", frame=self.frame.n, rect=[a.x, a.y, a.x2, a.y2], max=[1280, 800], timeout=5)
            t.crop = r.data
        return ""

    async def _wait(self, ms: int) -> None:
        if ms > LONG_WAIT or ms and not self.last:
            await asyncio.sleep(ms / 1000)
            return
        until, last = time.monotonic() + ms / 1000, self.last or Action("wait")
        r = await self.s.hands.settle(last, self.t.gen, final=True, limit_ms=ms)
        came = r.get("changed")
        if ms and came and last.verb in ("type", "key") and (rest := until - time.monotonic()) > 0.03:
            await asyncio.sleep(rest)                   # what comes first is often the frame of a list that a server fills a moment later, or a
                                                        # new folder without its field for the name
            r = await self.s.hands.settle(last, self.t.gen, final=True, limit_ms=1)
        if not ms or r.get("settled") and came:
            self.last = None                            # nothing is moving any more

    # ---------------------------------------------------------------- mouse, keyboard, programs

    async def _touch(self, a: Action) -> str:
        """A line that uses the mouse, the keyboard or starts something. The guard sees it first."""
        s, t = self.s, self.t
        s.show(ACTING, s.caption(a), str(t.actions + 1))
        s.guard.asked = "\n".join(said.text for said in t.said)
        if await self._answered_late(a):
            return "late"
        spot, fresh = Spot(), True
        if a.verb in CLICKS:
            spot, title, fresh = await self._reach(a)
            s.emit("spot", role=spot.role, name=spot.name, text=spot.text, near=spot.near[:200], unread=spot.unread)
            if s.hands.blocked(spot.app, title):
                return "blocked"
            if s.guard.opens_a_download(a, spot) and not spot.near:
                spot.near = await s.hands.around(a.x, a.y, self.frame)
            verdict = s.guard.before_click(a, spot)
            if isinstance(verdict, Ask) and verdict.kind == "step" and spot.unread and not a.serious:
                # The only reason is that nobody has read what the button belongs to. Reading the whole screen takes a third of a
                # second, and a question to the person takes many.
                spot = await s.hands.read_on(spot, a.x, a.y, self.frame)
                verdict = s.guard.before_click(a, spot)
        elif a.verb in ("type", "key", "hold"):
            focus = await s.hands.focus(self.frame)
            if s.hands.blocked(focus.app, focus.title):
                return "blocked"
            verdict = s.guard.before_type(a, focus) if a.verb == "type" else s.guard.before_key(a, focus)
        elif a.verb == "url":
            verdict = s.guard.before_url(a.text, a.serious)
        elif a.verb in ("open", "focus") and await s.hands.opens_blocked(a.text):
            return "blocked"
        else:
            verdict = s.guard.before_other(a)
        if isinstance(verdict, Refuse):
            return verdict.why
        if verdict and verdict.kind == "discard" and all(map(KEEPS_NOTHING.search, filter(None, (t.said[-1].text, t.said[-1].own)))):
            verdict = None                              # that is what they have just said themselves, and a service alone cannot say it for them
        if verdict:
            if a.verb in CLICKS and not verdict.note and verdict.kind not in ("send", "publish"):       # around those stands the message itself
                near = spot.near or await s.hands.around(a.x, a.y, self.frame)
                verdict.note = what_matters(near)
                if verdict.kind == "pay" and near.strip() and only_books(verdict.name, near, a.note):
                    verdict.kind = "step"               # a meeting room: the card must not speak of paying
            if not await s.confirm(t, verdict, a, self.frame):
                return "no_answer" if t.outcome else "declined"
            await s.hands.settle(Action("click"), self.t.gen)     # our ring around the button has to be gone before we compare it
        await s.hands_off()                             # they may have called the bar while we were judging
        self.last = a                                   # already now: it may be broken off when half of it is done
        doing = asyncio.create_task(s.hands.act(a, self.frame, t.gen, aimed=fresh and not verdict), name="act")
        try:
            await asyncio.shield(doing)
        except (asyncio.CancelledError, WireError) as e:
            if a.verb in ("type", "key", "hold"):
                s.guard.person_typed()                  # nobody knows how far it got: Enter in a terminal has to ask now
            if isinstance(e, asyncio.CancelledError):
                doing.add_done_callback(lambda job: job.cancelled() or self._broken_off(a, spot, job.exception()))
            elif e.code == "stale" and a.verb in ("type", "key", "hold"):
                return "broken_off"                     # the person has called the bar in the middle of a word
            raise
        self._did(a, spot)
        return ""

    async def _answered_late(self, a: Action) -> bool:
        """It is about to press "save" once more, right after its last look. Has the first press shown its effect only since
        then? And when nothing at all has moved, does it now? Whoever saves twice has two of them."""
        u = self.t.pressed
        if u is None or self.t.pressed_in == self.t.turns or not _presses(a) or a.verb == "click" == u.verb and not self._pressed_here(a.x, a.y) \
                or a.label and u.label and not same_words(a.label, u.label):
            return False
        r = await self.s.hands.settle(Action("click"), self.t.gen, final=True, limit_ms=1 if self.t.answered else PRESS_AGAIN)
        self.t.pressed = None                           # it has been waited for: next time it may
        return bool(r.get("changed"))

    def _pressed_here(self, x: int, y: int) -> bool:
        """Is this the place of the button that was pressed last, in an answer before this one?"""
        u = self.t.pressed
        return bool(u and u.verb == "click" and self.t.pressed_in < self.t.turns and abs(x - u.x) < 40 and abs(y - u.y) < 15)

    def _did(self, a: Action, spot: Spot) -> None:
        guard, self.s.agreed = self.s.guard, ""
        self.t.actions += 1
        self.t.first_action = self.t.first_action or time.monotonic()
        self.t.pressed, self.t.pressed_in, self.t.answered = a if _presses(a) else None, self.t.turns, True
        if a.verb in CLICKS:
            guard.after_click(a, spot)
        elif a.verb == "type":
            guard.after_type(a)
        elif a.verb in ("key", "hold"):
            guard.after_key(a)
        else:
            guard.after_other(a)

    def _broken_off(self, a: Action, spot: Spot, failed: BaseException | None) -> None:
        """The turn has ended while the driver was doing this. Its answer comes a moment later and says what became of it: the
        AI must not do a finished step again, and the guard has to know what was typed."""
        if not failed:
            self._did(a, spot)
        self._note(Step(a.raw, not failed, "broken_off" if failed else ""))

    def _note(self, step: Step) -> None:
        self.t.steps.append(step)
        self.t.results.append(step)

    async def _reach(self, a: Action) -> tuple[Spot, str, bool]:
        """Take the mouse to the place of a click and find out on the way what is there: the button, the title of its window,
        and whether we have come here only just now, so that the place need not be compared again."""
        if self._approach is None or self._approach.at != (a.x, a.y):
            if self._approach:
                self._approach.cancel()
            self._approach = Approach(self, a.x, a.y, a.serious)
        fresh = time.monotonic() - self._approach.read_at < STILL_GOOD
        if not fresh:
            self._approach.read()                       # the AI has taken its time to write the name
        found = await self._approach.spot
        at = a.x, a.y
        try:
            at = await self._approach.aim               # fails when the place has changed since the picture
        except WireError as e:
            # Unless the AI has foreseen it: nothing was there in the picture, and now a button with the very name it wrote.
            if e.code != "stale" or not e.details.get("empty") or not same_words(a.label, found[0].name or found[0].text):
                raise
            await self.s.hands.aim(a.x, a.y, self.frame, self.t.gen, check=False)
        if math.dist(at, (a.x, a.y)) > MOVED:
            found = await self.s.hands.spot(*at, self.frame, a.serious or self.s.guard.wants_question)
        self._approach = None
        return *found, fresh
