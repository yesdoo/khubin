"""Writes recognised text the way people do: names as their owners write them, a space between Thai and English, and
without the "er" around it."""
from __future__ import annotations

import re
from typing import Iterable

THAI = "ก-ฺเ-๎"                      # letters, vowels and tone marks; not the baht sign and the Thai digits
HESITATION = {"เอ่อ", "เอ้อ", "เอิ่ม", "อืม", "อื้ม", "um", "umm", "uh", "uhm", "hmm", "er"}
# These begin words too ("อ่าน", "เออร์เรอร์"); they are hesitation when a new word visibly begins after them.
PERHAPS = {"อ่า", "อ้า", "เออ", "หืม", "ah"}
# Sounds of surprise or relief. In a sentence they stay; on their own they ask for nothing.
SOUNDS = {"อือ", "อือฮึ", "อา", "ฮา", "ฮะ", "โห", "โอ้โห", "โอ้", "โอ๊ย", "โอ้ย", "อุ๊ย", "อุ้ย", "เฮ้ย", "เฮ้อ", "ว้าว", "อ้าว", "เอ๊ะ", "อ๋อ", "ฮ่า", "ฮ่าฮ่า", "ฮ่าฮ่าฮ่า",
          "oh", "wow", "oops", "ouch", "huh", "ha", "haha", "hahaha", "ahem", "phew"}
_NEW_WORD = re.compile(r"[ เแโใไA-Za-z]")
_WORD = re.compile(r"[A-Za-z0-9]+(?:[.'’][A-Za-z0-9]+)*")
# Letters that Thai spellings of foreign names mix up, because they sound alike there.
_ALIKE = {c: f"[{group}]" for group in ("กขคฆ", "ดตทธถ", "บปพภผ", "ซสศษ", "ชฌจ", "ฟฝ", "นณ", "ใไ") for c in group}
_MARK, _SILENT = "[็่้๊๋]*", "(?:[ก-ฮ][ิุ]?์)?"


def without_hesitation(pieces: list[str]) -> list[str]:
    """Pieces as the recogniser wrote them. "Er, stop" has to be understood as "stop", and "er" alone as nothing."""
    first, last = 0, len(pieces)
    said = [p.strip().lower() for p in pieces]
    while first < last and (said[first] in HESITATION or not said[first] or said[first] in PERHAPS
                            and (first + 1 == last or _NEW_WORD.match(pieces[first + 1]))):
        first += 1
    while first < last and (said[last - 1] in HESITATION or not said[last - 1]):
        last -= 1
    rest = pieces[first:last]
    return [] if "".join(rest).strip().lower() in SOUNDS else rest


def _solid(text: str) -> str:
    """Without spaces, hyphens and capitals: "You Tube" is "youtube"."""
    return re.sub(r"[\s\-]+", "", text).lower()


def _loosely(thai: str) -> str:
    """A pattern for a Thai spelling and its variants: tone marks and silenced letters differ from writer to writer."""
    out, i = [], 0
    while i < len(thai):
        if silenced := re.match(r"[ก-ฮ][ิุ]?์", thai[i:]):
            i += silenced.end()
            continue
        if not re.match("[็่้๊๋]", thai[i]):
            out.append(_ALIKE.get(thai[i], thai[i]) + _MARK + ("" if thai[i] in "เแโใไ" else _SILENT))
        i += 1
    return "".join(out)


class Spelling:
    def __init__(self, names: dict[str, list[str]], everyday: Iterable[str] = ()):
        """names: name -> its Thai spellings. everyday: those that are English words too, and are therefore only
        written as names inside a Thai sentence."""
        self._names = {_solid(n): n for n in names}
        self._everyday = {_solid(n) for n in everyday}
        self._longest = max((len(n.split()) + 1 for n in names), default=1)
        thai = sorted(((t, n) for n, ts in names.items() for t in ts), key=lambda x: -len(x[0]))
        self._from_thai = {f"n{i}": n for i, (_, n) in enumerate(thai)}
        pattern = "|".join(f"(?P<n{i}>{_loosely(t)})" for i, (t, _) in enumerate(thai)) or r"(?!)"
        for maker, in_thai in (("Google", "กูเกิล"), ("Microsoft", "ไมโครซอฟต์")):      # "Google แมพ" is half and half
            pattern = pattern.replace(_loosely(in_thai), f"(?:{_loosely(in_thai)}|{maker}\\s*)")
        self._thai = re.compile(pattern, re.I)

    def __call__(self, text: str) -> str:
        thai = bool(re.search(f"[{THAI}]", text))
        if thai:
            text = self._thai.sub(self._translate, text)
        text = re.sub(r"[A-Za-z0-9][A-Za-z0-9 .'’\-]*", lambda m: self._run(m[0], thai), text)
        text = re.sub(f"(?<=[{THAI}ๆ])(?=[A-Za-z0-9])|(?<=[A-Za-z0-9%])(?=[{THAI}])", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def _translate(self, m: re.Match) -> str:
        if "ะ" <= m.string[m.end():m.end() + 1] <= "ฺ":
            return m[0]                                     # the word goes on: it only began like the name
        return f" {self._from_thai[m.lastgroup]} "

    def _run(self, run: str, thai: bool) -> str:
        """Names in a run of English words, the longest first."""
        words, out, end, i = list(_WORD.finditer(run)), [], 0, 0
        while i < len(words):
            for n in range(min(self._longest, len(words) - i), 0, -1):
                a, b = words[i].start(), words[i + n - 1].end()
                name = self._names.get(_solid(run[a:b]))
                # "One note" and "we chat" are names only where nobody would say the words themselves.
                if name and (thai or _solid(name) not in self._everyday and n <= len(re.split(r"[\s\-]", name))):
                    out += [run[end:a], name]
                    end, i = b, i + n
                    break
            else:
                i += 1
        return "".join(out) + run[end:]
