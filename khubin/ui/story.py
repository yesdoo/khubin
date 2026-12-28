"""What was done for a request, in the words of the bar instead of the lines the AI wrote."""
from __future__ import annotations

from ..core.actions import BadLine, parse_line
from ..core.show import caption
from .words import say

# Lines that only look, wait or end the request. A person who reads the history does not miss them.
SILENT = {"look", "zoom", "wait", "clear", "done", "fail"}
# Lines that talk or draw: the words for them, and which part of the line belongs into the words.
SPOKEN = {"say": ("did_say", "text"), "ask": ("did_ask", "text"), "guide": ("did_guide", "label"), "circle": ("did_draw", "label"),
          "box": ("did_draw", "label"), "arrow": ("did_draw", "label"), "text": ("did_draw", "text"), "draw": ("did_draw", "label"),
          "style": ("did_style", ""), "speed": ("did_speed", ""), "mute": ("did_mute", "")}
LONGEST = 160
ANSWER = "(answer to your question) "       # how the core marks an answer for the AI; the person knows that it was one


def step(line: str, language: str) -> str:
    """One line of the AI for a person, "" when it is not worth telling."""
    try:
        a = parse_line(line)
    except BadLine:
        return _short(line)
    if a is None or a.verb in SILENT:
        return ""
    if a.verb not in SPOKEN:
        return _short(caption(language, a))
    key, part = SPOKEN[a.verb]
    return _short(say(language, key, getattr(a, part) if part else "").replace("“”", "").strip())


def reason(why: str, language: str) -> str:
    """Why a step was not carried out. The core sends a short code; whatever has no words here stays unsaid."""
    return say(language, "why_" + why) if why and why.isidentifier() else ""


def told(item: dict, language: str) -> dict:
    """One request of the history as the settings page shows it."""
    steps = []
    for s in item.get("steps") or []:
        ok = bool(s.get("ok"))
        if text := step(str(s.get("line", "")), language):
            steps.append({"text": text, "ok": ok, "why": "" if ok else reason(str(s.get("why") or ""), language)})
    return {"asked": str(item.get("asked", "")).replace(ANSWER, ""), "result": str(item.get("result", "")), "text": str(item.get("text") or ""),
            "seconds": float(item.get("seconds") or 0), "at": float(item.get("at") or 0), "steps": steps}


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= LONGEST else text[: LONGEST - 1] + "…"
