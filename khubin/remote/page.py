"""One signed-in page on a phone or Mac: what it may ask for, and what it is sent.

It lives as long as its connection. When that ends, for whatever reason, the microphone and the live picture end with
it; a running request goes on, because the person expects to find it done when they come back.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import TYPE_CHECKING, Any, Callable, Coroutine

from aiohttp import WSMessage, WSMsgType, web

from ..core import quick
from ..core.session import PICTURE
from ..core.texts import tr
from .access import BAD, IDLE, TOO_MANY, TROUBLE, Window, signed
from .sound import HALF, PACKET, unpack, unpack_half
from .video import Film, Shot

if TYPE_CHECKING:
    from .server import Remote

log = logging.getLogger("khubin.remote")

SILENT = 1001                           # close code: the phone no longer answers
LONGEST = 4000                          # characters in one request
SOUND = {b"\2": (PACKET, unpack), b"\3": (HALF, unpack_half)}       # what a message with sound begins with, and what follows
TOGETHER = 50                           # packets in one such message at most; the page never puts more than 5 into one
STUCK = 2000                            # messages waiting to be sent; the page will not catch up any more
GOODBYE = 6                             # seconds for the last words to get through a slow line, and for the answer

# What a page can ask for. The first are signs of the person and keep the page unlocked, the others it does by itself.
PERSON = frozenset(("submit", "reply", "answer", "resume", "listen", "draft", "back", "here", "forget"))
ITSELF = frozenset(("start", "hide", "key", "seen"))


class Page:
    def __init__(self, remote: Remote, ws: web.WebSocketResponse, transport: asyncio.BaseTransport | None, device: dict, nonce: str,
                 used: float):
        self.remote, self.device, self.over = remote, device, False
        self.used = used                # when somebody last gave a sign of being there
        self.listening = self.watching = False
        self._ws, self._transport, self._nonce = ws, transport, nonce
        self._out: asyncio.Queue[str] = asyncio.Queue()
        self._reader: asyncio.Task | None = None
        self._jobs: list[asyncio.Task] = []
        self._film: Film | None = None
        self._commands = Window(remote.limits.commands, remote.limits.commands_s)
        self._sound_at = time.monotonic()
        self._unanswered = 0            # pings
        self._hidden = False            # it is open, but the person looks at something else
        self._shown: tuple | None = None        # the question in front of the person ...
        self._answered = False
        self._until = 0.0               # ... until when a yes counts ...
        self._late: asyncio.TimerHandle | None = None
        self._closing: asyncio.Task | None = None

    # ================================================================ from the first message to the last

    async def run(self) -> None:
        self._reader = self._job(self._read(), "page-read")
        self._jobs = [self._job(self._write(), "page-write"), self._job(self._keep_watch(), "page-watch")]
        try:
            story = self.remote.story
            self.send("ok", device=self.device["name"], language=story.language, idle_s=self.remote.limits.idle_s, usage=story.usage)
            await asyncio.wait({self._reader})
        finally:
            self.let_go()
            for j in (self._reader, *self._jobs):
                j.cancel()
            await asyncio.gather(self._reader, *self._jobs, return_exceptions=True)
            if self._closing:
                await self._closing

    def _job(self, work: Coroutine[Any, Any, None], name: str) -> asyncio.Task:
        task = asyncio.create_task(work, name=name)
        task.add_done_callback(self._job_ended)
        return task

    def _job_ended(self, task: asyncio.Task) -> None:
        """A mistake of ours must not leave a page that looks alive but is not: it gets a new connection."""
        if not task.cancelled() and (e := task.exception()) and not isinstance(e, ConnectionError):
            log.error("%s failed", task.get_name(), exc_info=e)
            self.end(TROUBLE, "trouble")

    async def _read(self) -> None:
        async for m in self._ws:
            await self._take(m)
            if self.over:
                break

    async def _take(self, m: WSMessage) -> None:
        if m.type is WSMsgType.TEXT:
            try:
                said = json.loads(m.data)
                what = said["t"]
            except (ValueError, KeyError, TypeError, RecursionError):
                what = None
            if isinstance(what, str):
                self._hear(what, said)
            else:
                self.end(BAD, "message")
        elif m.type is WSMsgType.BINARY:
            self.send("got")            # the page waits for it before it sends much more, see uplink.js
            size, open_ = SOUND.get(m.data[:1], (0, None))
            if self.listening and open_ and len(m.data) % size == 1 and len(m.data) <= 1 + TOGETHER * size:
                self._sound_at = time.monotonic()
                self._ask(self.remote.hub.pcm, open_(m.data[1:]))
        elif m.type is WSMsgType.PING:
            await self._ws.pong(m.data)
        elif m.type is WSMsgType.PONG:
            self._unanswered = 0

    def end(self, code: int, why: str = "") -> None:
        """Close the connection. From this moment on nothing that still arrives on it counts."""
        if not self.over:
            self.let_go()
            self.over = True
            self._closing = asyncio.create_task(self._close(code, why))
            self.remote.left(self)

    async def _close(self, code: int, why: str) -> None:
        """Say why, and wait until the page has heard it. A page that only sees its line break comes back at once, and
        would take control away from the device that has just got it. That is why nobody may be reading any more: aiohttp
        would then hang up without waiting for the page's own goodbye, and a browser that is just sending something throws
        away what it has not read yet."""
        if self._reader:
            self._reader.cancel()
            await asyncio.wait({self._reader})
        try:
            await asyncio.wait_for(self._ws.close(code=code, message=why.encode()), GOODBYE + 1)
        except (asyncio.TimeoutError, ConnectionError, RuntimeError):
            log.info("the page did not say goodbye")
        if isinstance(self._transport, asyncio.Transport) and self._transport.get_write_buffer_size():
            self._transport.abort()     # this phone is gone; the connection would stay half open for minutes

    async def wait_closed(self, seconds: float) -> None:
        if self._closing:
            await asyncio.wait({self._closing}, timeout=seconds)

    def let_go(self) -> None:
        """Nobody is at the page any more: no microphone, no live picture, no open question here."""
        self._listen(False, dropped=True)
        self._watch(False)
        self._put_card_away()

    async def _keep_watch(self) -> None:
        """Is the phone still there, is the person, is sound still coming?"""
        limits = self.remote.limits
        ping_at = time.monotonic() + limits.ping_s
        while True:
            await asyncio.sleep(min(1, limits.ping_s / 4, limits.idle_s / 4, limits.sound_s / 4))
            now = time.monotonic()
            if now - self.used > limits.idle_s:
                self.end(IDLE, "idle")
                return
            if self.listening and now - self._sound_at > limits.sound_s:
                self._listen(False, dropped=True)
                self.send("mic", on=False, why="no_sound")
            self.remote.keep_language()
            if self.watching:
                self.remote.keep_watching()
            if now >= ping_at:
                if self._unanswered >= 2:
                    self.end(SILENT, "silent")
                    return
                ping_at = now + limits.ping_s
                self._unanswered += 1
                try:                    # with a phone out of reach there may be no room left even for this
                    await asyncio.wait_for(self._ws.ping(), 1)
                except (asyncio.TimeoutError, ConnectionError):
                    pass

    # ================================================================ what the page is sent

    def send(self, what: str, **more: Any) -> None:
        self._put({"t": what, **more})

    def _put(self, message: dict) -> None:
        if self.over:
            return
        if self._out.qsize() > STUCK:
            self.end(SILENT, "stuck")
            return
        self._out.put_nowait(json.dumps(message))

    async def _write(self) -> None:
        while True:
            await self._ws.send_str(await self._out.get())

    def tell(self, messages: list[dict]) -> None:
        """Something happened: a list from Story.event(), and perhaps a new question."""
        if not self._film:
            return                      # it has not said yet that it is ready; then it gets everything at once
        for m in messages:
            if m["t"] == "pointer":
                self._point(m)
                continue
            if m["t"] == "close":
                self._put_card_away()
            self._put(m)
        self._show_card()

    def _point(self, m: dict) -> None:
        """Where the AI acts, as a share of the picture. It counts in pixels of its own, smaller one of the same screen."""
        if shot := self.remote.shot:
            w, h = shot.size
            k = max(w / PICTURE[0], h / PICTURE[1])
            self.send("pointer", x=round(m["x"] * k / w, 4), y=round(m["y"] * k / h, 4), verb=m["verb"])

    def picture(self, shot: Shot) -> None:
        if self._film:
            self._film.picture(shot)

    # ================================================================ what the page asks for

    def _hear(self, what: str, m: dict) -> None:
        if what == "stop":              # first of all, never counted, never refused
            self._listen(False, dropped=True)       # before it: what the ears are just telling of this sentence is over too then
            self._ask(self.remote.hub.stop)
            self.used = time.monotonic()
            self.send("stopped")
        elif what == "ack":
            if self._film and isinstance(m.get("n"), int):
                self._film.painted(m["n"])
        elif what == "beat":
            self.send("beat")
        elif not self._commands.add():
            self.end(TOO_MANY, "commands")
        elif what in PERSON or what in ITSELF:
            if what in PERSON:
                self.used = time.monotonic()
            getattr(self, f"_do_{what}")(m)

    def _ask(self, wish: Callable[..., None], *args: Any) -> bool:
        """Pass a wish on to the core. If it fails there, the person must not lose the connection, and with it Stop."""
        try:
            wish(*args)
            return True
        except Exception:
            log.exception("the core could not carry out %s", getattr(wish, "__name__", wish))
            self.send("hint", key="trouble")
            return False

    @staticmethod
    def _words(m: dict) -> str:
        text = m.get("text")
        return text.strip()[:LONGEST].encode("utf-8", "replace").decode() if isinstance(text, str) else ""

    def _remember(self, text: str, m: dict) -> None:
        """What the person typed becomes part of the story. `by` lets the page find the line it has already shown."""
        self.tell([self.remote.story.add("you", text=text, spoken=False, by=str(m.get("by") or "")[:40])])

    def _do_submit(self, m: dict) -> None:
        if not (text := self._words(m)):
            return
        if self._is_yes(text):          # that has to be signed for exactly this question, and typed words are not
            self.send("hint", key="use_button", by=str(m.get("by") or "")[:40])
            return
        self._remember(text, m)
        self._ask(self.remote.hub.submit, text)

    def _is_yes(self, text: str) -> bool:
        """Whether the core would take these words for a yes; it asks in the same way (Session._answered_with). Going on after
        many steps is no risk, and there any word will do."""
        card = self.remote.story.card
        return (card is not None and card.what == "confirm" and card.kind != "long"
                and (quick.word_for(text, card.kind) == "yes" or (card.offer_all and quick.yes_to_all(text, card.kind))))

    def _do_reply(self, m: dict) -> None:
        card = self.remote.story.card
        if (text := self._words(m)) and card and card.what == "ask" and card.id == m.get("id"):
            self._remember(text, m)
            self._ask(self.remote.hub.reply, card.id, text)

    def _do_resume(self, m: dict) -> None:
        card = self.remote.story.card
        if card and card.what == "guide":       # they have done by hand what the AI showed them; the core waits for a word
            self._ask(self.remote.hub.submit, "continue")
        else:
            self._ask(self.remote.hub.resume)

    def _do_listen(self, m: dict) -> None:
        self._listen(m.get("on") is True, dropped=m.get("dropped") is True)

    def _do_draft(self, m: dict) -> None:
        """They have begun to say or write something while a step was about to go ahead by itself."""
        self._ask(self.remote.hub.drafting, True)

    def _do_seen(self, m: dict) -> None:
        """Only now can the person see this question. The phone's sound takes as long to get here as the question took to get
        there, so by the core's own clock a word said before that would look like an answer to it."""
        card = self.remote.story.card
        if card and self._shown and card.id == m.get("id") == self._shown[0]:
            self._ask(self.remote.hub.shown, card.id)

    def _do_forget(self, m: dict) -> None:
        self.remote.revoke(self.device["id"])

    def _do_here(self, m: dict) -> None:
        """The person touched the page. That it counts as a sign of them is all there is to it."""

    def _do_start(self, m: dict) -> None:
        """The page has loaded what it needs. Tell it where we are and what it has missed."""
        if self._film:
            return
        self._film = Film(self._ws.send_bytes, self.remote.encoder_for(h264=m.get("video") == "h264"))
        self._jobs.append(self._job(self._film.run(), "page-film"))
        self._put(self.remote.story.missed(m.get("run"), m.get("since")))
        self._put(self.remote.story.state)
        self._show_card()
        self._watch(True)

    def _do_hide(self, m: dict) -> None:
        """The person looks at something else: no picture, and a question waits until they are back."""
        self._hidden = True
        self._listen(False, dropped=True)
        self._watch(False)
        self._put_card_away()
        if self._film:
            self._film.pause()

    def _do_back(self, m: dict) -> None:
        self._hidden = False
        if self._film:
            self._film.go_on()
        self._watch(True)
        self._show_card()

    def _do_key(self, m: dict) -> None:
        if self._film:
            self._film.start_over()

    # ---------------------------------------------------------------- microphone and picture

    def _listen(self, on: bool, dropped: bool = False) -> None:
        """`dropped`: nobody has ended it, the sound just does not come any more. Then the last sentence was not said to its
        end, and the core must not act on it: "send it ... no, wait" without its last words would be a yes."""
        if on == self.listening or self.over:
            return
        self.listening, self._sound_at = on, time.monotonic()
        done = self._ask(self.remote.hub.listen, on, dropped, self.device["name"])
        if on and not (done and self.remote.now().get("mic")):
            self.listening = False      # the core cannot listen now and has told the person why
            self.send("mic", on=False, why="")

    def core_microphone(self, on: bool) -> None:
        """on: the core listens to a paired device. It ends that by itself: after a long silence, because they said so, because the
        recogniser failed, or because somebody speaks at the computer now. Where that needs a word it says it itself."""
        if not on and self.listening:
            self.listening = False
            self.send("mic", on=False, why="")

    def heard(self) -> None:
        """Words come from the microphone: somebody is there."""
        if self.listening:
            self.used = time.monotonic()

    def _watch(self, on: bool) -> None:
        on = on and self._film is not None and not self._hidden
        if on != self.watching:
            self.watching = on
            self.remote.watch(on)

    # ---------------------------------------------------------------- questions

    def _show_card(self) -> None:
        """Put the open question in front of the person. The time for a yes runs from now."""
        card = self.remote.story.card
        if not card or not self._film or self._hidden or self.over:
            return
        now = (card.id or card.what, card.fingerprint, card.seconds is not None)
        if now == self._shown or (self._shown and self._shown[0] == now[0] and self._answered):
            return
        self._put_card_away()
        self._shown = now
        left: float | None = None
        if card.seconds is not None:    # it goes ahead by itself: the core does the counting
            left = max(0.0, card.seconds - (time.monotonic() - card.since))
            self._until = float("inf")
        elif card.what == "confirm":
            left = self.remote.limits.card_s
            self._until = time.monotonic() + left
            self._late = asyncio.get_running_loop().call_later(left, self._too_late, card.id)
            # The core may be set to give up sooner. It does that itself, and not on somebody who is just answering.
            left = max(0.0, min(left, card.since + self.remote.now().get("answer_wait_s", 3600) - time.monotonic()))
        self._put(card.message(left))

    def _put_card_away(self) -> None:
        self._shown, self._answered = None, False
        self._until = 0.0
        self._stop_clock()

    def _stop_clock(self) -> None:
        if self._late:
            self._late.cancel()
            self._late = None

    def _too_late(self, id_: str) -> None:
        """Nobody answered while the question was in front of them. That is no yes, but they have not said no either: the core
        ends the request and offers to go on with it."""
        self._until, self._answered = 0.0, True
        self._late = None
        self.send("hint", key="too_late")
        self._ask(self.remote.hub.answer, id_, None)

    def _do_answer(self, m: dict) -> None:
        """A yes counts when it is signed with this device's key, on this very connection, for the words that were shown, in
        time, and once. Anything else is a no."""
        card = self.remote.story.card
        if not card or card.what != "confirm" or not self._until or not (card.id == m.get("id") == self._shown[0]):
            return                      # not the question that is open here, or answered already
        word = m.get("word")
        yes = ((word == "true" or (word == "all" and card.offer_all)) and time.monotonic() < self._until
               and signed(self.device["key"], m.get("sig"), f"decide|{self._nonce}|{card.id}|{card.fingerprint}|{word}"))
        self._until, self._answered = 0.0, True         # one question, one answer
        self._stop_clock()
        if not yes and word != "false":
            log.warning("an approval was not valid and counts as no")
            self.send("hint", key="refused")
        else:
            self.tell([self.remote.story.add("you", text=tr(self.remote.story.language, "yes" if yes else "no"), spoken=False)])
        self._ask(self.remote.hub.drafting, False)      # whatever they had begun to say: this is their answer
        self._ask(self.remote.hub.answer, card.id, yes, yes and word == "all")
