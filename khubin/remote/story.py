"""What the page shows: the state now, the open question, and what has happened lately.

The core tells us the same things it tells the bar. A phone, though, comes and goes: it locks, changes networks, gets
reloaded. So the last events are kept here (in memory only) and numbered, and a page that comes back asks for the ones
it has not seen.
"""
from __future__ import annotations

import secrets
import time
from collections import deque
from dataclasses import dataclass, field

from ..core.texts import tr
from .access import fingerprint

KEPT = 200

# Steps worth a line on the phone, and what texts.py calls them. Looking and waiting are not among them.
STEPS = {"click": "do_click", "triple": "do_click", "middle": "do_click", "double": "do_double", "right": "do_right",
         "drag": "do_drag", "scroll": "do_scroll", "type": "do_type", "key": "do_key", "hold": "do_key", "open": "do_open",
         "focus": "do_open", "url": "do_url", "move": "do_move"}


@dataclass
class Card:
    """A question that waits for the person: confirm (yes or no), ask (an answer in words), guide (a click by hand)."""
    what: str
    id: str
    title: str = ""
    detail: str = ""
    note: str = ""                      # what the AI says about it, apart from the facts
    kind: str = ""
    offer_all: bool = False
    seconds: float | None = None        # it goes ahead by itself after this long
    since: float = field(default_factory=time.monotonic)

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.id, self.kind, self.title, self.detail, self.note)

    def message(self, seconds: float | None) -> dict:
        return {"t": "card", "card": self.what, "id": self.id, "title": self.title, "detail": self.detail, "note": self.note, "kind": self.kind,
                "all": self.offer_all, "goes_ahead": self.seconds is not None, "seconds": seconds}


def _text(value: object) -> str:
    """As it will reach the page: half a character (a lone surrogate) would arrive as something else and spoil the
    fingerprint of a question."""
    return str(value or "").encode("utf-8", "replace").decode()


def _short(text: str, most: int) -> str:
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


