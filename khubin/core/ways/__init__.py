"""The ways to an AI, one file each, and which of them is in use.

    claude.py, openai_key.py, gemini.py     with a key of the person's own
    chatgpt.py                              with their ChatGPT account
    other.py                                any service that speaks OpenAI's protocol, with an address and a model
    local.py                                a model on this computer
    way.py                                  what the settings can ask of each: `Way`
    hearers.py, transcribe.py               no AI, but who can turn speech into words, and how one asks them: see ../hearing.py
    net.py, keys.py, purse.py, grid.py, look_test.py       what they share

The setting "ai" says what the person has chosen: {"way": its id, "of": {id: what belongs to that way}, "agreed": [what they have agreed to]}. It is
looked up for every new conversation, so a change counts from the next request on.
"""
from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING, Any, Collection

from ..brain import Brain, BrainError
from ..settings import Settings
from . import keys

if TYPE_CHECKING:
    from .way import Way

_settings: Settings | None = None


@cache
def ways() -> dict[str, Way]:
    """In the order in which they are offered."""
    from . import chatgpt, claude, gemini, local, openai_key, other
    return {w.id: w for w in (chatgpt.WAY, claude.WAY, openai_key.WAY, gemini.WAY, other.WAY, local.WAY)}


def follow(settings: Settings) -> None:
    """From now on these are the person's settings. Without that, as in `khubin doctor`, the file is read every time."""
    global _settings
    _settings = settings


def chosen() -> str:
    """The id of the way in use, "" for none."""
    return given[0] if (given := keys.given()) else (_settings or Settings())["ai"]["way"]


def brain() -> type[Brain]:
    """The class to use. Raises BrainError when no AI has been connected yet, or when the person has to agree to something first."""
    settings, id_ = _settings or Settings(), chosen()
    ai, given = settings["ai"], keys.given()
    if not (way := ways().get(id_)):
        raise BrainError("no_key", f"there is no way {id_!r} to an AI" if id_ else "no AI has been chosen")
    about: dict[str, Any] = given[1] if given else ai["of"].get(id_, {})
    if not given and (c := way.consent(about, settings["model"])) and c.id not in ai["agreed"]:
        raise BrainError("consent", c.id, says=c.says)
    if way.purse:
        way.purse.budget = float(about.get("budget") or 0)
    return way.brain(about)


async def close(but: Collection[str] = ()) -> None:
    """Hang up and end what runs for the ways that are not in use any more."""
    for way in ways().values():
        if way.id not in but:
            await way.close()
