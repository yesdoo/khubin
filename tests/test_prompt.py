"""What the AI is told about the computer it works on. For Linux every word of it is measured, so it must not change by accident."""
import re
from pathlib import Path

import pytest

from khubin import host
from khubin.core.actions import MODIFIERS
from khubin.core.guard import combos
from khubin.core.prompt import INSTRUCTIONS, SYSTEM, WHY, system_prompt
from khubin.core.texts import TEXTS
from khubin.core.turn import what_stops
from khubin.driver.keys import BadKey, parse
from khubin.host import linux, mac, win
from khubin.wire import WireError

# The prompt with which the bench was last run, for a picture of 1456 x 819. Whoever changes a word on purpose runs the bench again (see
# DESIGN.md) and then puts the new text here.
MEASURED = Path(__file__).with_name("prompt_linux.txt")


def test_the_prompt_for_linux_is_the_measured_one():
    assert system_prompt((1456, 819), here=linux) == MEASURED.read_text("utf-8")


def test_what_the_person_always_wants_comes_last():
    whole = system_prompt((1456, 819), " Always use Chrome.\nWrite short mails. ", here=linux)
    assert whole == MEASURED.read_text("utf-8") + INSTRUCTIONS.replace("{text}", "Always use Chrome.\nWrite short mails.")
    assert "{command}" in system_prompt((1, 1), "write {command} as it is", here=mac), "their own words are not filled in"


@pytest.mark.parametrize("system", (linux, mac, win))
def test_no_gap_stays_open(system):
    text = system_prompt((1512, 982), here=system)
    assert "(1512x982)" in text and not re.search(r"\{\w+\}", text)
    assert set(system.PROMPT) <= set(re.findall(r"\{(\w+)\}", SYSTEM)), "a word that nobody reads"


def test_the_shared_text_names_no_system():
    assert not re.search(r"linux|ubuntu|gnome|windows? (?:pc|key|10|11)|\bmac\b|macos|finder|\bdock\b|taskbar|recycle|\bctrl\+|\bcmd\b", re.sub(r"\{\w+\}", "", SYSTEM), re.I)


@pytest.mark.parametrize("system,mine,others", [
    (mac, "cmd", r"\b(?:ctrl|win|super)\+[lctfsv]\b(?!opies)|taskbar|recycle bin|explorer"),
    (win, "ctrl", r"\bcmd\+|\bsuper\+|\bFinder\b|\bDock\b"),
])
def test_the_keys_in_the_examples_are_those_of_the_system(system, mine, others):
    text = system_prompt((1456, 819), here=system)
    assert f"key {mine}+l" in text and f"{mine}+f" in text and system.PROMPT["shortcut"] in text
    wrong = [m for m in re.findall(others, text) if m != "ctrl+c"]          # that one is explained
    assert not wrong


@pytest.mark.parametrize("system", (linux, mac, win))
def test_every_key_that_the_prompt_names_can_be_pressed(system):
    names = re.findall(r"\b(?:(?:ctrl|cmd|alt|shift|win)\+)+(?:[a-z]+|\d|`|\[|\])", system_prompt((1456, 819), here=system))
    assert len(names) > 5
    for name in names:
        assert len(combos(name, system.COMMAND)) == 1, name


def test_the_driver_knows_the_keys_too():
    """The guard and the driver read a key line with the same words, so nothing is pressed that was not looked at."""
    for word in ("ctrl", "shift", "alt", "option", "win", "super", "cmd", "command", "meta"):
        assert parse(f"{word}+a"), word
    with pytest.raises(BadKey):
        parse("hyperdrive+a")
    assert set(MODIFIERS.values()) == {"ctrl", "shift", "alt", "super"} and ("cmd" in MODIFIERS) == (host.COMMAND == "super")


@pytest.mark.parametrize("code,details,problem", [
    ("not_allowed", {"what": "screen"}, "not_allowed_screen"), ("not_allowed", {"what": "control"}, "not_allowed_control"), ("not_allowed", {}, "not_allowed_screen"),
    ("locked", {"by": "uac"}, "locked_uac"), ("locked", {"by": "lock"}, "locked"), ("locked", {}, "locked"), ("out_of_reach", {}, "out_of_reach"), ("blind", {}, "blind"),
    ("gone", {}, "driver_dead"), ("timeout", {}, "driver_dead"), ("stale", {}, ""), ("no_app", {}, ""),
])
def test_what_ends_a_request_and_what_only_a_step(code, details, problem):
    assert what_stops(WireError(code, "", details)) == problem and (not problem or problem in TEXTS)
    if problem and code in ("not_allowed", "locked", "out_of_reach", "blind"):
        assert code in WHY, "the AI hears of it when they try again"
