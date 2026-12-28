"""What we promise about sound is true for everybody. With our own speech recognition no sound leaves the computer, with a service that somebody has chosen it
does. So a promise names the exception in the same breath, or it is one of the few that are only shown while ours is in use."""
import importlib.util
import re
from pathlib import Path

import pytest

from khubin.core.first_words import HEARERS, HERE, OURS, WAYS, WORDS
from khubin.ui.words import ALL, MORE

ROOT = Path(__file__).parents[1]
STAYS = re.compile(r"(?=.*\b(?:voice|speech|sound)\b)(?=.*(?:\bstays?\b|\bleaves?\b|\btext on (?:this|your)\b))|(?=.*เสียง)(?=.*(?:ไม่ออก|ออกจากเครื่อง|ส่งออก|เป็นข้อความใน))", re.I | re.S)
UNLESS = re.compile(r"unless you choose|another speech recognition|Khubin's own|เว้นแต่|ฟังเสียงอื่น|ของคู่บินเอง|คู่บินฟังเสียงเอง", re.I)
A_MINUTE = re.compile(r"\b(?:a|one|1) minute of silence|เงียบ\S* ?(?:1|หนึ่ง) นาที", re.I)
# Shown only while our own speech recognition is in use, or about nothing else: first_run.py, settings.js and voice.js see to that, and have tests of their own.
ONLY_WITH_OURS = {HERE, OURS, MORE["about_voice"], MORE["speech_sub"]}


def paragraphs(name):
    """A line that begins with spaces belongs to the one before."""
    return re.split(r"\n(?!\s+\S)", (ROOT / name).read_text("utf-8-sig"))


def mac():
    spec = importlib.util.spec_from_file_location("mac_build", ROOT / "packaging/mac/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return [text for texts in build.TEXTS.values() for text in texts.values()]


@pytest.mark.parametrize("place, least", [("README.md", 1), ("README.th.md", 1), ("PRIVACY.md", 4), ("SECURITY.md", 0), ("site/site.js", 1), ("packaging/win/before.en.txt", 1),
                                          ("packaging/win/before.th.txt", 1), ("docs/linux.md", 0), ("packaging/notes.md", 0), ("packaging/mac/build.py", 2)])
def test_what_stands_outside_of_the_program_names_the_exception(place, least):
    said = [p for p in (mac() if place.endswith("build.py") else paragraphs(place)) if STAYS.search(p)]
    assert len(said) >= least, "nothing found: has the sentence gone, or does this test no longer see it?"
    assert not [p for p in said if not UNLESS.search(p)] and not A_MINUTE.search("\n".join(said))


def test_the_mac_asks_for_the_network_also_for_the_speech_recognition():
    asks = [text for text in mac() if "network" in text or "เครือข่าย" in text]
    assert len(asks) == 2 and "speech recognition" in asks[0] and "ระบบฟังเสียง" in asks[1]


def test_the_way_to_a_page_is_written_as_its_buttons_are_called():
    ways = [" > ".join(("⋮", *(ALL[key][i] for key in ("settings", "sec_voice", "hear_change")), HEARERS[-1].name[i])) for i in (0, 1)]
    recipe = (ROOT / "docs/speech-at-home.md").read_text("utf-8")
    assert all(f"**{way}**" in recipe for way in ways)
    for i, name in enumerate(("README.th.md", "README.md")):
        text = (ROOT / name).read_text("utf-8")
        assert all(f"{ALL['settings'][i]} > {ALL[key][i]}" in text for key in ("sec_voice", "set_remote")), name


def test_whoever_removes_it_hears_first_what_deletes_their_keys():
    """On Ubuntu the script leaves them in the keyring, also with --all, and the page with its command did not say so. Under Voice the button is only seen
    after "Change"."""
    for name in ("PRIVACY.md", "docs/linux.md"):
        text = (ROOT / name).read_text("utf-8")
        for i in (0, 1):
            line = next((x for x in text.splitlines() if f"**{ALL['ai_leave'][i]}**" in x), "")
            assert all(" > ".join(ALL[key][i] for key in ("settings", *way)) in line for way in (("sec_ai",), ("sec_voice", "hear_change"))), name


def test_what_the_program_says_is_only_shown_where_it_is_true():
    pairs = [p for w in WORDS.values() for p in (w.title, *w.lines, *w.steps, w.note) if p] + [p for w in (*WAYS, *HEARERS) for p in (w.sub, w.once, *w.steps, w.note) if p] + list(MORE.values())
    promises = {p for p in pairs if any(STAYS.search(text) and not UNLESS.search(text) for text in p)}
    assert promises == ONLY_WITH_OURS
    assert not [p for p in pairs if any(map(A_MINUTE.search, p))], "how long that is, everybody sets themselves"
