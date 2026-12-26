"""Buttons, fields and links on the screen, by name and place: the same calls as khubin/driver/a11y.py, for the Mac.

Behind them are two readers instead of one, see ax_worker.py. Everything about time, answers that come too late and readers
that have to be replaced is in the Linux file already, and has nothing of Linux in it; it only has to be told which command
starts the reader (a11y.py.patch).

One call is new, `wake`. Between two requests the readers look at nothing, or macOS would show the person all day long that Khubin
controls other programs. So the driver has to say when they open the bar, begin to write or speak, or when a phone is connected.
"""
from __future__ import annotations

import sys
from typing import Iterable

from khubin.driver.a11y import A11y as Reader

COMMAND = [sys.executable, "-m", "mac.ax_worker"]        # "khubin.driver.mac.ax_worker" later; the launcher of pack-mac.md takes it as it is


class A11y:
    def __init__(self, command: list[str] = COMMAND) -> None:
        self._lists, self._places = Reader([*command, "lists"]), Reader([*command, "places"])

    def start(self) -> None:
        """Once `permission.scope()` is no longer "none". Without the permission the readers only end and begin again twice a minute, and
        macOS writes down a request that was refused each time."""
        self._lists.start()
        self._places.start()

    def stop(self) -> None:
        self._lists.stop()
        self._places.stop()

    @property
    def available(self) -> bool:
        """False also means that the person has not allowed it yet: see permission.scope. The readers notice by themselves when they do."""
        return self._lists.available and self._places.available

    def wait_ready(self, seconds: float) -> bool:
        return self._lists.wait_ready(seconds) and self._places.wait_ready(seconds)

    def ignore(self, windows: Iterable[int]) -> None:
        ours = list(windows)
        self._lists.ignore(ours)
        self._places.ignore(ours)

    def wake(self) -> None:
        """Somebody is about to ask for something: get ready. Takes no longer than a question; a minute after the last one it is over."""
        self._lists._call("wake", 80)
        self._places._call("wake", 80)

    def snapshot(self, active: dict | None, budget_ms: int = 140, limit: int = 60) -> list[dict]:
        return self._lists.snapshot(active, budget_ms, limit)

    def at(self, x: int, y: int, budget_ms: int = 80) -> dict:
        return self._places.at(x, y, budget_ms)

    def focused(self, budget_ms: int = 80) -> dict:
        return self._places.focused(budget_ms)
