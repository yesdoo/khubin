"""Secrets in a file that only this person can read: below KHUBIN_HOME, where no test may touch their real keyring, and on a Linux desktop
that has none."""
from __future__ import annotations

import json
import os
from pathlib import Path


class KeyFile:
    def __init__(self, folder: Path):
        self.path = folder / "keys.json"

    def _all(self) -> dict[str, str]:
        try:
            found = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}

    def get(self, name: str) -> str | None:
        value = self._all().get(name)
        return value if isinstance(value, str) else None

    def put(self, name: str, value: str) -> None:
        self._write({**self._all(), name: value})

    def delete(self, name: str) -> None:
        if name in (kept := self._all()):
            del kept[name]
            self._write(kept)

    def _write(self, all_: dict[str, str]) -> None:
        import tempfile

        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".keys-")       # for nobody else to read, from its first moment on
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(all_, f)
            os.replace(tmp, self.path)
        except OSError:
            Path(tmp).unlink(missing_ok=True)
            raise
