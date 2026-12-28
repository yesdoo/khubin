"""The heart of Khubin: takes what the person wants, and sees it through, turn by turn.

Everything the person does (typing, talking, stopping, taking the mouse) comes in through plain methods that return at
once. They change the state and, where needed, break off the running turn. The work itself happens in one task per
request; a turn (turn.py) is one picture for the AI and its answer carried out.

Two rules keep this simple. First, whoever breaks off a turn raises the generation number, and the driver refuses every
step with an older number. Second, a turn may be cancelled at any await; whatever it has to undo stands in a `finally`.
"""
from __future__ import annotations

import asyncio
import itertools
import re
import time
from typing import Any, Callable

from ..wire import WireError
from . import quick
from .actions import Action
from .brain import Both, BrainError
from .guard import LEAVES, Ask, Guard
from .hands import Hands
from .mind import Mind
from .prompt import Said, Step
from .second import Ours, Second
from .settings import DEFAULTS, Settings
from .show import caption, recoloured, shape
from .state import ACTING, ANSWER, ASK, CONFIRM, DONE, ERROR, IDLE, LISTENING, PAUSED, THINKING, Card, Frame, Task
from .texts import TEXTS, lasting, tr
from .turn import Turn, what_stops
from .words import clean, short, title_of

# Measured with Opus 5.6: the first action comes after 1.9 s with a 1920 px wide picture, 1.6 s with 1456 px and no
# sooner with a smaller one. At 1456 px a click still lands within about 1 px; for tiny text the AI can zoom.
PICTURE = (1456, 819)
DRAFT_HOLD = 4.0                # while the person types into our bar, keep our hands still for this long after each letter
SENTENCE_LOST = 5               # seconds without a sound from the ears before half a sentence counts as a whole one
TO_FINISH = 30                  # seconds from the last word or letter of somebody who has begun to answer, however short they have set the time for it
FIRST_WORDS = 0.25, 5           # seconds between which a slow computer may not know yet what they have begun to say. Later it is music, or a machine
LEFT = 330                      # seconds without a voice, a hand or an answer after which nobody seems to be there any more
NEVER = float("-inf")           # not 0: that was when the computer was started, which may be a minute ago
# Kinds that need a clear word when they are answered aloud: "ได้" may have been meant for somebody else in the room.
CLEAR_WORD = {"pay", "command", "answer", "power", "account", "step"}
OFFER_ALL = {"send", "delete", "publish", "cancel", "answer"}
COMPUTER = re.compile(r"mac|windows|linux|chrome ?os", re.I)            # in the name of a paired device; the others are phones. As in ui/web/phone.js
BROWSER = re.compile(r"\s[-–—]\s(?:Google Chrome|Chromium|Mozilla Firefox|Microsoft\W+Edge|Brave|Vivaldi|Opera)$")      # the window's title ends with it
# Of all that counts as sending only messages go by themselves: not an order, a request or a tax return. "Send (Ctrl+Enter)"
MESSAGE = re.compile(r"(?:(?:re)?send(?: now| message| e?-?mail| reply)?|reply|ส่ง(?:เลย|ข้อความ|อีเมล|เมล|คำตอบ)?|ตอบ(?:กลับ)?)(?:\s*\([^)]*\)?)?", re.I)


