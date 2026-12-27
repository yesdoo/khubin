"""The person's settings: one small JSON file, checked on every change so that a bad value can never stop Khubin."""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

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
    "instructions": "",
    "hotkey": host.DEFAULTS["hotkey"],
    "listen_on_open": True,
    "mic": "",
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


def _about(v: dict) -> bool:
    texts = {k: x for k, x in v.items() if k in ("address", "model", "kind")}
    budget = v.get("budget", 0)
    return (all(isinstance(x, str) and len(x) <= 500 for x in texts.values()) and set(v) <= {*texts, "budget", "free", "grid"}
            and all(isinstance(v.get(k, True), bool) for k in ("free", "grid")) and isinstance(budget, (int, float)) and not isinstance(budget, bool) and 0 <= budget <= 10_000)


VALID: dict[str, Callable[[Any], bool]] = {
    "language": _one_of("th", "en"),
    "ai": _ai,
    "model": _one_of("standard", "careful", "light"),
    "speed": _one_of("slow", "normal", "fast"),
    "confirm": _one_of("ask", "countdown"),
    "countdown_s": lambda v: isinstance(v, int) and not isinstance(v, bool) and 3 <= v <= 30,
    "instructions": lambda v: isinstance(v, str) and len(v) <= 4000,
    "hotkey": lambda v: isinstance(v, str) and bool(HOTKEY.match(v)),
    "listen_on_open": lambda v: isinstance(v, bool),
    "mic": lambda v: isinstance(v, str) and len(v) <= 300,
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
