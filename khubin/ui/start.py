"""The window of the first start, which later shows single pages of it: an ordinary one like the settings, and like them it has a page only while it is open.

It decides nothing. The core says what stands in it (welcome), what the list in it does (scroll) and whether it is there (welcome_window); what the
person does in it goes to the core as welcome {do, value}.
"""
from __future__ import annotations

from typing import Any, Callable

from .page import Page
from .system import Kit, System


class Start:
    SIZE, SMALLEST = (900, 680), (560, 460)

    def __init__(self, kit: Kit, system: System, tell: Callable[[str, dict], None]):
        """tell: an event for the core."""
        self._kit, self._system, self._tell = kit, system, tell
        self.host = system.PanelHost(kit, self.SIZE, self.SMALLEST, self._closed)
        self.page: Page | None = None
        self._last: dict[str, dict[str, Any]] = {}              # for a page that comes later, or again

    def window(self, open: bool, aside: bool, title: str) -> None:
        """aside: it steps aside while the AI shows something, or does it, and would hide just that. The program below is in front again then."""
        if not open:
            self._forget()
        elif aside:
            self.host.hide()
        else:
            if self.page is None:
                self.page = Page(self._kit, self._system.View, "welcome", self._heard, self._again, ink=True)
                self.host.fill(self.page.view)
                self._again()
            self.host.title(title)
            self.host.show()

    def send(self, event: str, /, **p: Any) -> None:
        if event != "scroll":                                   # that is a moment, and nothing to repeat
            self._last[event] = p
        if self.page:
            self.page.send(event, **p)

    def _again(self) -> None:
        for event, p in self._last.items():
            self.page.send(event, **p)

    def _heard(self, event: str, p: dict) -> None:
        if event == "welcome":
            self._tell(event, p)
        elif event == "copy":
            self._kit.copy(p["text"])

    def _closed(self) -> None:
        self._tell("welcome", {"do": "close"})                  # the core answers with window(open=False)

    def _forget(self) -> None:
        self._last.pop("welcome", None)                         # the next page is about something else, and must not begin with this one
        self.host.hide()
        if self.page:
            self.host.fill(None)
            self.page.view.close()
            self.page = None