class Session:
    def __init__(self, driver, ui, ears, mind: Mind, settings: Settings, *, eyes=None, hearing=Ours(),
                 picture: tuple[int, int] = PICTURE, emit: Callable[..., None] | None = None,
                 log: Callable[[str], None] | None = None):
        self.driver, self.ui, self.ears, self.mind, self.settings, self.eyes = driver, ui, ears, mind, settings, eyes
        self.guard, self.picture, self.hands, self.second = Guard(), picture, Hands(self), Second(self, hearing)
        self.emit, self.trace = emit or (lambda *_a, **_k: None), log or (lambda _t: None)
        self.state, self.text, self.sub = IDLE, "", ""
        self.gen = 0
        self.task: Task | None = None
        self.paused = False
        self.mic_on = False
        self.mic_from = ""                              # "phone" or "laptop" when it is the microphone of a paired device
        self.muted = False                              # switched off on purpose, or because it was quiet: it does not open by itself then
        self.mic_waits = False                          # closed only because the screen is locked: it opens again with that
        self.mic_here = False                           # this computer has a microphone that can be used
        self.scale = 1.0                                # css px to screen px, reported by the driver at the start
        self.where: dict = {}                           # the monitor that the driver works on, in the places of the desktop
        self.history: list[str] = []                    # finished requests, for a fresh AI session
        self.log: list[dict] = []                       # the same with their steps, for the settings window
        self.aside: list[str] = []                      # plain commands carried out without the AI, which has to hear of them
        self.trouble_code = ""
        self.lacks: Callable[[BrainError | str], bool] = lambda _what: False       # leads them to what only they can give: an AI, or "screen" or "control"
        self._broken: Task | None = None                # a request that met a problem and can be tried again
        self._runner: asyncio.Task | None = None
        self._turn: asyncio.Task | None = None
        self._card: Card | None = None
        self.agreed = ""                                # the question that has just got a yes, until the step is done
        self._allowing: asyncio.Task | None = None      # the system is asked to let the person allow us something
        self._resumed = asyncio.Event()
        self._ids = itertools.count(1)
        self._hand_at = NEVER                           # when the person last touched mouse or keyboard
        self._soft_pause = False
        self._draft_at = 0.0
        self._submitted_at = 0.0
        self._voice_at = NEVER                          # the last sound of a voice
        self._behind = time.time() - time.monotonic()   # how far our clock is behind the one on the wall: more after a sleep of the computer
        self._ticked, self._woke_at = time.time(), NEVER        # the last tick, and the first one after such a sleep, in which some clocks go on
        self._answered_at = 0.0                         # when a question of ours was answered last
        self._sentence_at = 0.0                         # when the sentence that is being spoken began, 0 between two
        self._half = ""                                 # what was heard so far of the sentence that is being spoken
        self._heard_stop = ""                           # that sentence began with "stop": its words when it stopped us
        self._objects = False                           # ... or with "no" or "wait"
        self._deaf_to_rest = False                      # they have pressed stop in the middle of it: the rest is over too
        self._fold: asyncio.TimerHandle | None = None
        self._marks = False
        self._armed = (False, True)                     # what arm() has said last

    # ================================================================ small helpers

    @property
    def busy(self) -> bool:
        return self.task is not None and self.task.outcome is None

    @property
    def begun_early(self) -> bool:
        """What runs has begun with a sentence that they are still saying. The AI has its words so far, and until its end only what can be undone is done."""
        return self.busy and not self.task.committed.is_set()

    @property
    def at_work(self) -> bool:
        """The screen must not lock itself, although perhaps nobody touches anything. But a question may wait for an hour, a request stay paused and a
        microphone open for ever, and the computer of somebody who has left has to lock itself all the same."""
        if self.busy and not (self._card or self.paused):
            return True
        there = max(self._voice_at, self._hand_at, self._card.opened if self._card else NEVER)
        return (self.busy or self.mic_on) and time.monotonic() - there < LEFT

    @property
    def card_info(self) -> dict | None:
        """The open question, as the bar shows it."""
        return {"card": self._card.kind, "id": self._card.id, **self._card.shown} if self._card else None

    @property
    def _question_kind(self) -> str:
        """What the open card asks: send, delete, ..., long, or "ask" for a question of the AI. "" without one."""
        c = self._card
        return "" if not c else c.shown.get("kind", "") if c.kind == "confirm" else c.kind

    @property
    def _drafting(self) -> bool:
        return bool(self._draft_at) and time.monotonic() - self._draft_at < DRAFT_HOLD

    def tr(self, key: str, *args) -> str:
        return tr(self.settings["language"], key, *args)

    def caption(self, a: Action) -> str:
        return caption(self.settings["language"], a)

    def show(self, state: str, text: str = "", sub: str = "", fold: float = 0) -> None:
        """Tell the bar (and whoever watches) what is going on. fold: go back to rest after so many seconds."""
        if self._fold:
            self._fold.cancel()
            self._fold = None
        self.state, self.text, self.sub = state, text, sub
        self.ui.cast("state", state=state, text=text, sub=sub)
        self.second.show()
        self.emit("state", state=state, text=text)
        if fold:
            self._fold = asyncio.get_running_loop().call_later(fold, self._rest)

    def _rest(self) -> None:
        if self.busy or self._card:
            return
        self.show(LISTENING if self.mic_on else IDLE, self.tr("listening") if self.mic_on else "")

    def slow(self) -> None:
        """The AI has been silent for longer than usual."""
        if self.state == THINKING:
            self.show(THINKING, self.tr("slow"), self.sub)

    def refresh(self) -> None:
        """The bar was restarted: show it where we are."""
        if self.where:
            self.ui.cast("screen", **self.where)
        self.tell_mic()
        self.ui.cast("state", state=self.state, text=self.text, sub=self.sub)
        self.second.show()
        if self._card and self._card.kind in ("confirm", "ask"):
            self.ui.cast(self._card.kind, id=self._card.id, **self._card.shown)

    def screen_is(self, where: dict | None) -> None:
        """The driver tells on which monitor it works. Our bar and our drawings belong there."""
        if not where or where == self.where:
            return
        if self.where and where["id"] != self.where["id"]:
            self.scale = where["scale"]                 # the bar will say so too, but not before the first drawing
        self.where = dict(where)
        self.ui.cast("screen", **self.where)

    def driver_is_new(self) -> None:
        """The driver was started again: it knows nothing of what we had asked of the old one."""
        self.driver.cast("gen", n=self.gen)
        if self._armed[0]:
            self.arm(*self._armed)
        if self._marks:
            guide = self._question_kind == "guide"
            self.driver.cast("watch", clicks=guide, changes=not guide)

    def arm(self, on: bool = True, moves: bool = True) -> None:
        """While armed, the person's own hand ends whatever we do. They may move the mouse while the AI only thinks."""
        self._armed = on, moves
        self.driver.cast("arm", on=on, moves=moves)

    # ================================================================ what the person says

    def submit(self, text: str, spoken: bool = False, cut: bool = False, own: str = "", at: float = 0.0) -> None:
        """Something the person has typed or said. Most of it is for the AI; some words we understand ourselves.
        cut: the sound broke off, and they may have said more. own, at: see `speech`."""
        text = text.strip()
        if not text:
            return
        if not spoken:
            self._first_what_was_said()
        if not (at and self._draft_at > at):            # otherwise they have begun to write since they said it
            self._draft_at, self._submitted_at = 0.0, time.monotonic()
        word = self._word_for(text, spoken)
        if word == "murmur" or spoken and quick.only_polite(text) and self._question_kind != "ask":
            return
        if spoken and 0 < self._sentence_at < self._answered_at and quick.word_for(text) == "yes":
            return                                      # before its end was there they have pressed the button as well
        if word == "mute" and (self.mic_on or self.mic_waits):
            self.mic(False)
            return
        if self._card and self._answered_with(text, word, spoken, cut, own):
            return
        if word == "stop":
            if not self.busy and not self._card:
                self.ui.cast("say", text=self.tr("nothing_to_do"))
            self.stop()
        elif word == "pause" and self.busy:
            self.pause()
        elif word == "clear" and self._marks and not self.busy:
            self.unmark()
        elif word == "resume" and (self.paused or self.state == ERROR):
            self.resume()
        elif word == "yes" and self.busy and not self.paused and not self._card:
            pass                                        # "โอเค" while it works: nothing was asked, so nothing is interrupted
        elif self.busy:
            self._add(Said(text, spoken, own=own))
        else:
            self._begin(Said(text, spoken, own=own), plain="" if own else text)      # what only a service has heard presses no key: the guard has to see it

    @property
    def _too_soon(self) -> bool:
        """They have begun with the present sentence before they could see the question: it is no answer to it."""
        return self._card is not None and 0 < self._sentence_at < self._card.opened

    def _word_for(self, text: str, spoken: bool) -> str | None:
        """What we understand of it ourselves. "Enough" answers a question of the AI, but only one that they have seen: before it, it is a stop."""
        kind = self._question_kind
        return quick.word_for(text, "" if kind == "ask" and spoken and self._too_soon else kind)

    def _first_what_was_said(self) -> None:
        """They write something while a service still listens to what they have said before. When that was the answer to a question of the AI, this comes
        on top of it: "to Anan", and then "no, to Malee"."""
        waited = self.second.waiting
        self.second.flush()
        if waited and (c := self._card) and c.kind == "ask" and c.answer.done():
            self.task.said.append(Said(ANSWER + c.answer.result(), own=c.own))
            c.answer, c.own = asyncio.get_running_loop().create_future(), ""

    def _answered_with(self, text: str, word: str | None, spoken: bool, cut: bool, own: str) -> bool:
        """Whether these words were an answer to the open card, or at least meant for it."""
        card, kind = self._card, self._question_kind
        if card.answer.done() or not self.busy:
            return False                                # it has its answer, or was stopped, and is about to close: this is something new
        too_soon = spoken and self._too_soon
        if card.kind != "confirm" and too_soon and word != "stop":
            return word in ("yes", "resume")
        if card.kind == "ask" and word != "stop":
            card.own = own
            self.reply(card.id, text)
            return True
        if card.kind == "guide" and word in ("resume", "yes"):
            self._settle_card(True)
            return True
        if card.kind != "confirm":
            return False
        if word == "no":
            self.answer(card.id, False)
            return True
        to_all = bool(card.shown.get("offer_all")) and quick.yes_to_all(text, kind)
        if word != "yes" and not to_all:
            return False
        if cut or too_soon:
            return True                                 # cut: "ส่งเลย ... เดี๋ยว" without its end
        if spoken and (kind in CLEAR_WORD and not quick.is_clear_yes(text, kind) or own and kind != "long"):       # own: one of two has heard no yes
            self.ui.cast("say", text=self.tr("say_clearly"))
            return True
        self.answer(card.id, True, all_=to_all)
        return True

    def _add(self, said: Said) -> None:
        """Something new for the request that is running: the AI hears it at once."""
        t = self.task
        if self._question_kind == "long":
            self._settle_card(True)                     # whatever they say now, they want it to go on
        elif self._card and self._card.kind == "confirm":
            t.notes.append("The step that was waiting for a yes was not carried out, because the person said something new. "
                           "If they only asked something about it, answer with say and write the step again in the same answer.")
        elif self._question_kind == "ask" and not self._card.answer.done():
            t.notes.append("They had begun to say this before they could see your question. If it is no answer to it, ask again.")
        self.guard.new_instruction()
        t.asked_at = t.turns                            # nobody has to ask whether to go on: they have just said how
        t.said.append(said)
        t.committed.set()
        self._unpause()
        self._break_off()

    def _begin(self, said: Said, plain: str = "") -> None:
        self._broken = None
        self._unpause()
        self.unmark()
        self.guard.new_request()
        t = Task([said], n=next(self._ids), notes=list(self.aside))
        if said.finished:
            t.committed.set()
        self.show(THINKING, self.tr("looking"), t.unseen)
        self._run(t, plain)

    def voice(self) -> None:
        """Somebody speaks. What they say may come later, see second.py."""
        self._voice_at = time.monotonic()

    @property
    def deaf(self) -> bool:
        """The rest of the sentence that is being spoken is over too, because they have pressed stop."""
        return self._deaf_to_rest

    def speech(self, kind: str, text: str = "", cut: bool = False, own: str = "", at: float = 0.0) -> None:
        """What the ears report, by way of second.py: start, partial, pause (they may go on) and final. cut: the sound broke off before its end.
        own: what our own recogniser has heard instead of these words of a service. at: when they said it, if that is some time ago."""
        at = at or time.monotonic()
        self._voice_at = max(self._voice_at, at)
        text = text.strip()
        if kind == "start" or not self._sentence_at:
            if kind == "start":
                self._sentence_ends_here()              # the end of the one before got lost with ears that have crashed
            self._heard_stop, self._deaf_to_rest, self._objects = "", False, False
            self._sentence_at, self._half = at, ""
        if kind == "start":
            if self.mic_on and not self.busy and not self._card and self.state in (IDLE, DONE):
                self.show(LISTENING, self.tr("listening"))
            return
        self._half = text or self._half
        if text and not self._deaf_to_rest:
            if kind == "final" or len(text) > len(self._heard_stop):    # "stopped" stands there by now, and not the same word again, as it is heard until its end
                self.ui.cast("transcript", text=text, final=kind == "final")
            self._heard(kind, text, cut, own, at)
        if kind == "final":
            self._sentence_at, self._half = 0.0, ""

    def _heard(self, kind: str, text: str, cut: bool, own: str, at: float) -> None:
        word = self._word_for(text, True)
        if word == "stop" and (self.busy or self._card) and (kind != "final" or self._heard_stop) and text != self._heard_stop:
            self.stop(aloud=True)
            self._heard_stop = text
        elif self._heard_stop:                          # the rest of a sentence that already stopped us
            if kind == "final" and word != "stop":
                self.submit(text, True, cut, own, at)   # "หยุด เอาอันล่างแทน"
        elif kind == "partial":
            if self.busy and (self._objects or word in ("pause", "no")):
                self._objects, self._draft_at = True, time.monotonic()      # keep the hands still until the sentence is over
        elif kind == "pause":
            self._heard_part(text, own)
        elif kind == "final":
            self._heard_all(text, cut, own, at)

    def _heard_part(self, text: str, own: str) -> None:
        """A short silence. Begin with what is certain, unless this is a word we understand ourselves."""
        t = self.task
        if not self.settings["start_early"] or self._card or self.paused or quick.word_for(text) or quick.match(text) or quick.depends_on_program(text):
            return
        if not self.busy:
            if half := self._half_told():
                self._tell_again(half)
            self._begin(Said(text, spoken=True, finished=False, own=own))
        elif not t.committed.is_set() and t.said[-1].text != text:
            t.said[-1] = Said(text, spoken=True, finished=False, own=own)
            self._break_off()

    def _heard_all(self, text: str, cut: bool, own: str, at: float) -> None:
        t = self.task
        if self.begun_early:
            self._unpause()                             # they have pointed at something while they spoke; now it is for us to act
            if quick.word_for(text) == "stop":
                self.stop(aloud=True)
            elif t.said[-1].text == text:               # the AI has these words already: as a new request it would do them again
                self._complete_as_heard()
            else:
                t.said[-1] = Said(text, spoken=True, own=own)
                t.committed.set()
                self._break_off()
            return
        if half := self._half_told():
            if half.text == text and (self.busy or t.outcome[0] == "done"):
                half.finished = True
                return
            if self.busy:
                t.said.remove(half)
            else:
                self._tell_again(half)
        self.submit(text, True, cut, own, at)

    def _half_told(self) -> Said | None:
        """What the AI has of a sentence that they are still saying. They have written something in the middle of it, and the request went on without its end."""
        return next((x for x in self.task.said if not x.finished), None) if self.task else None

    def _tell_again(self, half: Said) -> None:
        """That request is over by now, so the sentence is another one: the AI has to hear why its beginning comes once more."""
        half.finished = True
        self.aside.append(f"What comes now was still being said when the last request ended. That had begun with its first words: {half.text}")

    def drafting(self, on: bool) -> None:
        """The person is writing in our bar. Word of it may arrive just after what they wrote; then it is old news."""
        now = time.monotonic()
        self._draft_at = now if on and now - self._submitted_at > 0.7 else 0.0

    async def hands_off(self, writing: bool = True) -> None:
        """Keep still while a service still listens to what they have said: it may change everything. And while the person types into
        our bar, however long that takes: a step of ours would take the keyboard away from them in the middle of a word. The same while
        they say "เดี๋ยว"."""
        while self.second.waiting or writing and self._drafting:
            await asyncio.sleep(0.05)

    def mic(self, on: bool, source: str = "mic", dropped: bool = False, broken: bool = False, device: str = "", locked: bool = False) -> None:
        """dropped: the phone has gone away in the middle of whatever they were saying. broken: nobody wants this, but the
        ears or the microphone have failed. device: the name of the phone or computer that they speak into, with source "remote".
        locked: only as long as the screen is, and whatever they were saying breaks off too."""
        self.mic_on, self.mic_waits = on, locked
        self.mic_from = "" if not on or source == "mic" else "laptop" if COMPUTER.search(device) else "phone"
        if not (broken or locked):
            self.muted = not on
        if not locked:                                  # the silence goes on: when it has been long enough, it does not open again
            self._voice_at = time.monotonic()
        self.ears.cast("listen", on=on, source=source, mic=self.settings["mic"], dropped=dropped or locked)
        self.second.settle()
        self.tell_mic()
        if self.paused and self.state == PAUSED:
            self._say_paused()
        if not self.busy and not self._card and self.state in (IDLE, LISTENING, DONE):
            self._rest()

    def tell_mic(self) -> None:
        self.ui.cast("mic", on=self.mic_on, available=self.mic_here, **{"from": self.mic_from})

    def tick(self) -> None:
        """Called about once a second: the microphone does not stay open for nobody."""
        before, self._behind = self._behind, time.time() - time.monotonic()
        self._voice_at -= max(0.0, self._behind - before)               # while a laptop sleeps nobody speaks either
        before, self._ticked = self._ticked, time.time()
        if self._ticked - before > SENTENCE_LOST:
            self._woke_at = time.monotonic()
        if self.second.waiting:
            return
        quiet, most = time.monotonic() - self._voice_at, self.settings["mic_off_s"]
        works = self.busy and (not self.paused or self._soft_pause)     # after a mere nudge of the mouse it goes on by itself, and somebody may want to say stop
        if most and (self.mic_on or self.mic_waits) and not works and not self._card and quiet > most:
            listened = self.mic_on
            self.mic(False)
            if listened:                                # behind a locked screen it was off already, and nobody has to hear of it
                self.ui.cast("say", text=self.tr("mic_quiet", lasting(self.settings["language"], most)), until="mic")
        if quiet > SENTENCE_LOST and time.monotonic() - self._woke_at > SENTENCE_LOST:          # after a sleep the ears go on with the sentence in which it began
            self._sentence_ends_here()

    def _sentence_ends_here(self) -> None:
        """The ears were restarted in the middle of it: what was heard counts."""
        if self.begun_early:
            self._complete_as_heard()
        for said in self.task.said if self.task else ():
            said.finished = True

    def _complete_as_heard(self) -> None:
        t = self.task
        t.said[-1].finished = True
        t.notes.append("They have finished speaking: the request is complete as you heard it.")
        t.committed.set()

    # ================================================================ stopping, pausing, taking over

    def stop(self, aloud: bool = False) -> None:
        """Stop everything, now. aloud: they said so; whatever else they say in that sentence still counts."""
        self.second.flush()                             # what they have said before is over with it, although a service still listens to it
        now = self._voice_at = time.monotonic()
        self._deaf_to_rest = not aloud and bool(self._half or self._sentence_at and (not self.mic_on or FIRST_WORDS[0] < now - self._sentence_at < FIRST_WORDS[1]))
        if self._deaf_to_rest:
            self.ui.cast("transcript", text="", final=True)         # the words that are shown are called off
        t = self.task
        was_busy = self.busy or self._card is not None
        self._unpause()
        if t and t.outcome is None:
            t.outcome = ("stopped", "")
        self._break_off()
        self.arm(False)
        if self._runner and not self._runner.done():
            self._runner.cancel()
        self._broken = None
        self.unmark()
        if was_busy:
            self.show(DONE, self.tr("stopped"), fold=1.8)
        else:
            self._rest()

    def pause(self) -> None:
        """The person wants a moment, without giving up."""
        if self._question_kind == "long":
            self._settle_card(True)
        if self.busy and not self.paused:
            self._pause(soft=False)

    def takeover(self, kind: str) -> None:
        """The person's own hand moved the mouse or pressed a key; the driver has already stopped."""
        if kind in ("button", "key"):
            self.second.flush()                         # or words from before would let the AI go on while they work themselves
        self._hand_at = time.monotonic()
        if kind == "key":
            self.guard.person_typed()
        if not self.busy or self._card:
            self.gen += 1                               # the driver has ended the old one for good and would refuse every later step
            self.driver.cast("gen", n=self.gen)
            if self.busy:
                self.task.gen = self.gen
            return
        soft = kind in ("move", "scroll") and (not self.paused or self._soft_pause)
        if self.paused:
            if self._soft_pause and not soft:
                self._soft_pause = False                # from a nudge to real work: now wait to be told
                self._say_paused()
            return
        self.task.notes.append("The person used the mouse or keyboard themselves in between; look at what is there now.")
        self._pause(soft)

    def hand(self, kind: str) -> None:
        """More of the same while we are paused."""
        self._hand_at = time.monotonic()
        if kind != "move":
            self.takeover(kind)

    def _pause(self, soft: bool) -> None:
        self.paused, self._soft_pause = True, soft
        self._voice_at = time.monotonic()               # they may want to say how it goes on: keep listening for a while
        self._resumed.clear()
        self.arm(False)
        self._break_off()
        self._say_paused()

    def _say_paused(self) -> None:
        """Nobody is told to say something while nobody listens, or on a computer without a microphone."""
        self.show(PAUSED, self.tr("paused"), "" if self._soft_pause else self.tr("paused_sub" if self.mic_on else "paused_sub_deaf"))

    def _unpause(self) -> None:
        self.paused = self._soft_pause = False
        self._resumed.set()

    def resume(self) -> None:
        if self.paused:
            self._unpause()
        elif self.state == ERROR and not self.busy:
            t, self._broken = self._broken, None
            if t is None:                               # no request was hurt, and what was wrong may be put right by now
                self.trouble_code = ""
                self._rest()
                return
            t.outcome, t.told_end = None, False
            t.failures = t.same = t.empty_answers = 0
            t.notes.append("The person asks you to try again.")
            self._run(t)

    def _break_off(self) -> None:
        """End the running turn. The driver drops what is queued and lets go of every key and button."""
        self.gen += 1
        self.driver.cast("gen", n=self.gen)
        if self._turn and not self._turn.done():
            self._turn.cancel()                         # this also ends the AI's answer, see Brain

    # ================================================================ a request, from its first word to its end

    def _run(self, t: Task, plain: str = "") -> None:
        self.task, self.trouble_code, self.agreed = t, "", ""
        self._runner = asyncio.create_task(self._work(t, plain), name=f"request-{t.n}")
        # As a callback and not inside _work: a request that is stopped before it has begun must end properly too.
        self._runner.add_done_callback(lambda _: self._finish(t))

    async def _work(self, t: Task, plain: str) -> None:
        try:
            if self.paused:
                await self._until_resumed()
            if plain and await self._without_ai(t, plain):
                return
            await self.mind.start()
            while t.outcome is None:
                await self.hands_off(writing=False)     # the next picture would be taken for nothing, and the next question asked too early
                if self.paused:
                    await self._until_resumed()
                    continue
                if t.turns - t.asked_at >= self.settings["go_on_after"]:
                    t.asked_at = t.turns
                    if not await self.confirm(t, Ask("long", "")):
                        t.outcome = t.outcome or ("stopped", "")
                        break
                    continue                            # they may have asked for a pause instead
                turn = self._turn = asyncio.create_task(Turn(self, t).run(), name=f"turn-{t.n}.{t.turns + 1}")
                try:
                    await turn
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        turn.cancel()
                        raise                           # we ourselves were stopped, not only this turn
        except asyncio.CancelledError:
            if t.outcome is None:
                t.outcome = ("stopped", "")
        except BrainError as e:
            self._trouble(t, e)
            self.lacks(e)
        except WireError as e:
            self._trouble(t, what_stops(e) or "unknown", f"{e.code}: {e}")
            if e.code == "not_allowed" and not self.lacks(e.details.get("what", "")):      # not waited for: they may press "try again" before it has answered
                self._allowing = asyncio.create_task(self._let_them_allow(e.details.get("what", "")), name="allow")
        except Exception as e:                          # a bug of ours must not leave the bar saying "working" forever
            self.trace(f"request failed: {e!r}")
            self._trouble(t, "unknown", repr(e))
        finally:
            self.arm(False)

    async def _until_resumed(self) -> None:
        """Wait for the word to go on, or, after a mere nudge of the mouse, until the hand has left it."""
        while self.paused:
            rest = self.settings["hand_wait_s"] - (time.monotonic() - self._hand_at) if self._soft_pause else 3600
            if rest <= 0:
                self._unpause()
                return
            try:
                await asyncio.wait_for(self._resumed.wait(), rest)
            except asyncio.TimeoutError:
                pass

    async def _without_ai(self, t: Task, text: str) -> bool:
        """Carry out a plain command directly. False when it has to go to the AI after all."""
        t.gen = self.gen
        q = quick.match(text)
        if q is None and quick.depends_on_program(text):
            try:
                app = (await self.driver.call("focused", timeout=0.4)).get("app", "")
            except WireError:
                return False
            q = quick.match(text, app)
        if q is None:
            return False
        for a in q.actions:
            try:
                self.show(ACTING, self.caption(a))
                await self.hands.act(a, None, t.gen)
            except WireError as e:
                if q.maybe and e.code == "no_app":
                    return False
                if e.code in ("person", "cancelled"):
                    if len(t.said) > 1:
                        return False                    # broken off by something new they said: the AI gets both
                    t.outcome = ("stopped", "")
                    return True
                raise
            t.actions += 1
            t.first_action = t.first_action or time.monotonic()
            t.steps.append(Step(a.raw, True))
        if len(t.said) > 1:
            t.notes.append(f"Already carried out for the first request, without you: {'; '.join(a.raw for a in q.actions)}")
            return False
        t.outcome = ("done", "")
        self.aside = (self.aside + [f"Done since then without you, because it was a plain command: {text} "
                                    f"({'; '.join(a.raw for a in q.actions)})."])[-5:]
        return True

    async def _let_them_allow(self, what: str) -> None:
        """Beside our card comes the system's own question, or the page of its settings that the card speaks of."""
        try:
            await self.driver.call("allow", what=what, timeout=5)
        except WireError as e:
            self.trace(f"allow {what}: {e}")

    def _trouble(self, t: Task, what: BrainError | str, detail: str = "") -> None:
        e = what if isinstance(what, BrainError) else BrainError(what, detail)
        self._broken = t
        t.outcome = ("fail", self._in_words(e.code, e.says))
        self.report(e)

    def _in_words(self, code: str, own: Both | None) -> str:
        """own: the words that a brain has brought along for a code that nobody here knows."""
        return own[0 if self.settings["language"] == "th" else 1] if own else self.tr(code if code in TEXTS else "unknown")

    def report(self, what: BrainError | str, detail: str = "") -> None:
        """Say in the bar what is wrong and what to do about it. what: a key of texts.TEXTS, or what the AI has raised."""
        e = what if isinstance(what, BrainError) else BrainError(what, detail)
        code, resets_at = e.code, e.resets_at
        self.trace(f"problem {code}: {e}")
        self.trouble_code = code
        if self.busy and (self._card or self.paused):
            return                                      # the bar would take the question away; what is wrong shows with the next step
        sub = ""
        if code == "limit" and resets_at:
            sub = self.tr("limit_sub", time.strftime("%H:%M" if resets_at - time.time() < 72_000 else "%d/%m %H:%M", time.localtime(resets_at)))
        elif e.fix or code != "limit" and code + "_sub" in TEXTS:
            sub = self._in_words(code + "_sub", e.fix)
        self.show(ERROR, self._in_words(code, e.says), sub)

    def _finish(self, t: Task) -> None:
        """Exactly once per request: tell everyone how it ended and put the bar to rest."""
        if t.told_end:
            return
        t.told_end = True
        what, text = t.outcome = t.outcome or ("stopped", "")
        seconds = round(time.monotonic() - t.started, 2)
        asked = " / ".join(s.text.removeprefix(ANSWER) for s in t.said)
        if self._broken is not t:
            self.history.append(f"{asked} -> {what}" + (f": {text}" if text else ""))
            del self.history[:-20]
        self.log.append({"asked": asked, "result": what, "text": text, "seconds": seconds, "at": time.time(),
                         "steps": [{"line": s.line, "ok": s.ok, "why": s.why} for s in t.steps[-200:]]})
        del self.log[:-20]
        self.emit("task", asked=asked, result=what, text=text, seconds=seconds, turns=t.turns, actions=t.actions,
                  first_action_ms=round((t.first_action - t.started) * 1000) if t.first_action else None)
        if self.task is not t:
            return
        self._unpause()
        self._voice_at = time.monotonic()               # they may want to answer: keep listening for a while
        if what == "done" and not text and not t.actions and t.said[-1].spoken:
            self._rest()                                # the words were not meant for us
        elif what == "done":
            self.show(DONE, text or self.tr("done"), fold=6 if text else 1.5)
        elif what == "stopped" and text or what == "fail" and self._broken is not t:
            self._broken = t                            # nobody answered, or the AI itself gave up: it can be tried again,
            self.show(ERROR, text or self.tr("unknown"))    # and that stays on the screen until they come back
        elif what == "stopped" and self.state not in (DONE, IDLE, LISTENING):
            self.show(DONE, self.tr("stopped"), fold=1.8)

    # ================================================================ asking the person

    def _open_card(self, what: str, /, **shown: Any) -> Card:
        self._card = Card(f"c{next(self._ids)}", what, asyncio.get_running_loop().create_future(), shown, time.monotonic())
        self.arm(False)                                 # they need the mouse to answer
        if what != "guide":
            self.ui.cast(what, id=self._card.id, **shown)
        return self._card

    def _close_card(self, card: Card) -> None:
        if self._card is card:
            self._card = None
        self.ui.cast("close_card", id=card.id)

    def answer(self, id_: str, yes: bool | None, all_: bool = False) -> None:
        """yes: None when a phone showed the question and nobody answered it in time."""
        if self._card and self._card.id == id_ and self._card.kind == "confirm" and not self._card.answer.done():
            self._settle_card("all" if yes and all_ else yes)
        elif yes is False and id_ == self.agreed and self.busy:
            self.agreed = ""
            self.task.notes.append("The person has taken back their yes before the step was carried out. Do not take it.")
            self.guard.new_instruction()
            self._break_off()

    def reply(self, id_: str, text: str) -> None:
        self._first_what_was_said()
        if self._card and self._card.id == id_ and self._card.kind == "ask":
            self._settle_card(text.strip())

    def shown(self, id_: str) -> None:
        """Only now can they see this question, on a phone. What they began to say before is no answer to it."""
        if self._card and self._card.id == id_:
            self._card.opened = time.monotonic()

    def person_click(self, x: int, y: int) -> None:
        if self._card and self._card.kind == "guide":
            self._settle_card((x, y))

    def _settle_card(self, value: Any) -> None:
        if not self._card.answer.done():
            self._card.answer.set_result(value)
            self._answered_at = time.monotonic()
            self.agreed = self._card.id if value and self._question_kind not in ("ask", "guide", "long") else ""

    async def _answer_to(self, card: Card, countdown: float | None = None) -> Any:
        """The person's answer, None when nobody gave one. A countdown ends in a yes by itself, but not once they have begun
        to speak or to write: that may be "not yet"."""
        def until() -> float:
            if countdown:
                return card.opened + countdown
            begun = max(self._voice_at, self._draft_at) + TO_FINISH - card.opened
            return card.opened + max(self.settings["answer_wait_s"], min(begun, DEFAULTS["answer_wait_s"]))
        while True:
            left = max(0.05 if self.second.waiting else 0.0, until() - time.monotonic())
            try:
                return await asyncio.wait_for(asyncio.shield(card.answer), min(left, 0.1) if countdown else left)
            except asyncio.TimeoutError:
                if card.answer.done():
                    return card.answer.result()         # a "no" in the last instant counts
                if countdown and (self._drafting or self._voice_at > card.opened):
                    countdown = None
                    card.shown["seconds"] = None
                    self.ui.cast(card.kind, id=card.id, **card.shown)
                elif time.monotonic() >= until() and not self.second.waiting:       # what they have said may be the answer
                    return True if countdown else None

    async def confirm(self, t: Task, ask: Ask, a: Action | None = None, frame: Frame | None = None) -> bool:
        """Show what is about to happen and wait for a yes."""
        placed = a is not None and a.x is not None
        if placed:
            await self.hands.remember(a, frame, t.gen)
        if a:                                           # whether to go on is only asked when nothing waits, see _work
            await self.hands_off(writing=False)         # what they had said before the question was there is no answer to it
        wait = None
        if self.settings["confirm"] == "countdown" and ask.kind == "send" and (not placed or MESSAGE.fullmatch(clean(ask.name))):
            wait = self.settings["countdown_s"]         # only for messages; the rest always needs a word
        title, seen = self.tr(title_of(ask.kind, f"{ask.name} {ask.note}")), t.confirmed.get(ask.kind, 0)
        detail, note = self._describe(t, ask, a, frame)
        self.show(CONFIRM, title, detail)
        if placed:
            x, y = frame.css(a.x, a.y)
            self.mark([{"op": "circle", "x": x, "y": y, "r": 34, "label": ""}])
        card = self._open_card("confirm", title=title, detail=detail, note=note, kind=ask.kind, seconds=wait,
                               offer_all=seen > 0 and ask.kind in OFFER_ALL)
        self.emit("confirm", id=card.id, title=title, detail=detail, note=note, kind=ask.kind)
        try:
            yes = await self._answer_to(card, wait)
        finally:
            self._close_card(card)
            self.unmark()
        if yes is None:
            t.outcome = ("stopped", self.tr("no_answer"))       # nobody is there; do not wait all night
        elif yes:
            self.agreed = card.id if a else ""          # also when a countdown has run out
            t.confirmed[ask.kind] = seen + 1
            ask.shown, ask.at = f"{detail}\n{note}", (a.x, a.y) if placed else None
            self.guard.agree(ask, all_=yes == "all")
            if not self.paused:
                self.show(ACTING, self.caption(a) if a else self.tr("working"))
        self.arm(a is not None, moves=False)            # they have pressed the button with the mouse, and their hand still moves
        return bool(yes)

    def _describe(self, t: Task, ask: Ask, a: Action | None, frame: Frame | None) -> tuple[str, str]:
        """What stands on the card. First the facts as we read them ourselves: where (the bar shows this line quietly), the
        question above the button or the amount, what was written and to whom; for a command only the command. Then, apart
        from the facts because it may be wrong, what the AI says will happen."""
        if a is None:
            return "", f"“{short(t.said[0].text, 160)}”"
        said = a.note or ("" if clean(a.label).lower() in ask.name.lower() else a.label)       # not once more what stands there already
        note = [self.tr("ai_says", short(said, 200))] if said else []
        front = frame.screen.active or {}
        title = short(BROWSER.sub("", front.get("title") or ""), 80)        # never a program's id: nobody knows org.gnome.Nautilus
        if ask.kind in ("command", "answer"):
            if ask.kind == "answer" and ask.note:
                note.append(self.tr("answers", ask.note))
            if re.search(r"[@:/]", title) and self.guard.in_terminal:       # "malee@server: ~" says on which computer
                note.append(self.tr("in_terminal", title))
            if ask.name.startswith("…"):
                note.append(self.tr("half_seen" if self.guard.in_terminal else "half_seen_elsewhere"))
            return ask.name.replace("↵", self.tr("only_enter")), "\n".join(note)
        if a.x is not None:
            name = short(ask.name or a.label, 160)
            lines = [self.tr("ask_detail", name, title) if title else f"“{name}”", ask.note]
        else:
            lines = [title, ask.name if ask.name != a.label else "", ask.note]
        if ask.kind in LEAVES:
            lines += self.guard.written(front.get("title") or "")
        return "\n".join(dict.fromkeys(line for line in lines if line)), "\n".join(note)

    async def question(self, t: Task, text: str) -> None:
        """The AI wants to know something."""
        await self.hands_off(writing=False)
        self.show(ASK, text)
        card = self._open_card("ask", text=text)
        self.emit("ask", id=card.id, text=text)
        try:
            if await self._answer_to(card) is None:
                t.outcome = ("stopped", self.tr("no_answer"))
        finally:
            self._close_card(card)
            if card.answer.done():                      # also when something new has ended the turn in this very moment
                t.said.append(Said(ANSWER + card.answer.result(), own=card.own))

    async def guide(self, t: Task, a: Action, frame: Frame) -> None:
        """Show the person where to click, and wait until they have."""
        await self.hands_off(writing=False)
        self.show(ACTING, a.label or self.tr("waiting_you"), self.tr("waiting_you"))
        self.mark([shape(a, frame)], clicks=True)
        card = self._open_card("guide", text=a.label)
        self.emit("guide", x=a.x, y=a.y, r=a.n, ry=a.y2, label=a.label)
        try:
            got = await self._answer_to(card)
            if isinstance(got, tuple):
                inside = ((got[0] - a.x) / a.n) ** 2 + ((got[1] - a.y) / a.y2) ** 2 <= 1.4 ** 2
                t.notes.append(f"The person clicked {'inside your circle' if inside else f'somewhere else, at {got[0]} {got[1]}'}.")
                await self.hands.settle(Action("key", text="enter"), t.gen, final=True, person=True)    # it may open something
            elif got:
                t.notes.append("The person says this step is done.")
            else:
                t.outcome = ("stopped", self.tr("no_answer"))
        finally:
            self._close_card(card)
            self.unmark()

    # ================================================================ drawings and colours

    def mark(self, ops: list[dict], *, clicks: bool = False) -> None:
        """Draw over the screen. clicks: report where the person clicks; otherwise watch for the page changing below."""
        self._marks = True
        self.ui.cast("mark", ops=ops)
        self.driver.cast("watch", clicks=clicks, changes=not clicks)

    def unmark(self) -> None:
        if self._marks:
            self._marks = False
            self.ui.cast("unmark")
            self.driver.cast("watch", clicks=False, changes=False)

    def screen_changed(self, share: float) -> None:
        """Drawings point at things; when those are gone, so are the drawings."""
        if self._marks and share > 0.25 and not self.busy:
            self.unmark()

    def recolour(self, pairs: str) -> None:
        """The person asked for other colours: background=#102030 text=white."""
        theme = recoloured(self.settings["theme"], pairs)
        try:
            self.settings.set("theme", theme)
        except ValueError:
            return                                      # a colour name nobody knows: keep the old one
        self.ui.cast("theme", **theme)
