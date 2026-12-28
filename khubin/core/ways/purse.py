"""What an AI has cost, in US dollars, and the most that the person wants to spend in a month."""
from __future__ import annotations

import json
import logging
import os
import tempfile
from contextlib import suppress
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from ... import host
from ..brain import Usage

log = logging.getLogger("khubin")


class Purse:
    """An estimate from the tokens that the service reports; the exact sum stands on its own pages. Only sums are kept, nothing about what was
    asked. All conversations with one AI share a purse: Mind has two, and what the spare one costs is paid too."""

    def __init__(self, path: Path | None = None, budget: float = 0.0):
        self.path, self.budget = path, budget           # budget: dollars a month after which we stop; 0 for none
        self.guessed = False                            # since the start there was an answer whose price nobody has told us
        self._v: dict[str, Any] = {}
        try:
            v = json.loads(path.read_text("utf-8")) if path else {}
            self._v = {"day": str(v["day"]), "today": float(v["today"]), "month": float(v["month"])} if v else {}
        except (OSError, ValueError, KeyError, TypeError):
            pass                                        # it begins at zero: better than a program that does not start

    def _turn_page(self) -> dict[str, Any]:
        now = date.today().isoformat()
        if self._v.get("day") != now:
            same_month = self._v.get("day", "")[:7] == now[:7]
            self._v = {"day": now, "today": 0.0, "month": self._v["month"] if same_month else 0.0}
        return self._v

    @property
    def today(self) -> float:
        return self._turn_page()["today"]

    @property
    def month(self) -> float:
        return self._turn_page()["month"]

    @property
    def empty(self) -> bool:
        return 0 < self.budget <= self.month

    def add(self, usd: float) -> None:
        v = self._turn_page()
        v["today"], v["month"] = v["today"] + usd, v["month"] + usd
        if self.path is None:
            return
        tmp = ""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=host.PRIVATE)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".spent-")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({k: round(x, 6) if isinstance(x, float) else x for k, x in v.items()}, f)
            os.replace(tmp, self.path)
        except OSError as e:
            log.error("what was spent could not be written down: %s", e)
            if tmp:                                     # a full disk, or on Windows somebody who just reads the old one: one more would stay each time
                with suppress(OSError):
                    os.unlink(tmp)

    def show(self, u: Usage) -> None:
        """How much of the budget is gone, in the words in which the bar hears of a limit."""
        if self.budget:
            u.limit, u.used, u.resets_at = "budget", self.month / self.budget, round(_first_of_next_month().timestamp())
            u.warning = u.used >= 0.8
        elif u.limit == "budget":                       # they have taken it back
            u.limit, u.used, u.resets_at, u.warning = "", None, None, False


def _first_of_next_month() -> datetime:
    return datetime.combine((date.today().replace(day=1) + timedelta(days=32)).replace(day=1), datetime.min.time())
