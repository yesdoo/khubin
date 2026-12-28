"""Does the ui folder of this computer keep the contract on a real screen? See real.py. On Linux a virtual desktop is started for it;
on other systems it runs only where KHUBIN_REAL_DESKTOP=yes says that nobody uses this computer."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from . import real

PROJECT = Path(__file__).resolve().parents[2]
PROGRAM = [sys.executable, "-m", "tests.ui.real"]


def on_a_virtual_desktop() -> subprocess.CompletedProcess:
    from bench import desk as desks
    from bench.ui_gallery import close_overview
    try:
        desk, _ = desks.start(os.environ.get("KHUBIN_TEST_DESK", "ui-tests"), desks.Options(animations=True), owner=os.getpid())
    except desks.DeskError as e:
        pytest.skip(f"no virtual desktop: {e}")
    close_overview(desk)
    return desk.run(["/usr/bin/env", f"PYTHONPATH={PROJECT}", "PYTHONDONTWRITEBYTECODE=1", *PROGRAM], timeout=180)


@pytest.fixture(scope="module")
def found() -> dict[str, str]:
    """{look: why it does not hold}"""
    if sys.platform == "linux":
        r = on_a_virtual_desktop()
    elif os.environ.get("KHUBIN_REAL_DESKTOP") == "yes":
        r = subprocess.run(PROGRAM, cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", timeout=180)
    else:
        pytest.skip("it opens windows and takes the keyboard: only with KHUBIN_REAL_DESKTOP=yes, on a computer that nobody uses")
    print(r.stderr, file=sys.stderr)
    return {m["look"]: m["why"] for m in map(json.loads, r.stdout.splitlines())}


@pytest.mark.parametrize("look", [*real.LOOKS, "it leaves when it is told to"])
def test_it_keeps_the_contract(found, look):
    assert found.get(look, "the program ended before it came to this") == ""