class Story:
    def __init__(self, language: str):
        self.language = language
        self.state = {"t": "state", "state": "idle", "text": "", "sub": ""}
        self.card: Card | None = None
        self.usage: dict = {}
        self.run = secrets.token_hex(4)     # another one means that the numbers below begin again
        self._items: deque[dict] = deque(maxlen=KEPT)
        self._n = 0
        self._said = ("", 0.0)

    def missed(self, run: object, n: object) -> dict:
        """What a page has to hear when it comes (back). `whole`: this replaces everything it shows."""
        known = run == self.run and isinstance(n, int)
        return {"t": "story", "run": self.run, "whole": not known, "missed": True,
                "items": [i for i in self._items if not known or i["n"] > n]}

    def add(self, kind: str, **more) -> dict:
        self._n += 1
        item = {"n": self._n, "at": round(time.time()), "kind": kind, **more}
        self._items.append(item)
        return {"t": "story", "items": [item]}

    def adopt(self, now: dict) -> None:
        """Before a page joins: what the core says about the present counts, not what we remember."""
        self.language = now.get("language") or self.language
        state, text = now.get("state") or "idle", _text(now.get("text"))
        if (state, text) != (self.state["state"], self.state["text"]) or now.get("sub"):
            self.state = {"t": "state", "state": state, "text": text, "sub": _text(now.get("sub"))}
        card = now.get("card")
        if not card:
            self.card = None
        elif not self.card or self.card.id != card.get("id"):
            self.card = self._card(card.get("card") or ("confirm" if "title" in card else "ask"), card)

    def event(self, name: str, p: dict) -> list[dict]:
        """One event from the core. Returns what the page has to hear; a new question is in `card` instead."""
        act = getattr(self, f"_on_{name}", None)
        return act(p) if act else []

    # ---------------------------------------------------------------- what the core reports

    def _on_state(self, p: dict) -> list[dict]:
        state = {"t": "state", "state": p.get("state") or "idle", "text": _text(p.get("text")), "sub": _text(p.get("sub"))}
        same = all(state[k] == self.state[k] for k in ("state", "text"))
        if same and ("sub" not in p or state["sub"] == self.state["sub"]):
            return []                                       # the core says it once for the bar and once for everybody
        self.state = state
        return [state]

    def _on_transcript(self, p: dict) -> list[dict]:
        """wait: they have finished, but a slower recogniser is still at work on the sentence."""
        text, final = _text(p.get("text")), bool(p.get("final"))
        words = {"t": "words", "text": "" if final else text, "wait": bool(p.get("wait")) and not final}
        return [words, self.add("you", text=text, spoken=True)] if final and text else [words]

    def _on_say(self, p: dict) -> list[dict]:
        text, now = _text(p.get("text")), time.monotonic()
        before, at = self._said
        self._said = (text, now)
        if not text or (text == before and now - at < 0.5):
            return []                                       # also told twice
        return [self.add("say", text=text)]

    def _on_action(self, p: dict) -> list[dict]:
        verb, label = p.get("verb"), _text(p.get("label"))
        if verb not in STEPS:
            return []
        if verb == "type":
            label = f"“{_short(label.replace(chr(10), ' ⏎ '), 60)}”"
        elif verb == "url":
            label = label.split("://", 1)[-1].split("/", 1)[0]
        elif verb in ("key", "hold"):
            label = "+".join(part.capitalize() for part in label.split("+"))
        out = [self.add("step", text=tr(self.language, STEPS[verb], _short(label, 90)).strip(), ok=bool(p.get("ok")))]
        if isinstance(p.get("x"), (int, float)) and isinstance(p.get("y"), (int, float)):
            out.append({"t": "pointer", "x": p["x"], "y": p["y"], "verb": verb})
        return out

    def _on_task(self, p: dict) -> list[dict]:
        text = _text(p.get("text"))
        if text == self._said[0]:
            text = ""                                       # the AI has just said the same words
        return [self.add("end", result=p.get("result") or "done", text=text, seconds=p.get("seconds") or 0, steps=p.get("actions") or 0)]

    def _on_usage(self, p: dict) -> list[dict]:
        self.usage = {k: p.get(k) for k in ("used", "resets_at", "warning")}
        return [{"t": "usage", **self.usage}]

    def _on_language(self, p: dict) -> list[dict]:
        if p.get("code") not in ("th", "en"):
            return []
        self.language = p["code"]
        return [{"t": "language", "code": self.language}]

    # ---------------------------------------------------------------- questions

    def _card(self, what: str, p: dict) -> Card:
        return Card(what, str(p.get("id") or ""), _text(p.get("title") or p.get("text") or p.get("label")), _text(p.get("detail")),
                    _text(p.get("note")), str(p.get("kind") or ""), bool(p.get("offer_all")), p.get("seconds"))

    def _open(self, what: str, p: dict) -> list[dict]:
        """The question itself waits in `card`. In the story it stays readable after it has been answered. The core tells one
        a second time, without its countdown, when the person has begun to say something."""
        before, self.card = self.card, self._card(what, p)
        if before and (before.what, before.id) == (what, self.card.id):
            if before.seconds == self.card.seconds:
                self.card.since = before.since
            return []
        return [self.add("ask", text=self.card.title, detail=self.card.detail.split("\n", 1)[0])] if self.card.title else []

    def _on_confirm(self, p: dict) -> list[dict]:
        return self._open("confirm", p)

    def _on_ask(self, p: dict) -> list[dict]:
        return self._open("ask", p)

    def _on_guide(self, p: dict) -> list[dict]:
        return [*self._open("guide", p), {"t": "pointer", "x": p.get("x", 0), "y": p.get("y", 0), "verb": "guide"}]

    def _on_close_card(self, p: dict) -> list[dict]:
        if not self.card or self.card.id not in ("", p.get("id")):      # the guide event comes without an id
            return []
        id_, self.card = self.card.id, None
        return [{"t": "close", "id": id_}]
