"""The person's settings: one small JSON file, checked on every change so that a bad value can never stop Khubin."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .. import host

log = logging.getLogger("khubin")
COLOUR = re.compile(r"#[0-9a-fA-F]{6}\Z")
HOTKEY = re.compile(r"(?:(?:ctrl|alt|shift|super)\+)+(?:[a-z0-9]|f\d{1,2}|space|enter|tab|escape|insert|pause|home|end|"
                    r"[`\-=\[\];',./\\])\Z")

DEFAULTS: dict[str, Any] = {
    "language": "th",
    "ai": {"way": "", "of": {}, "agreed": []},          # see ways/__init__.py
    "model": "standard",
    "speed": "normal",
    "confirm": "ask",
    "countdown_s": 5,
    "answer_wait_s": 300,               # so long a question waits before the request is given up
    "go_on_after": 40,                  # pictures for the AI before the person is asked whether to go on
    "hand_wait_s": 1.6,                 # seconds without a movement of the mouse before the AI goes on after a mere nudge
    "instructions": "",
    "hotkey": host.DEFAULTS["hotkey"],
    "listen_on_open": True,
    "mic": "",
    "hearing": {"way": "own", "of": {}},                # who turns speech into words, see hearing.py. No key ever stands here
    "mic_off_s": 60,                    # seconds without a voice after which the microphone closes; 0: never by itself
    "sentence_end_s": 0.6,              # so much silence ends a sentence
    "sensitivity": "normal",            # how readily a sound is taken for a voice
    "theme": {"background": "", "text": "", "accent": ""},
    "position": "center",
    "remote": {"on": False, "devices": []},
    "start_early": True,
    "fetch_speech": True,               # get the speech recognition by ourselves, once they have agreed to it in the start; see models.py
    "first": {},                        # how far somebody has come in the first five minutes, see first_run.py
    "blocked_apps": ["1Password", "Bitwarden", "KeePassXC", "KeePass", "LastPass", "Dashlane", "Proton Pass", "Enpass", "NordPass", "RoboForm", "iCloud Passwords",
                     # pages of the browsers, by their titles
                     "Password Manager", "Google Password Manager", "Microsoft Password Manager", "Bitwarden Web Vault", *host.DEFAULTS["blocked_apps"]],
    "updates": True,
    "debug_log": False,
}


def _one_of(*allowed: str) -> Callable[[Any], bool]:
    return lambda v: isinstance(v, str) and v in allowed


def _between(least: float, most: float, whole: bool = True, or_0: bool = False) -> Callable[[Any], bool]:
    kinds = int if whole else (int, float)
    return lambda v: isinstance(v, kinds) and not isinstance(v, bool) and (least <= v <= most or or_0 and v == 0)


def _theme(v: Any) -> bool:
    return (isinstance(v, dict) and set(v) == {"background", "text", "accent"}
            and all(isinstance(c, str) and (c == "" or COLOUR.match(c)) for c in v.values()))


def _remote(v: Any) -> bool:
    return isinstance(v, dict) and set(v) == {"on", "devices"} and isinstance(v["on"], bool) and isinstance(v["devices"], list) \
        and all(isinstance(d, dict) for d in v["devices"])


def _ai(v: Any) -> bool:
    return (isinstance(v, dict) and set(v) == {"way", "of", "agreed"} and isinstance(v["way"], str) and len(v["way"]) <= 20
            and isinstance(v["agreed"], list) and len(v["agreed"]) <= 20 and all(isinstance(a, str) and len(a) <= 40 for a in v["agreed"])
            and isinstance(v["of"], dict) and len(v["of"]) <= 20 and all(isinstance(about, dict) and _about(about) for about in v["of"].values()))


def _address(v: str) -> bool:
    """Whoever asks one like "http://[::1" for its host gets an error: with it Khubin would not start."""
    try:
        return bool(urlsplit(v))
    except ValueError:
        return False


def _about(v: dict) -> bool:
    texts = {k: x for k, x in v.items() if k in ("address", "model", "kind")}
    budget = v.get("budget", 0)
    return (all(isinstance(x, str) and len(x) <= 500 for x in texts.values()) and _address(v.get("address", ""))
            and set(v) <= {*texts, "budget", "free", "grid"}
            and all(isinstance(v.get(k, True), bool) for k in ("free", "grid")) and isinstance(budget, (int, float)) and not isinstance(budget, bool) and 0 <= budget <= 10_000)


def _hearing(v: Any) -> bool:
    return (isinstance(v, dict) and set(v) == {"way", "of"} and _hearer(v["way"]) and isinstance(v["of"], dict)
            and all(_hearer(way) and isinstance(about, dict) and _heard_by(about) for way, about in v["of"].items()))


def _heard_by(v: dict) -> bool:
    return (set(v) <= {"address", "model", "seconds"} and all(isinstance(v.get(k, ""), str) and len(v.get(k, "")) <= 500 for k in ("address", "model"))
            and _address(v.get("address", "")) and _between(0, 600, whole=False)(v.get("seconds", 0)))


_hearer = _one_of("own", "openrouter", "openai", "other")
VALID: dict[str, Callable[[Any], bool]] = {
    "language": _one_of("th", "en"),
    "ai": _ai,
    "model": _one_of("standard", "careful", "light"),
    "speed": _one_of("slow", "normal", "fast"),
    "confirm": _one_of("ask", "countdown"),
    "countdown_s": _between(3, 30),
    "answer_wait_s": _between(30, 3600),
    "go_on_after": _between(5, 500),
    "hand_wait_s": _between(0.5, 10, whole=False),
    "instructions": lambda v: isinstance(v, str) and len(v) <= 4000,
    "hotkey": lambda v: isinstance(v, str) and bool(HOTKEY.match(v)),
    "listen_on_open": lambda v: isinstance(v, bool),
    "mic": lambda v: isinstance(v, str) and len(v) <= 300,
    "hearing": _hearing,
    "mic_off_s": _between(5, 3600, or_0=True),
    "sentence_end_s": _between(0.4, 3, whole=False),
    "sensitivity": _one_of("low", "normal", "high"),
    "theme": _theme,
    "position": _one_of("left", "center", "right"),
    "remote": _remote,
    "start_early": lambda v: isinstance(v, bool),
    "fetch_speech": lambda v: isinstance(v, bool),
    "first": lambda v: isinstance(v, dict) and set(v) <= {"agreed", "past", "done"} and len(json.dumps(v)) < 1000,
    "blocked_apps": lambda v: isinstance(v, list) and len(v) <= 200 and all(isinstance(a, str) and 0 < len(a) <= 100 for a in v),
    "updates": lambda v: isinstance(v, bool),
    "debug_log": lambda v: isinstance(v, bool),
    "at_login": lambda v: isinstance(v, bool),          # not in our file: the system knows it
}


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or host.config_dir() / "settings.json"
        self._v: dict[str, Any] = json.loads(json.dumps(DEFAULTS))
        self.problem = ""               # why the file on disk could not be used, if so
        self.older = False              # it was written before there was a choice of AIs: only one could be connected, see App._take_over
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            self.problem = f"{self.path}: {e}"
            return
        if not isinstance(raw, dict):
            self.problem = f"{self.path}: not a settings file"
            return
        for k, v in raw.items():
            if k in DEFAULTS and VALID[k](v):
                self._v[k] = v          # anything unknown or out of range keeps its default
        self.older = "ai" not in raw
        if "first" not in raw:          # written before there was a first start. Its owner has nothing to learn, only something to agree to
            self._v["first"] = {"past": ["try", "show", "do", "voice"]}

    def __getitem__(self, key: str) -> Any:
        return self._v[key]

    def all(self) -> dict[str, Any]:
        return {**json.loads(json.dumps(self._v)), "at_login": host.login_is_on()}

    def set(self, key: str, value: Any) -> None:
        """Raises ValueError for an unknown key or a value that makes no sense. When it cannot be written down (the disk is
        full), it still counts until Khubin is closed."""
        if key not in VALID or not VALID[key](value):
            raise ValueError(f"this is no value for {key}")     # without the value: it may be the person's own words
        try:
            if key == "at_login":
                host.login_switch(value)
            else:
                self._v[key] = value
                self._save()
        except OSError as e:
            log.error("settings could not be saved: %s", e)

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=host.PRIVATE)
        if self.problem:                # what the person has written may still be in there, for instance their instructions
            os.replace(self.path, self.path.with_suffix(".damaged"))
            self.problem = ""
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".settings-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._v, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)  # never leave half a file behind
        except OSError:
            Path(tmp).unlink(missing_ok=True)
            raise
