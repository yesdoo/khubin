"""The small language the AI writes: one action per line, run as soon as the line is complete.

    click 512 304 "Search box"
    type "openai skydive"
    key enter

Coordinates are pixels of the picture the AI was last shown. A line that is not a
known action is treated as a remark and never executed.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterator

from .. import host

# What a line may start with -> the canonical verb.
VERBS = {
    # mouse
    "click": "click", "double": "double", "double_click": "double", "doubleclick": "double", "triple": "triple",
    "right": "right", "right_click": "right", "rightclick": "right", "middle": "middle",
    "move": "move", "hover": "move", "drag": "drag", "scroll": "scroll",
    # keyboard
    "type": "type", "key": "key", "press": "key", "hold": "hold",
    # going places
    "open": "open", "url": "url", "focus": "focus",
    # time and looking
    "wait": "wait", "look": "look", "zoom": "zoom",
    # talking and drawing
    "say": "say", "ask": "ask", "circle": "circle", "box": "box", "arrow": "arrow", "text": "text", "draw": "draw",
    "clear": "clear", "style": "style", "speed": "speed", "mute": "mute", "guide": "guide",
    # the end
    "done": "done", "fail": "fail",
}

# These touch the person's computer; the others only talk, draw or wait.
TOUCHING = {"click", "double", "triple", "right", "middle", "move", "drag", "scroll", "type", "key", "hold", "open", "url",
            "focus"}
# After one of these, nothing later in the same reply is run.
ENDING = {"look", "zoom", "ask", "done", "fail", "guide"}

DIRECTIONS = {"up", "down", "left", "right"}
# The keys that are held during a click: what the AI calls them -> what the driver does.
MODIFIERS = {"ctrl": "ctrl", "shift": "shift", "alt": "alt", "super": "super"}
if host.COMMAND == "super":
    MODIFIERS |= {"cmd": "super", "command": "super", "control": "ctrl", "option": "alt", "opt": "alt"}


@dataclass
class Action:
    verb: str
    x: int | None = None
    y: int | None = None
    x2: int | None = None
    y2: int | None = None
    n: int = 1                       # scroll notches, wait milliseconds, half the width of an oval (half its height is y2)
    text: str = ""                   # what to type, say, open; key names
    label: str = ""                  # the AI's own name for the target, shown to the person and used by the guard
    note: str = ""                   # what will happen, in the AI's words, for the person who has to say yes to it
    direction: str = ""
    mods: list[str] = field(default_factory=list)
    serious: bool = False            # the AI marked the line with "!": it has real consequences
    raw: str = ""

    @property
    def touches(self) -> bool:
        return self.verb in TOUCHING

    @property
    def ends_reply(self) -> bool:
        return self.verb in ENDING


class BadLine(ValueError):
    """The line starts like an action but cannot be understood; the message says what was expected."""


_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
_NUM = re.compile(r"^[<(\[]?-?\d+(?:\.\d+)?[>)\],;]?$")
_ESC = {"n": "\n", "t": "\t", '"': '"', "\\": "\\", "r": ""}


# Copied from a page, these may stand in a text unseen. A terminal takes some of them for Enter or for a key, and nobody would have looked at what follows.
_BREAKS = re.compile(r"\r\n?|[\x0b\x0c\x85\u2028\u2029]")
_CONTROL = re.compile(r"[\x00-\x08\x0e-\x1f\x7f-\x9f]")


def _unescape(s: str) -> str:
    s = _CONTROL.sub("", _BREAKS.sub("\n", s))
    return re.sub(r"\\(.)", lambda m: _ESC.get(m.group(1), m.group(0)), s, flags=re.S)


def _num(tok: str) -> int:
    return round(float(tok.strip("<([])>,;")))


# Words of an English sentence, which stand in no name and in no short answer.
_JOINS = {"the", "an", "this", "that", "these", "it", "its", "your", "then", "first", "now", "next", "and", "but", "so", "to", "with", "in", "on", "at", "up", "for", "from", "by",
          "if", "when", "because", "again", "here", "is", "are", "was", "has"}
_TALK = re.compile(r"""right(?:,|\s+(?:now|away|after|before|here|there|side|below|above|next|under|beside)\b) | double[\s-]*check | middle\s+of\b | move\s+(?:on|ahead|forward|along)\b
    | hold\s+on\b | key\s+(?:points?|things?|is)\b | look\s+(?:at|for|like)\b | text\s+(?:in|is|on|says|of|field|box)\b | box\s+(?:is|has|says|now)\b | arrow\s+(?:is|points)\b""", re.X)


def _is_talk(s: str, verb: str, rest: str, bare: list[str]) -> bool:
    """A sentence that only begins like an action: "done with the first field, now the second" would end the request as finished. Only lines without
    quotes come here, and in doubt they are actions. "click the Save button" is none of these but an error, on purpose: passed over as talk, what comes
    after it would be carried out all the same."""
    if _TALK.match(s):
        return True
    words = [w.strip(",;.") for w in bare]
    joins = rest.isascii() and not _JOINS.isdisjoint(words)
    if verb in ("clear", "mute"):
        return joins
    if verb not in ("open", "url", "focus", "say", "ask", "done", "fail") or s[len(s) - len(rest):] != rest or re.match(r"\w+:", s):
        return False
    if rest.startswith((",", ";")):
        return True
    if verb == "url":
        return len(bare) > 1 and not re.search(r"[.:/]", bare[0])
    if verb in ("open", "focus") and not rest[:1].islower():        # Call of Duty, The plan for May - Writer; but not "Settings and look at it"
        return joins and " - " not in rest and words[-1][:1].islower()
    return joins and rest[:1].islower() and not rest.endswith("?") or verb == "open" and rest.isascii() and len(bare) > 5


def _side_by_side(rest: str) -> bool:
    """The first two numbers outside quotes are a place. In "3 times on the 2 icons" they are none."""
    bare = [t for t in _QUOTED.sub(" ", rest).split() if any(c.isalnum() for c in t)]
    at = [i for i, t in enumerate(bare) if _NUM.match(t)][:2]
    return all(t.lower() in ("x", "y", "x:", "y:", "and") for t in bare[at[0] + 1:at[1]]) if len(at) == 2 else True


def parse_line(line: str) -> Action | None:
    """One line -> Action, None for an empty line or a remark. Raises BadLine for a broken action."""
    raw = line.strip()
    s = raw.strip("`").strip()
    if s.startswith(("- ", "* ")):
        s = s[2:].strip()
    s = re.sub(r"^\d+[.)]\s+", "", s)
    serious = s.startswith("!")
    s = s.lstrip("! ")
    if not s or s.startswith(("#", "//")):
        return None
    m = re.match(r"([A-Za-z_]+)\b[:]?\s*(.*)$", s, re.S)
    if not m or m.group(1) != m.group(1).lower() or m.group(1) not in VERBS:
        return None
    verb, rest = VERBS[m.group(1)], m.group(2).strip()
    a = Action(verb, serious=serious, raw=raw)

    # split into quoted strings and bare words, keeping order
    quoted: list[str] = []
    bare: list[str] = []
    pos = 0
    for q in _QUOTED.finditer(rest):
        bare += rest[pos:q.start()].split()
        quoted.append(_unescape(q.group(1)))
        pos = q.end()
    tail = rest[pos:]
    if tail.count('"') and not tail.startswith('" '):
        # an opening quote that never closed: keep what follows it as text rather than lose it
        i = tail.index('"')
        bare += tail[:i].split()
        quoted.append(_unescape(tail[i + 1:]))
    else:
        bare += tail.split()
    nums = [_num(t) for t in bare if _NUM.match(t)]
    words = [t.strip(",;").lower() for t in bare if not _NUM.match(t)]

    if not quoted and not serious and len(nums) < 2 and _is_talk(s, verb, rest, bare):
        return None

    def need(k: int, what: str) -> None:
        if len(nums) < k or k == 2 and not _side_by_side(rest):
            raise BadLine(f"{verb} needs {what}")

    if verb in ("click", "double", "triple", "right", "middle", "move"):
        need(2, "x y")
        a.x, a.y = nums[0], nums[1]
        a.mods = [MODIFIERS[w] for w in re.split(r"[+\s]+", " ".join(words)) if w in MODIFIERS]
        # Without the quotes it is still the name, and the guard has to see it.
        a.label = quoted[0] if quoted else " ".join(t for t in bare if not _NUM.match(t) and not set(t.lower().split("+")) <= MODIFIERS.keys())
    elif verb == "drag":
        need(4, "x1 y1 x2 y2")
        a.x, a.y, a.x2, a.y2 = nums[:4]
        a.label = quoted[0] if quoted else ""
    elif verb == "scroll":
        need(2, "x y direction amount")
        a.x, a.y = nums[0], nums[1]
        a.direction = next((w for w in words if w in DIRECTIONS), "")
        if not a.direction:
            raise BadLine("scroll needs a direction: up, down, left or right")
        a.n = max(1, min(50, nums[2] if len(nums) > 2 else 5))
    elif verb == "type":
        if not quoted:
            raise BadLine('type needs the text in double quotes')
        a.text = quoted[0]
    elif verb in ("key", "hold"):
        # key ctrl+s | key down 3 | key enter "send the message" | key "ctrl+a" | key "down" 3 | key "enter" "send the message"
        if quoted and rest.startswith('"'):
            bare.insert(0, quoted.pop(0))                               # the key itself stands in quotes; its name may follow
        if len(bare) > 1 and (count := bare[-1].lstrip("x×")).isdecimal():
            bare, a.n = bare[:-1], int(count)
        parts = [t for t in bare if t != "+"] or bare[:1]               # "ctrl + c" and "ctrl c" mean ctrl+c
        combo = "+".join(t.strip("+") for t in parts) if len(parts) > 1 else "".join(parts)
        a.label = quoted[0] if quoted else ""
        a.text = re.sub(r"\s*\+\s*(?=\S)", "+", combo.strip()).lower()
        if not a.text:
            raise BadLine(f"{verb} needs a key name")
        a.n = max(1, min(5000 if verb == "hold" else 50, a.n))
    elif verb in ("open", "url", "focus", "say", "ask", "done", "fail"):
        a.text = quoted[0] if quoted else rest
        if verb in ("open", "url", "focus", "ask", "say") and not a.text.strip():
            raise BadLine(f"{verb} needs text in double quotes")
    elif verb == "wait":
        if nums:
            a.n = max(20, min(10_000, nums[0] * (1000 if nums[0] <= 10 and "ms" not in rest else 1)))
        else:
            a.n = 0
            a.text = words[0] if words else "settle"
    elif verb == "look":
        pass
    elif verb == "zoom":
        need(4, "x y width height")
        a.x, a.y, a.x2, a.y2 = nums[:4]
    elif verb in ("guide", "circle"):
        # guide x y rx ry "what the person should click": draw an oval around it, then wait for the person to do it
        need(2, "x y rx ry")
        a.x, a.y, a.n = nums[0], nums[1], max(8, min(900, nums[2] if len(nums) > 2 else 30))
        a.y2 = max(8, min(900, nums[3])) if len(nums) > 3 else a.n
        a.label = quoted[0] if quoted else ""
    elif verb == "box":
        need(4, "x y width height")
        a.x, a.y, a.x2, a.y2 = nums[:4]
        a.label = quoted[0] if quoted else ""
    elif verb == "arrow":
        need(4, "x1 y1 x2 y2")
        a.x, a.y, a.x2, a.y2 = nums[:4]
        a.label = quoted[0] if quoted else ""
    elif verb == "text":
        need(2, 'x y "text"')
        a.x, a.y = nums[0], nums[1]
        a.text = quoted[0] if quoted else ""
        if not a.text:
            raise BadLine('text needs x y "text"')
    elif verb == "draw":
        if not quoted or not re.fullmatch(r"[MmLlHhVvCcSsQqTtAaZz0-9eE\s,.+-]{1,6000}", quoted[0]):
            raise BadLine('draw needs an SVG path in double quotes, such as "M100 100 L300 200"')
        a.text = quoted[0]
        a.label = quoted[1] if len(quoted) > 1 else ""
    elif verb == "style":
        pairs = dict(re.findall(r"(background|text|accent)\s*[:=]?\s*[\"']?(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3}|[a-z]+)", rest))
        if not pairs:
            raise BadLine("style needs background, text or accent followed by a colour")
        a.text = " ".join(f"{k}={v}" for k, v in pairs.items())
    elif verb == "speed":
        a.text = words[0] if words else (quoted[0].lower() if quoted else "")
        if a.text not in ("slow", "normal", "fast"):
            raise BadLine("speed needs slow, normal or fast")
    if a.touches and len(quoted) > 1:
        a.note = quoted[1]
    return a


def _open_quote(s: str) -> bool:
    return len(re.findall(r'(?<!\\)"', s)) % 2 == 1


def is_action(line: str) -> bool:
    try:
        return not _open_quote(line) and parse_line(line) is not None
    except BadLine:
        return False


class LineReader:
    """Feed it the AI's reply as it arrives; it yields each complete line exactly once.

    A line only counts when its newline has arrived, so half a line left behind by an
    interruption is never executed.

    The AI is told to write line breaks in text as \\n. If it writes a real one inside
    the quotes of a `type` line, the following lines are joined on until the quote
    closes, except that a line which is itself a valid action ends the text: a
    forgotten quote must not turn the next actions into typed text.
    """

    def __init__(self) -> None:
        self._buf = ""
        self._held: str | None = None

    @property
    def rest(self) -> str:
        """The line that is still being written."""
        return "" if self._held is not None else self._buf

    def feed(self, piece: str) -> Iterator[str]:
        self._buf += piece
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            yield from self._line(line.rstrip("\r"))

    def _line(self, line: str) -> Iterator[str]:
        if self._held is not None:
            joined = self._held + "\n" + line
            if is_action(line):
                held, self._held = self._held, None
                yield held
                yield line
            elif _open_quote(joined) and len(joined) < 20_000:
                self._held = joined
            else:
                self._held = None
                yield joined
        elif re.match(r"[\s`*!-]*type\b", line) and _open_quote(line):
            self._held = line
        else:
            yield line

    def finish(self) -> Iterator[str]:
        """What is left of a reply that ended normally. Do not call this after an interruption."""
        rest, self._buf = self._buf, ""
        if rest.strip():
            yield from self._line(rest)
        if self._held is not None:
            held, self._held = self._held, None
            yield held
