"""The window of the first start between the core and the page, without a screen."""
import json

import pytest

from khubin.ui.start import Start


class View:
    all: list = []

    def __init__(self, name, heard, died, *, exact=False, ink=False):
        assert name == "welcome" and ink
        self.heard, self.died, self.told, self.open = heard, died, [], True
        View.all.append(self)

    def load(self): ...

    def tell(self, text):
        assert self.open, "nobody speaks to a page that was thrown away"
        self.told.append(json.loads(text))

    def close(self):
        self.open = False

    def says(self, event, **p):
        self.heard(json.dumps({"e": event, "p": p}))


class PanelHost:
    id = 7

    def __init__(self, kit, size, smallest, closed):
        self.closed, self.view, self.seen, self.called = closed, None, False, ""

    def fill(self, view):
        self.view = view

    def title(self, text):
        self.called = text

    def show(self):
        self.seen = True

    def hide(self):
        self.seen = False


class Kit:
    def after(self, ms, f): ...


@pytest.fixture
def played():
    View.all, told = [], []
    system = type("System", (), {"View": View, "PanelHost": PanelHost})
    return Start(Kit(), system, lambda event, p: told.append((event, p))), told


def test_from_the_core_to_the_page_and_back(played):
    start, told = played
    start.send("theme", background="", text="", accent="")
    start.send("welcome", step="hello")                         # before there is a page
    start.window(True, False, "Khubin")
    assert start.host.seen and start.host.called == "Khubin" and not View.all[0].told
    View.all[0].says("ready")
    assert [m["e"] for m in View.all[0].told] == ["theme", "welcome"]
    View.all[0].says("welcome", do="start", value="")
    View.all[0].says("ready_for_nothing")
    assert told == [("welcome", {"do": "start", "value": ""})]


def test_it_steps_aside_and_comes_back_with_the_same_page(played):
    start, _ = played
    start.window(True, False, "Khubin")
    View.all[0].says("ready")
    start.window(True, True, "Khubin")
    assert not start.host.seen and start.page
    start.send("welcome", step="control")
    start.window(True, False, "Khubin")
    assert start.host.seen and len(View.all) == 1 and View.all[0].told[-1]["p"] == {"step": "control"}


def test_closing_goes_through_the_core_and_the_page_is_gone(played):
    start, told = played
    start.window(True, False, "Khubin")
    start.host.closed()
    assert told == [("welcome", {"do": "close"})] and start.page
    start.window(False, False, "Khubin")
    assert start.page is None and not View.all[0].open and start.host.view is None
    start.send("welcome", step="voice")
    start.window(True, False, "Khubin")
    View.all[1].says("ready")
    assert View.all[1].told == [{"e": "welcome", "p": {"step": "voice"}}]


def test_a_page_that_dies_is_told_everything_again(played):
    start, _ = played
    start.window(True, False, "Khubin")
    start.send("welcome", step="see")
    start.send("scroll", direction="down", next="Go on")
    View.all[0].says("ready")
    View.all[0].died("killed")
    View.all[0].told.clear()
    View.all[0].says("ready")
    assert View.all[0].told == [{"e": "welcome", "p": {"step": "see"}}]
