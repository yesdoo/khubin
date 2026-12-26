"""The ui on a system that exists only in memory, see pretend.py."""
import pytest

from khubin.ui.app import App

from .pretend import Core, Kit, system


@pytest.fixture
def kit(monkeypatch) -> Kit:
    k = Kit()
    monkeypatch.setattr("khubin.ui.glass.monotonic", k.seconds)
    return k


@pytest.fixture
def core() -> Core:
    return Core()


@pytest.fixture
def app(kit, core) -> App:
    """Both pages are there and have been told everything."""
    a = App(core, kit, system)
    a.bar.page.view.says("ready")
    a.glass.page.view.says("ready")
    return a


@pytest.fixture
def tell(app, kit):
    """tell("say", text="hello"): as the core does it."""
    def cast(event: str, **p) -> None:
        kit.soon(lambda: app.from_core({"e": event, "p": p}))
        kit.turn()
    return cast
