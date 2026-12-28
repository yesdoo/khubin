"""Where the key for an AI comes from: the store of the system, or for the bench a file.

A Khubin on a virtual desktop has a home of its own, and so neither settings nor a key. Whoever starts the bench says which AI it shall use:

    KHUBIN_AI="openai"                                          the id of a way, see __init__.py
    KHUBIN_AI="other https://openrouter.ai/api/v1 qwen/qwen3.8-27b"     with an address and a model where the way needs them
    KHUBIN_KEY_FILE=/path/to/a/file                             with the key; for ChatGPT the file of a sign-in
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from ... import host

log = logging.getLogger("khubin")
AI, KEY_FILE = "KHUBIN_AI", "KHUBIN_KEY_FILE"
_unsaved: dict[str, str] = {}                           # keys that work but could not be saved


def given() -> tuple[str, dict[str, Any]] | None:
    """The way that the environment names, and what belongs to it. It wins over the settings."""
    way, *more = os.environ.get(AI, "").split() or [""]
    return (way, dict(zip(("address", "model"), more))) if way else None


def file() -> Path | None:
    return Path(name) if given() and (name := os.environ.get(KEY_FILE)) else None


def read(name: str) -> str:
    """ "" without one. May block for some seconds: some stores ask the person first."""
    if name in _unsaved:
        return _unsaved[name]
    try:
        return (f.read_text("utf-8") if (f := file()) else host.secret_get(name) or "").strip()
    except Exception as e:                              # never the text: nobody knows what a store of keys writes into it
        log.warning("the key could not be read: %s", type(e).__name__)
        return ""


def keep(name: str, key: str) -> bool:
    """False: it could not be saved, and is only good until Khubin is closed."""
    _unsaved.pop(name, None)
    try:
        host.secret_put(name, key)
        return True
    except OSError as e:
        log.error("the key could not be saved: %s", e)
        _unsaved[name] = key
        return False


def forget(name: str) -> bool:
    """False: the store does not let go of it."""
    _unsaved.pop(name, None)
    try:
        host.secret_delete(name)
        return True
    except OSError as e:
        log.error("the key could not be deleted: %s", e)
        return False


def on_a_desk() -> dict[str, Any]:
    """What the bench has to hand over. Only the name of the file, never the key: the bench writes down what it hands over."""
    env = {k: v for k in (AI, KEY_FILE) if (v := os.environ.get(k))}
    return {"env": env} | ({"write": [str(f.parent)]} if (f := file()) and given()[0] == "chatgpt" else {}) if env else {}
