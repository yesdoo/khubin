from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE), str(HERE.parent / "first_run")]


@pytest.fixture(autouse=True)
def nothing_is_swallowed(monkeypatch):
    """What goes wrong inside a function that C calls only shows up here."""
    seen = []
    monkeypatch.setattr(sys, "unraisablehook", lambda u: seen.append(f"{u.object}: {u.exc_type.__name__}: {u.exc_value}"))
    yield
    assert not seen
